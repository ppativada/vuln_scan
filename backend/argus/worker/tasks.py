from __future__ import annotations

import logging
import uuid

from celery.signals import setup_logging

from argus.core.config import get_settings
from argus.core.logging import configure_logging
from argus.db.session import get_sessionmaker
from argus.ingestion.pipeline import IngestionPipeline
from argus.worker.celery_app import celery_app

log = logging.getLogger(__name__)


@setup_logging.connect  # type: ignore[untyped-decorator]
def _setup_logging(**_: object) -> None:
    s = get_settings()
    configure_logging(s.log_level, s.log_json)


@celery_app.task(name="argus.ingest_repository")  # type: ignore[untyped-decorator]
def ingest_repository(job_id: str) -> str:
    status = IngestionPipeline(get_settings(), get_sessionmaker()).run(uuid.UUID(job_id))
    return status.value
