from __future__ import annotations

from celery import Celery

from argus.core.config import get_settings

_settings = get_settings()

celery_app = Celery(
    "argus",
    broker=_settings.broker_url,
    backend=_settings.result_backend,
    include=["argus.worker.tasks"],
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    task_time_limit=_settings.git_timeout_seconds * 3,
    task_soft_time_limit=_settings.git_timeout_seconds * 3 - 30,
    broker_connection_retry_on_startup=True,
    worker_hijack_root_logger=False,
    task_routes={
        "argus.ingest_repository": {"queue": "ingestion"},
        "argus.index_source": {"queue": "indexing"},
    },
)
