from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from argus.api.deps import JobDispatcher, get_db, get_dispatcher, settings_dep
from argus.api.routers.projects import get_project_or_404
from argus.core.config import Settings
from argus.ingestion.errors import SourcePolicyError
from argus.ingestion.url_policy import validate_ref
from argus.models import JobStatus, Repository, RepositoryVersion
from argus.schemas.api import (
    IngestRequest,
    JobOut,
    Page,
    RepositoryCreate,
    RepositoryOut,
    RepositoryVersionOut,
)
from argus.services import jobs as job_svc
from argus.services.projects import ConflictError
from argus.services.repositories import register_repository

log = logging.getLogger(__name__)
router = APIRouter(tags=["repositories"])


def _repo_or_404(db: Session, repository_id: uuid.UUID) -> Repository:
    repo = db.get(Repository, repository_id)
    if repo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Repository not found")
    return repo


@router.post(
    "/projects/{project_id}/repositories",
    response_model=RepositoryOut,
    status_code=status.HTTP_201_CREATED,
    summary="Register a public repository",
)
def create_repository(
    project_id: uuid.UUID,
    body: RepositoryCreate,
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> Repository:
    project = get_project_or_404(db, project_id)
    try:
        repo = register_repository(db, settings, project, body.url)
    except SourcePolicyError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.commit()
    return repo


@router.get(
    "/projects/{project_id}/repositories",
    response_model=Page[RepositoryOut],
    summary="List a project's repositories",
)
def list_repositories(
    project_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> Page[RepositoryOut]:
    get_project_or_404(db, project_id)
    q = select(Repository).where(Repository.project_id == project_id)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(q.order_by(Repository.created_at.desc()).limit(limit).offset(offset))
    return Page(
        items=[RepositoryOut.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/repositories/{repository_id}", response_model=RepositoryOut, summary="Get a repository"
)
def get_repository(repository_id: uuid.UUID, db: Session = Depends(get_db)) -> Repository:
    return _repo_or_404(db, repository_id)


@router.get(
    "/repositories/{repository_id}/versions",
    response_model=list[RepositoryVersionOut],
    summary="List ingested versions (commits) of a repository",
)
def list_versions(
    repository_id: uuid.UUID, db: Session = Depends(get_db)
) -> list[RepositoryVersion]:
    _repo_or_404(db, repository_id)
    return list(
        db.scalars(
            select(RepositoryVersion)
            .where(RepositoryVersion.repository_id == repository_id)
            .order_by(RepositoryVersion.created_at.desc())
        )
    )


@router.get(
    "/repository-versions/{version_id}",
    response_model=RepositoryVersionOut,
    summary="Get one ingested repository version",
)
def get_version(version_id: uuid.UUID, db: Session = Depends(get_db)) -> RepositoryVersion:
    v = db.get(RepositoryVersion, version_id)
    if v is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Repository version not found")
    return v


@router.post(
    "/repositories/{repository_id}/ingest",
    response_model=JobOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Ingest the repository at a specific commit, tag or branch",
)
def ingest(
    repository_id: uuid.UUID,
    body: IngestRequest,
    db: Session = Depends(get_db),
    dispatcher: JobDispatcher = Depends(get_dispatcher),
) -> JobOut:
    repo = _repo_or_404(db, repository_id)
    try:
        ref = validate_ref(body.ref)
    except SourcePolicyError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    job = job_svc.create_ingest_job(db, repo.project_id, repo.id, ref, index=body.index)
    db.commit()
    try:
        job.celery_task_id = dispatcher.dispatch_ingest(job.id)
    except Exception as exc:
        log.exception("dispatch failed", extra={"job_id": str(job.id)})
        job.status = JobStatus.FAILED
        job.error_message = f"Could not queue job: {type(exc).__name__}"
        job.finished_at = job_svc.now()
        db.commit()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Job queue unavailable; the job was recorded as failed",
        ) from exc
    db.commit()
    fresh = job_svc.get_job(db, job.id)
    return JobOut.model_validate(fresh)
