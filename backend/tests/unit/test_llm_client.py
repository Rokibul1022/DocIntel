"""The Groq client against a mocked HTTP transport."""

import json

import httpx
import pytest
import redis

from app.core.errors import ProcessingError, ReasonCode, TransientError
from app.extraction.llm import (
    LLMClient,
    OutputTruncatedError,
    RedisCache,
    RequestTooLargeError,
)

PRIMARY, FALLBACK = "openai/gpt-oss-120b", "openai/gpt-oss-20b"


def ok(content='{"a": 1}', finish="stop"):
    return httpx.Response(
        200, json={"choices": [{"message": {"content": content}, "finish_reason": finish}]}
    )


def limited(seconds):
    return httpx.Response(429, headers={"retry-after": str(seconds)}, json={"error": {}})


class Server:
    """Answers each model from its own script, repeating the last entry."""

    def __init__(self, **scripts):
        self.scripts = {PRIMARY: [ok()], FALLBACK: [ok()]}
        self.scripts.update(
            {PRIMARY if k == "primary" else FALLBACK: v for k, v in scripts.items()}
        )
        self.requests = []

    def __call__(self, request):
        body = json.loads(request.content)
        self.requests.append((body, request.headers))
        script = self.scripts[body["model"]]
        answer = script.pop(0) if len(script) > 1 else script[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    @property
    def models(self):
        return [body["model"] for body, _ in self.requests]


class Clock:
    def __init__(self):
        self.now = 1000.0
        self.slept = []

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds

    def __call__(self):
        return self.now


class MemoryCache(dict):
    def set(self, key, value):
        self[key] = value


@pytest.fixture
def clock():
    return Clock()


def client(settings, server, clock, cache=None):
    return LLMClient(
        settings,
        cache=cache,
        transport=httpx.MockTransport(server),
        sleep=clock.sleep,
        clock=clock,
    )


def test_request_uses_json_mode_temperature_zero_and_bounded_tokens(settings, clock):
    server = Server()

    result = client(settings, server, clock).complete("system", "user", 1234)

    body, headers = server.requests[0]
    assert (result.content, result.model) == ('{"a": 1}', PRIMARY)
    assert body["temperature"] == 0
    assert body["response_format"] == {"type": "json_object"}
    assert body["max_completion_tokens"] == 1234
    assert body["reasoning_effort"] == "low"
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert headers["authorization"] == "Bearer test-groq-key"


def test_only_validated_answers_are_cached_and_reused(settings, clock):
    server, cache = Server(), MemoryCache()
    llm = client(settings, server, clock, cache)

    first = llm.complete("s", "u", 10)
    assert cache == {}
    llm.remember(first)
    second = llm.complete("s", "u", 10)

    assert second.cached and second.content == first.content
    assert len(server.requests) == 1


def test_short_rate_limit_waits_on_the_same_model(settings, clock):
    server = Server(primary=[limited(2), ok()])

    result = client(settings, server, clock).complete("s", "u", 10)

    assert result.model == PRIMARY
    assert server.models == [PRIMARY, PRIMARY]
    assert clock.slept == [2.5]


def test_long_rate_limit_switches_to_the_fallback_model(settings, clock):
    server = Server(primary=[limited(600)])
    llm = client(settings, server, clock)

    assert llm.complete("s", "u1", 10).model == FALLBACK
    assert llm.complete("s", "u2", 10).model == FALLBACK

    # The primary is not asked again while it cools down.
    assert server.models == [PRIMARY, FALLBACK, FALLBACK]
    assert clock.slept == []


def test_primary_is_used_again_after_the_cooldown(settings, clock):
    server = Server(primary=[limited(60), ok()])
    llm = client(settings, server, clock)
    llm.complete("s", "u1", 10)
    clock.now += 61

    assert llm.complete("s", "u2", 10).model == PRIMARY


def test_waits_when_both_models_are_briefly_limited(settings, clock):
    server = Server(primary=[limited(30), ok()], fallback=[limited(40), ok()])

    result = client(settings, server, clock).complete("s", "u", 10)

    assert result.model == PRIMARY
    assert clock.slept == [30.5]


def test_exhausted_quota_fails_with_a_clear_reason(settings, clock):
    server = Server(primary=[limited(3600)], fallback=[limited(7200)])

    with pytest.raises(ProcessingError) as caught:
        client(settings, server, clock).complete("s", "u", 10)

    assert caught.value.code == ReasonCode.LLM_RATE_LIMITED
    assert "60 min" in caught.value.message
    assert clock.slept == []


def test_endless_short_limits_do_not_loop_forever(settings, clock):
    server = Server(primary=[limited(1)], fallback=[limited(1)])

    with pytest.raises(ProcessingError) as caught:
        client(settings, server, clock).complete("s", "u", 10)

    assert caught.value.code == ReasonCode.LLM_RATE_LIMITED


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (httpx.ReadTimeout("slow"), ReasonCode.LLM_TIMEOUT),
        (httpx.ConnectError("down"), ReasonCode.LLM_UNAVAILABLE),
        (httpx.Response(503), ReasonCode.LLM_UNAVAILABLE),
    ],
)
def test_persistent_outage_is_transient_after_retries(settings, clock, failure, code):
    server = Server(primary=[failure], fallback=[failure])

    with pytest.raises(TransientError) as caught:
        client(settings, server, clock).complete("s", "u", 10)

    assert caught.value.code == code
    attempts = settings.llm_max_retries + 1
    assert server.models == [PRIMARY] * attempts + [FALLBACK] * attempts
    assert clock.slept == [2.0, 4.0] * 2  # exponential backoff


def test_server_error_then_success(settings, clock):
    server = Server(primary=[httpx.Response(500), ok()])
    assert client(settings, server, clock).complete("s", "u", 10).model == PRIMARY


def test_unavailable_model_falls_back(settings, clock):
    server = Server(primary=[httpx.Response(404, json={"error": {}})])
    assert client(settings, server, clock).complete("s", "u", 10).model == FALLBACK


def test_no_available_model(settings, clock):
    gone = httpx.Response(404, json={"error": {}})
    server = Server(primary=[gone], fallback=[gone])

    with pytest.raises(ProcessingError) as caught:
        client(settings, server, clock).complete("s", "u", 10)

    assert caught.value.code == ReasonCode.LLM_UNAVAILABLE


@pytest.mark.parametrize(
    ("status", "code"),
    [(401, ReasonCode.LLM_AUTH_FAILED), (422, ReasonCode.LLM_REQUEST_REJECTED)],
)
def test_permanent_errors_are_not_retried(settings, clock, status, code):
    server = Server(primary=[httpx.Response(status, json={"error": {}})])

    with pytest.raises(ProcessingError) as caught:
        client(settings, server, clock).complete("s", "u", 10)

    assert caught.value.code == code
    assert len(server.requests) == 1


def test_missing_api_key(settings, clock):
    without = settings.model_copy(update={"groq_api_key": type(settings.groq_api_key)("")})

    with pytest.raises(ProcessingError) as caught:
        client(without, Server(), clock).complete("s", "u", 10)

    assert caught.value.code == ReasonCode.LLM_AUTH_FAILED


def test_provider_json_failure_is_handed_to_repair(settings, clock):
    body = {"error": {"code": "json_validate_failed", "failed_generation": "{bad"}}
    server = Server(primary=[httpx.Response(400, json=body)])

    assert client(settings, server, clock).complete("s", "u", 10).content == "{bad"


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (ok(finish="length"), OutputTruncatedError),
        (httpx.Response(413, json={"error": {}}), RequestTooLargeError),
    ],
)
def test_size_problems_raise_specific_errors(settings, clock, response, error):
    with pytest.raises(error):
        client(settings, Server(primary=[response]), clock).complete("s", "u", 10)


def test_unreadable_success_response_is_transient(settings, clock):
    server = Server(primary=[httpx.Response(200, json={"unexpected": True})])

    with pytest.raises(TransientError):
        client(settings, server, clock).complete("s", "u", 10)


def test_broken_cache_never_fails_a_request(settings, clock, monkeypatch):
    cache = RedisCache("redis://localhost:1/0", 60)

    def broken(*args, **kwargs):
        raise redis.ConnectionError("down")

    monkeypatch.setattr(cache._client, "get", broken)
    monkeypatch.setattr(cache._client, "set", broken)
    llm = client(settings, Server(), clock, cache)

    llm.remember(llm.complete("s", "u", 10))
