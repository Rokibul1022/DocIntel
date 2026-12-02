"""FastAPI application factory."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from app.api import corrections, documents, health, jobs, search
from app.api.errors import error_response, register_error_handlers
from app.core.config import Settings, get_settings
from app.core.errors import ReasonCode
from app.core.logging import configure_logging
from app.core.ratelimit import limiter
from app.search.embeddings import get_embedder, warm_in_background

MULTIPART_OVERHEAD_BYTES = 1024 * 1024
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


def _rate_limited(_: Request, exc: RateLimitExceeded):
    return error_response(429, "RATE_LIMITED", "Too many requests. Slow down.", str(exc.detail))


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if settings.warm_models:
            warm_in_background(get_embedder())  # so the first search is not slow
        yield

    app = FastAPI(title="DocIntel API", version="0.1.0", lifespan=lifespan)
    max_body = settings.max_files_per_request * settings.max_upload_bytes + MULTIPART_OVERHEAD_BYTES

    @app.middleware("http")
    async def guard(request: Request, call_next):
        """Refuse oversized requests before the body is read; add security headers."""
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > max_body:
            return error_response(413, ReasonCode.FILE_TOO_LARGE, "The request is too large.")
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    app.state.limiter = limiter
    app.add_middleware(SlowAPIMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origin_list,
        allow_methods=["GET", "POST", "PATCH"],
        allow_headers=["X-API-Key", "Content-Type"],
    )
    register_error_handlers(app)
    app.add_exception_handler(RateLimitExceeded, _rate_limited)
    for module in (health, documents, corrections, jobs, search):
        app.include_router(module.router)
    app.dependency_overrides[get_settings] = lambda: settings
    return app


app = create_app()
