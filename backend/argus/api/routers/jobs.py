from __future__ import annotations

import contextlib
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from argus.api.deps import JobDispatcher, get_db, get_dispatcher
from argus.models import JobStatus
from argus.schemas.api import JobOut, Page
from argus.services import jobs as job_svc

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("", response_model=Page[JobOut], summary="List analysis jobs")
def list_jobs(
    status_: JobStatus | None = Query(None, alias="status"),
    project_id: uuid.UUID | None = None,
    repository_id: uuid.UUID | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> Page[JobOut]:
    rows, total = job_svc.list_jobs(
        db,
        status=status_,
        project_id=project_id,
        repository_id=repository_id,
        limit=limit,
        offset=offset,
    )
    return Page(
        items=[JobOut.model_validate(j) for j in rows], total=total, limit=limit, offset=offset
    )


@router.get("/{job_id}", response_model=JobOut, summary="Get job status, progress and stages")
def get_job(job_id: uuid.UUID, db: Session = Depends(get_db)) -> JobOut:
    job = job_svc.get_job(db, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return JobOut.model_validate(job)


@router.post("/{job_id}/cancel", response_model=JobOut, summary="Stop a queued or running job")
def cancel_job(
    job_id: uuid.UUID,
    db: Session = Depends(get_db),
    dispatcher: JobDispatcher = Depends(get_dispatcher),
) -> JobOut:
    job = job_svc.get_job(db, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    if job.status.is_terminal:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Job is already {job.status.value}")
    was_queued = job.status == JobStatus.QUEUED
    job_svc.request_cancel(db, job)
    db.commit()
    if was_queued and job.celery_task_id:
        # Best effort: the worker also refuses to start a job that is no longer queued.
        with contextlib.suppress(Exception):
            dispatcher.revoke(job.celery_task_id)
    return JobOut.model_validate(job_svc.get_job(db, job_id))
