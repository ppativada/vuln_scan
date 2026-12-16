from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Protocol

from sqlalchemy.orm import Session

from argus.core.config import Settings, get_settings
from argus.db.session import get_sessionmaker


def get_db() -> Iterator[Session]:
    session = get_sessionmaker()()
    try:
        yield session
    finally:
        session.close()


def settings_dep() -> Settings:
    return get_settings()


class JobDispatcher(Protocol):
    def dispatch_ingest(self, job_id: uuid.UUID) -> str | None: ...
    def dispatch_index(self, job_id: uuid.UUID) -> str | None: ...
    def revoke(self, task_id: str) -> None: ...


class CeleryDispatcher:
    def dispatch_ingest(self, job_id: uuid.UUID) -> str | None:
        from argus.worker.tasks import ingest_repository

        return str(ingest_repository.delay(str(job_id)).id)

    def dispatch_index(self, job_id: uuid.UUID) -> str | None:
        from argus.worker.tasks import index_source

        return str(index_source.delay(str(job_id)).id)

    def revoke(self, task_id: str) -> None:
        from argus.worker.celery_app import celery_app

        celery_app.control.revoke(task_id)


def get_dispatcher() -> JobDispatcher:
    return CeleryDispatcher()
