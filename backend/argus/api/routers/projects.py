from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from argus.api.deps import get_db
from argus.models import Project
from argus.schemas.api import Page, ProjectCreate, ProjectOut
from argus.services import projects as svc

router = APIRouter(prefix="/projects", tags=["projects"])


def _out(p: Project, count: int) -> ProjectOut:
    out = ProjectOut.model_validate(p)
    out.repository_count = count
    return out


def get_project_or_404(db: Session, project_id: uuid.UUID) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
    return project


@router.post(
    "",
    response_model=ProjectOut,
    status_code=status.HTTP_201_CREATED,
    summary="Register a research project",
)
def create_project(body: ProjectCreate, db: Session = Depends(get_db)) -> ProjectOut:
    try:
        project = svc.create_project(db, body.name, body.description)
    except svc.ConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.commit()
    return _out(project, 0)


@router.get("", response_model=Page[ProjectOut], summary="List projects")
def list_projects(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> Page[ProjectOut]:
    total = db.scalar(select(func.count()).select_from(Project)) or 0
    rows = list(
        db.scalars(select(Project).order_by(Project.created_at.desc()).limit(limit).offset(offset))
    )
    counts = svc.repository_counts(db, [p.id for p in rows])
    return Page(
        items=[_out(p, counts.get(p.id, 0)) for p in rows], total=total, limit=limit, offset=offset
    )


@router.get("/{project_id}", response_model=ProjectOut, summary="Get a project")
def get_project(project_id: uuid.UUID, db: Session = Depends(get_db)) -> ProjectOut:
    project = get_project_or_404(db, project_id)
    return _out(project, svc.repository_counts(db, [project.id]).get(project.id, 0))
