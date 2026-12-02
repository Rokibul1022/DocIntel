"""Groq chat client: JSON mode, retries, rate limits, fallback model and response cache."""

import hashlib
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol, cast

import httpx
import redis

from app.core.config import Settings
from app.core.errors import ProcessingError, ReasonCode, TransientError
from app.extraction.prompts import PROMPT_VERSION

logger = logging.getLogger(__name__)

DEFAULT_RETRY_AFTER = 10.0
MAX_RATE_LIMIT_HITS = 30  # per request, so a persistent limit cannot loop forever
MAX_BACKOFF = 30.0
UNAVAILABLE_MODEL_STATUSES = frozenset({403, 404})


class OutputTruncatedError(Exception):
    """The answer did not fit in the output budget: ask for less at a time."""


class RequestTooLargeError(Exception):
    """The request exceeds what the provider accepts at once."""


class Cache(Protocol):
    def get(self, key: str) -> str | None: ...
    def set(self, key: str, value: str) -> None: ...


class NullCache:
    def get(self, key: str) -> str | None:
        return None

    def set(self, key: str, value: str) -> None:
        return None


class RedisCache:
    """Saves quota on retries and reprocessing. A cache failure never fails a document."""

    def __init__(self, url: str, ttl_seconds: int) -> None:
        self._client = redis.Redis.from_url(url, socket_connect_timeout=2, decode_responses=True)
        self._ttl = ttl_seconds

    def get(self, key: str) -> str | None:
        try:
            return cast("str | None", self._client.get(key))  # decode_responses=True
        except redis.RedisError as exc:
            logger.warning("llm cache read failed", extra={"error_type": type(exc).__name__})
            return None

    def set(self, key: str, value: str) -> None:
        try:
            self._client.set(key, value, ex=self._ttl)
        except redis.RedisError as exc:
            logger.warning("llm cache write failed", extra={"error_type": type(exc).__name__})


@dataclass(frozen=True)
class Completion:
    content: str
    model: str
    cache_key: str
    cached: bool = False


class ChatClient(Protocol):
    """What the extractor needs from a language model client."""

    def cache_key(self, system: str, user: str) -> str: ...
    def complete(self, system: str, user: str, max_tokens: int) -> Completion: ...
    def remember(self, completion: Completion) -> None: ...


def _retry_after(response: httpx.Response) -> float:
    try:
        return max(float(response.headers.get("retry-after", "")), 0.0)
    except ValueError:
        return DEFAULT_RETRY_AFTER


def _error_body(response: httpx.Response) -> dict:
    try:
        error = response.json().get("error")
    except (ValueError, AttributeError):
        return {}
    return error if isinstance(error, dict) else {}


class LLMClient:
    """One instance per worker process, so rate-limit cool-downs are remembered.

    Safe to call from several threads: the HTTP and cache clients are, and the cool-down
    table is only read and updated with single dictionary operations.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        cache: Cache | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings
        self.cache = NullCache() if cache is None else cache
        self._sleep = sleep
        self._clock = clock
        self._cooldown: dict[str, float] = {}
        self._http = httpx.Client(
            base_url=settings.groq_base_url,
            timeout=settings.llm_timeout_seconds,
            transport=transport,
        )

    @property
    def models(self) -> list[str]:
        names = [self.settings.groq_model, self.settings.llm_fallback_model]
        return list(dict.fromkeys(name for name in names if name))

    def cache_key(self, system: str, user: str) -> str:
        material = "\x1f".join([PROMPT_VERSION, self.settings.groq_model, system, user])
        return f"llm:{hashlib.sha256(material.encode()).hexdigest()}"

    def remember(self, completion: Completion) -> None:
        """Cache an answer. Call only after it passed schema validation."""
        if not completion.cached:
            payload = {"content": completion.content, "model": completion.model}
            self.cache.set(completion.cache_key, json.dumps(payload))

    def _payload(self, model: str, system: str, user: str, max_tokens: int) -> dict:
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "max_completion_tokens": max_tokens,
        }
        if model.startswith("openai/gpt-oss") and self.settings.llm_reasoning_effort:
            payload["reasoning_effort"] = self.settings.llm_reasoning_effort
        return payload

    def complete(self, system: str, user: str, max_tokens: int) -> Completion:
        """Return the model's JSON text, switching to the fallback model when needed."""
        key = self.cache_key(system, user)
        if (hit := self.cache.get(key)) is not None:
            stored = json.loads(hit)
            return Completion(stored["content"], stored["model"], key, cached=True)

        api_key = self.settings.groq_api_key.get_secret_value()
        if not api_key:
            raise ProcessingError(ReasonCode.LLM_AUTH_FAILED, "GROQ_API_KEY is not configured.")

        failures: dict[str, int] = dict.fromkeys(self.models, 0)
        unavailable: set[str] = set()
        rate_limit_hits = 0
        last_failure = ReasonCode.LLM_UNAVAILABLE

        while True:
            usable = [
                model
                for model in self.models
                if model not in unavailable and failures[model] <= self.settings.llm_max_retries
            ]
            if not usable:
                if len(unavailable) == len(self.models):
                    raise ProcessingError(
                        ReasonCode.LLM_UNAVAILABLE, "No configured language model is available."
                    )
                raise TransientError(last_failure, "The language model service did not respond.")
            now = self._clock()
            ready = [model for model in usable if self._cooldown.get(model, 0) <= now]
            if not ready:
                self._wait_for_quota(min(self._cooldown.get(m, now) for m in usable) - now)
                continue
            model = ready[0]

            try:
                response = self._http.post(
                    "/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json=self._payload(model, system, user, max_tokens),
                )
            except httpx.TimeoutException:
                last_failure = ReasonCode.LLM_TIMEOUT
                self._back_off(model, failures)
                continue
            except httpx.TransportError:
                last_failure = ReasonCode.LLM_UNAVAILABLE
                self._back_off(model, failures)
                continue

            status = response.status_code
            if status == 200:
                return self._read(response, model, key)
            if status == 429:
                rate_limit_hits += 1
                if rate_limit_hits > MAX_RATE_LIMIT_HITS:
                    self._rate_limited(_retry_after(response))
                self._handle_rate_limit(model, _retry_after(response))
            elif status == 413:
                raise RequestTooLargeError
            elif status == 400 and _error_body(response).get("code") == "json_validate_failed":
                # The model produced broken JSON; hand it to the repair step.
                generated = _error_body(response).get("failed_generation") or ""
                return Completion(generated, model, key)
            elif status == 401:
                raise ProcessingError(
                    ReasonCode.LLM_AUTH_FAILED, "The language model API key was rejected."
                )
            elif status in UNAVAILABLE_MODEL_STATUSES:
                logger.warning("model unavailable: %s (HTTP %s)", model, status)
                unavailable.add(model)
            elif status >= 500:
                last_failure = ReasonCode.LLM_UNAVAILABLE
                self._back_off(model, failures)
            else:
                raise ProcessingError(
                    ReasonCode.LLM_REQUEST_REJECTED,
                    f"The language model rejected the request (HTTP {status}).",
                )

    def _read(self, response: httpx.Response, model: str, key: str) -> Completion:
        try:
            body = response.json()
            choice = body["choices"][0]
            content = choice["message"].get("content") or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise TransientError(
                ReasonCode.LLM_UNAVAILABLE, "The language model returned an unreadable response."
            ) from exc
        usage = body.get("usage") or {}
        logger.info("llm answer from %s using %s tokens", model, usage.get("total_tokens", "?"))
        if choice.get("finish_reason") == "length":
            raise OutputTruncatedError
        return Completion(content, model, key)

    def _back_off(self, model: str, failures: dict[str, int]) -> None:
        failures[model] += 1
        if failures[model] <= self.settings.llm_max_retries:
            self._sleep(min(2.0 ** failures[model], MAX_BACKOFF))

    def _handle_rate_limit(self, model: str, retry_after: float) -> None:
        """Wait out short limits; for longer ones cool the model down and use the other."""
        logger.info("rate limited on %s for %.0fs", model, retry_after)
        if retry_after <= self.settings.llm_switch_after_seconds:
            self._sleep(retry_after + 0.5)
        else:
            self._cooldown[model] = self._clock() + retry_after

    def _wait_for_quota(self, seconds: float) -> None:
        if seconds > self.settings.llm_max_wait_seconds:
            self._rate_limited(seconds)
        self._sleep(max(seconds, 0) + 0.5)
        now = self._clock()
        # Clear cool-downs that this wait covered (clocks may be coarse).
        for model, until in list(self._cooldown.items()):
            if until - now <= 0.5:
                self._cooldown.pop(model, None)

    def _rate_limited(self, seconds: float) -> None:
        minutes = max(1, round(seconds / 60))
        raise ProcessingError(
            ReasonCode.LLM_RATE_LIMITED,
            f"The language model quota is used up. Try again in about {minutes} min; "
            "reprocessing continues from where it stopped.",
        )
