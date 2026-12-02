from app.core.config import Settings


def test_secrets_do_not_appear_in_repr():
    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://user:db-password@host/db",
        redis_url="redis://:redis-password@host:6379/0",
        api_key="api-secret",
        groq_api_key="groq-secret",
    )

    shown = repr(settings) + str(settings)

    for secret in ("db-password", "redis-password", "api-secret", "groq-secret"):
        assert secret not in shown


def test_allowed_origins_are_split():
    settings = Settings(_env_file=None, allowed_origins="http://a.test, http://b.test,")

    assert settings.allowed_origin_list == ["http://a.test", "http://b.test"]
