"""Liveness and dependency check. The only unauthenticated route."""

import redis
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.schemas import HealthResponse
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.ratelimit import limiter
from app.db.session import get_db

router = APIRouter(prefix="/api", tags=["health"])


def check_database(db: Session) -> str:
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return "unavailable"
    return "ok"


def check_redis(settings: Settings = Depends(get_settings)) -> str:
    try:
        with redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2) as client:
            client.ping()
    except redis.RedisError:
        return "unavailable"
    return "ok"


@router.get("/health", response_model=HealthResponse)
@limiter.exempt
def health(
    db: Session = Depends(get_db), redis_state: str = Depends(check_redis)
) -> HealthResponse:
    state = {"db": check_database(db), "redis": redis_state}
    if set(state.values()) != {"ok"}:
        raise ApiError(503, "UNHEALTHY", "A required service is unavailable.", state)
    return HealthResponse(status="ok", **state)
