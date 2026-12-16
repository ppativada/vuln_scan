"""Job and stage bookkeeping shared by the API and the worker."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from argus.models import AnalysisJob, AnalysisStage, JobStatus, JobType, StageStatus

INGEST_STAGES: list[tuple[str, int]] = [
    # (stage name, cumulative progress % when the stage completes)
    ("validate_source", 5),
    ("resolve_ref", 15),
    ("fetch", 60),
    ("export_snapshot", 80),
    ("collect_metadata", 95),
    ("finalize", 100),
]

INDEX_STAGES: list[tuple[str, int]] = [
    ("prepare", 3),
    ("discover_files", 8),
    ("parse", 60),
    ("store_symbols", 72),
    ("resolve_relationships", 88),
    ("detect_frameworks", 93),
    ("analyze_composer", 97),
    ("finalize", 100),
]

STAGES: dict[JobType, list[tuple[str, int]]] = {
    JobType.INGEST_REPOSITORY: INGEST_STAGES,
    JobType.INDEX_SOURCE: INDEX_STAGES,
}


def now() -> datetime:
    return datetime.now(UTC)


def create_ingest_job(
    session: Session,
    project_id: uuid.UUID,
    repository_id: uuid.UUID,
    ref: str | None,
    *,
    index: bool = True,
) -> AnalysisJob:
    job = AnalysisJob(
        job_type=JobType.INGEST_REPOSITORY,
        status=JobStatus.QUEUED,
        project_id=project_id,
        repository_id=repository_id,
        parameters={"ref": ref, "index": index},
        progress=0,
        cancel_requested=False,
    )
    job.stages = [
        AnalysisStage(name=name, position=i, status=StageStatus.PENDING)
        for i, (name, _) in enumerate(INGEST_STAGES)
    ]
    session.add(job)
    session.flush()
    return job


def create_index_job(
    session: Session,
    project_id: uuid.UUID,
    repository_id: uuid.UUID,
    repository_version_id: uuid.UUID,
    *,
    triggered_by: uuid.UUID | None = None,
) -> AnalysisJob:
    job = AnalysisJob(
        job_type=JobType.INDEX_SOURCE,
        status=JobStatus.QUEUED,
        project_id=project_id,
        repository_id=repository_id,
        repository_version_id=repository_version_id,
        parameters={"triggered_by_job": str(triggered_by) if triggered_by else None},
        progress=0,
        cancel_requested=False,
    )
    job.stages = [
        AnalysisStage(name=name, position=i, status=StageStatus.PENDING)
        for i, (name, _) in enumerate(INDEX_STAGES)
    ]
    session.add(job)
    session.flush()
    return job


def active_index_job(session: Session, version_id: uuid.UUID) -> AnalysisJob | None:
    """A queued or running indexing job for this version, if any."""
    return session.scalar(
        select(AnalysisJob)
        .where(
            AnalysisJob.job_type == JobType.INDEX_SOURCE,
            AnalysisJob.repository_version_id == version_id,
            AnalysisJob.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
        )
        .limit(1)
    )


def get_job(session: Session, job_id: uuid.UUID) -> AnalysisJob | None:
    return session.scalar(
        select(AnalysisJob)
        .options(selectinload(AnalysisJob.stages))
        .where(AnalysisJob.id == job_id)
    )


def list_jobs(
    session: Session,
    *,
    status: JobStatus | None = None,
    project_id: uuid.UUID | None = None,
    repository_id: uuid.UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[AnalysisJob], int]:
    q = select(AnalysisJob)
    if status:
        q = q.where(AnalysisJob.status == status)
    if project_id:
        q = q.where(AnalysisJob.project_id == project_id)
    if repository_id:
        q = q.where(AnalysisJob.repository_id == repository_id)
    total = session.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = session.scalars(
        q.options(selectinload(AnalysisJob.stages))
        .order_by(AnalysisJob.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return list(rows), total


def request_cancel(session: Session, job: AnalysisJob) -> AnalysisJob:
    """Queued jobs are cancelled immediately; running jobs stop at the next stage boundary."""
    if job.status.is_terminal:
        return job
    job.cancel_requested = True
    if job.status == JobStatus.QUEUED:
        mark_cancelled(job)
    return job


def mark_cancelled(job: AnalysisJob) -> None:
    job.status = JobStatus.CANCELLED
    job.finished_at = now()
    for stage in job.stages:
        if stage.status in (StageStatus.PENDING, StageStatus.RUNNING):
            stage.status = StageStatus.CANCELLED
            stage.finished_at = now() if stage.started_at else None


def stage_by_name(job: AnalysisJob, name: str) -> AnalysisStage:
    for s in job.stages:
        if s.name == name:
            return s
    raise KeyError(name)


def set_stage(
    job: AnalysisJob,
    name: str,
    status: StageStatus,
    message: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    stage = stage_by_name(job, name)
    stage.status = status
    if message is not None:
        stage.message = message[:4000]
    if details is not None:
        stage.details = details
    if status == StageStatus.RUNNING:
        stage.started_at = now()
        job.current_stage = name
    elif status in (
        StageStatus.SUCCEEDED,
        StageStatus.SKIPPED,
        StageStatus.FAILED,
        StageStatus.CANCELLED,
    ):
        stage.finished_at = now()
        if status in (StageStatus.SUCCEEDED, StageStatus.SKIPPED):
            job.progress = dict(STAGES[job.job_type])[name]
