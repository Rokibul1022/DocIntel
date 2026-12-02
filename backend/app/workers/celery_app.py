"""Celery application."""

from celery import Celery
from celery.signals import setup_logging, worker_process_init

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.search.embeddings import get_embedder, warm_in_background

settings = get_settings()

celery_app = Celery("docintel", broker=settings.redis_url, include=["app.workers.tasks"])
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_ignore_result=True,
    worker_prefetch_multiplier=1,
    worker_hijack_root_logger=False,
    broker_connection_retry_on_startup=True,
    broker_connection_timeout=5,
    broker_transport_options={
        # Must exceed the hard time limit, or Redis redelivers tasks that are still running.
        "visibility_timeout": settings.task_time_limit + 600,
        "socket_connect_timeout": 5,
    },
    task_publish_retry_policy={"max_retries": 2, "interval_start": 0, "interval_step": 0.5},
)


@setup_logging.connect
def _configure_worker_logging(**_: object) -> None:
    configure_logging()


@worker_process_init.connect
def _warm_worker(**_: object) -> None:
    if settings.warm_models:
        warm_in_background(get_embedder())
