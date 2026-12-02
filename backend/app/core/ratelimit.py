"""Per-client rate limiting, counted in Redis with an in-memory fallback."""

from slowapi import Limiter
from slowapi.util import get_remote_address

from app.core.config import get_settings

_settings = get_settings()

limiter = Limiter(
    key_func=get_remote_address,
    default_limits=[_settings.rate_limit_default],
    storage_uri=_settings.redis_url,
    in_memory_fallback_enabled=True,
)


def upload_limit() -> str:
    return get_settings().rate_limit_upload
