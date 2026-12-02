"""API-key authentication."""

import hmac

from fastapi import Depends, Security
from fastapi.security import APIKeyHeader

from app.core.config import Settings, get_settings
from app.core.errors import ApiError

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_api_key(
    provided: str | None = Security(api_key_header),
    settings: Settings = Depends(get_settings),
) -> None:
    """Reject the request unless it carries the configured key. Fails closed if unset."""
    expected = settings.api_key.get_secret_value()
    if (
        not expected
        or not provided
        or not hmac.compare_digest(provided.encode(), expected.encode())
    ):
        raise ApiError(401, "UNAUTHORIZED", "A valid X-API-Key header is required.")
