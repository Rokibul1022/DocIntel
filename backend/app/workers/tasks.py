"""Celery tasks."""

import uuid
from functools import lru_cache

from celery import Task

from app.core.config import get_settings
from app.core.errors import DocIntelError, ReasonCode, TransientError
from app.db.session import get_sessionmaker
from app.extraction.extract import InvoiceExtractor
from app.extraction.llm import LLMClient, RedisCache
from app.search.embeddings import get_embedder
from app.workers.celery_app import celery_app
from app.workers.pipeline import mark_failed, run_pipeline
from app.workers.stages import Services

settings = get_settings()


@lru_cache
def get_services() -> Services:
    """Built once per worker process: the client remembers rate-limit cool-downs."""
    config = get_settings()
    cache = RedisCache(config.redis_url, config.llm_cache_ttl_seconds)
    extractor = InvoiceExtractor(LLMClient(config, cache=cache), config)
    return Services(extractor=extractor, embedder=get_embedder())


class DocumentTask(Task):
    """Marks the document failed when the task gives up (for example, retries exhausted)."""

    def on_failure(self, exc, task_id, args, kwargs, einfo) -> None:
        if isinstance(exc, DocIntelError):
            code, message = exc.code, exc.message
        else:
            code = ReasonCode.INTERNAL_ERROR
            message = f"Unexpected error ({type(exc).__name__})."
        mark_failed(get_sessionmaker(), uuid.UUID(args[0]), "task", code, message)


@celery_app.task(
    base=DocumentTask,
    name="docintel.process_document",
    autoretry_for=(TransientError,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
    max_retries=settings.task_max_retries,
    soft_time_limit=settings.task_soft_time_limit,
    time_limit=settings.task_time_limit,
)
def process_document(document_id: str) -> None:
    more = run_pipeline(uuid.UUID(document_id), get_sessionmaker(), get_settings(), get_services())
    if more:
        # Large files continue in a new task, which also lets other documents take a turn.
        try:
            process_document.delay(document_id)
        except Exception as exc:  # broker client libraries raise many unrelated types
            raise TransientError(
                ReasonCode.QUEUE_UNAVAILABLE, "The processing queue was unavailable."
            ) from exc
