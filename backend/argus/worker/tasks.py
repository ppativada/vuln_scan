from __future__ import annotations

import logging
import uuid

from celery.signals import setup_logging

from argus.api.deps import CeleryDispatcher
from argus.core.config import get_settings
from argus.core.logging import configure_logging
from argus.db.session import get_sessionmaker
from argus.indexing.pipeline import IndexingPipeline
from argus.ingestion.pipeline import IngestionPipeline
from argus.models import JobStatus
from argus.services.indexing import index_after_ingest
from argus.worker.celery_app import celery_app

log = logging.getLogger(__name__)


@setup_logging.connect  # type: ignore[untyped-decorator]
def _setup_logging(**_: object) -> None:
    s = get_settings()
    configure_logging(s.log_level, s.log_json)


@celery_app.task(name="argus.ingest_repository")  # type: ignore[untyped-decorator]
def ingest_repository(job_id: str) -> str:
    settings = get_settings()
    status = IngestionPipeline(settings, get_sessionmaker()).run(uuid.UUID(job_id))
    if status == JobStatus.SUCCEEDED and settings.index_after_ingest:
        try:
            with get_sessionmaker()() as session:
                index_after_ingest(session, uuid.UUID(job_id), CeleryDispatcher())
        except Exception:
            log.exception("could not queue indexing after ingestion", extra={"job_id": job_id})
    return status.value


@celery_app.task(  # type: ignore[untyped-decorator]
    name="argus.index_source",
    time_limit=get_settings().index_timeout_seconds,
    soft_time_limit=get_settings().index_timeout_seconds - 60,
)
def index_source(job_id: str) -> str:
    status = IndexingPipeline(get_settings(), get_sessionmaker()).run(uuid.UUID(job_id))
    return status.value
