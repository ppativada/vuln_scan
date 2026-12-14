from __future__ import annotations

import re
import unicodedata
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from argus.models import Project, Repository


class ConflictError(Exception):
    pass


def slugify(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")
    return slug[:180] or f"project-{uuid.uuid4().hex[:8]}"


def create_project(session: Session, name: str, description: str | None) -> Project:
    name = name.strip()
    slug = slugify(name)
    if session.scalar(select(Project).where((Project.name == name) | (Project.slug == slug))):
        raise ConflictError(f"A project named {name!r} already exists")
    project = Project(name=name, slug=slug, description=description)
    session.add(project)
    session.flush()
    return project


def repository_counts(session: Session, ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not ids:
        return {}
    rows = session.execute(
        select(Repository.project_id, func.count())
        .where(Repository.project_id.in_(ids))
        .group_by(Repository.project_id)
    ).all()
    return {pid: n for pid, n in rows}
