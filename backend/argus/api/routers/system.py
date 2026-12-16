from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from argus import __version__
from argus.api.deps import get_db, settings_dep
from argus.core.config import Settings
from argus.models import (
    AnalysisJob,
    IndexStatus,
    Project,
    Repository,
    RepositoryVersion,
    SourceIndex,
)
from argus.schemas.api import ComponentHealth, HealthOut, StatsOut

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthOut, summary="Liveness and dependency health")
def health(db: Session = Depends(get_db), settings: Settings = Depends(settings_dep)) -> HealthOut:
    comps: list[ComponentHealth] = []
    try:
        db.execute(text("SELECT 1"))
        comps.append(ComponentHealth(name="postgres", ok=True))
    except Exception as exc:
        comps.append(ComponentHealth(name="postgres", ok=False, detail=type(exc).__name__))
    try:
        import redis

        r = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
        r.ping()
        comps.append(ComponentHealth(name="redis", ok=True))
    except Exception as exc:
        comps.append(ComponentHealth(name="redis", ok=False, detail=type(exc).__name__))
    try:
        settings.storage_root.mkdir(parents=True, exist_ok=True)
        probe = settings.storage_root / ".health"
        probe.write_text("ok")
        probe.unlink()
        comps.append(ComponentHealth(name="storage", ok=True, detail=str(settings.storage_root)))
    except OSError as exc:
        comps.append(ComponentHealth(name="storage", ok=False, detail=type(exc).__name__))
    return HealthOut(
        status="ok" if all(c.ok for c in comps) else "degraded",
        version=__version__,
        components=comps,
    )


@router.get("/stats", response_model=StatsOut, summary="Counts of real records (no sample data)")
def stats(db: Session = Depends(get_db)) -> StatsOut:
    by_status = dict(
        db.execute(select(AnalysisJob.status, func.count()).group_by(AnalysisJob.status)).all()
    )
    return StatsOut(
        projects=db.scalar(select(func.count()).select_from(Project)) or 0,
        repositories=db.scalar(select(func.count()).select_from(Repository)) or 0,
        repository_versions=db.scalar(select(func.count()).select_from(RepositoryVersion)) or 0,
        indexed_versions=db.scalar(
            select(func.count())
            .select_from(SourceIndex)
            .where(SourceIndex.status == IndexStatus.READY)
        )
        or 0,
        jobs_by_status={k.value: v for k, v in by_status.items()},
    )
