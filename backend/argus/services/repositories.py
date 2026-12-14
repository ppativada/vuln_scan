from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from argus.core.config import Settings
from argus.ingestion.url_policy import parse_source
from argus.models import Project, Repository, SourceType
from argus.services.projects import ConflictError


def register_repository(
    session: Session, settings: Settings, project: Project, url: str
) -> Repository:
    """Validate the source and register it once per project (duplicate detection by
    canonical URL, so ``.../Foo/Bar.git`` and ``.../foo/bar`` are the same repository)."""
    loc = parse_source(url, settings.git_allowed_hosts, settings.git_allow_local_sources)
    dup = session.scalar(
        select(Repository).where(
            Repository.project_id == project.id, Repository.canonical_url == loc.canonical_url
        )
    )
    if dup is not None:
        raise ConflictError(f"Repository already registered in this project (id {dup.id})")
    repo = Repository(
        project_id=project.id,
        source_type=SourceType.GIT,
        url=loc.url,
        canonical_url=loc.canonical_url,
        host=loc.host,
        owner=loc.owner,
        name=loc.name,
    )
    session.add(repo)
    session.flush()
    return repo
