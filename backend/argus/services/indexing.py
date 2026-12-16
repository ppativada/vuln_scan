"""Queueing of source-indexing jobs (by API request, or automatically after ingestion)."""

from __future__ import annotations

import logging
import uuid
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from argus.models import (
    AnalysisJob,
    IndexStatus,
    JobStatus,
    JobType,
    Repository,
    RepositoryVersion,
    SourceIndex,
    VersionStatus,
)
from argus.services import jobs as job_svc

log = logging.getLogger(__name__)


class IndexDispatcher(Protocol):
    def dispatch_index(self, job_id: uuid.UUID) -> str | None: ...


class IndexingNotPossible(Exception):
    pass


def queue_index_job(
    session: Session,
    version: RepositoryVersion,
    dispatcher: IndexDispatcher,
    *,
    triggered_by: uuid.UUID | None = None,
) -> AnalysisJob:
    """Create and dispatch an indexing job. Returns the already-active job if there is one."""
    if version.status != VersionStatus.READY:
        raise IndexingNotPossible("Repository version is not ingested yet")
    active = job_svc.active_index_job(session, version.id)
    if active is not None:
        return active
    repo = session.get(Repository, version.repository_id)
    assert repo is not None
    job = job_svc.create_index_job(
        session, repo.project_id, repo.id, version.id, triggered_by=triggered_by
    )
    session.commit()
    try:
        job.celery_task_id = dispatcher.dispatch_index(job.id)
    except Exception as exc:
        log.exception("index dispatch failed", extra={"job_id": str(job.id)})
        job.status = JobStatus.FAILED
        job.error_message = f"Could not queue job: {type(exc).__name__}"
        job.finished_at = job_svc.now()
    session.commit()
    return job


def index_after_ingest(
    session: Session, ingest_job_id: uuid.UUID, dispatcher: IndexDispatcher
) -> AnalysisJob | None:
    """Chain step run by the worker after an ingestion job finishes.

    Queues indexing when the ingestion succeeded, the request didn't opt out, and the
    version has no ready index yet (a reused snapshot is usually already indexed).
    """
    job = session.get(AnalysisJob, ingest_job_id)
    if (
        job is None
        or job.job_type != JobType.INGEST_REPOSITORY
        or job.status != JobStatus.SUCCEEDED
        or not job.parameters.get("index", True)
        or job.repository_version_id is None
    ):
        return None
    version = session.get(RepositoryVersion, job.repository_version_id)
    if version is None:
        return None
    existing = session.scalar(
        select(SourceIndex).where(SourceIndex.repository_version_id == version.id)
    )
    if existing is not None and existing.status == IndexStatus.READY:
        return None
    return queue_index_job(session, version, dispatcher, triggered_by=job.id)
