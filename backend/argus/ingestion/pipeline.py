"""Repository ingestion pipeline: register a source at an exact commit.

Each stage commits its state so the API/dashboard can watch progress live. The worker
checks for a cancellation request before every stage.
"""

from __future__ import annotations

import fcntl
import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from argus.core.config import Settings
from argus.ingestion import metadata as md
from argus.ingestion.errors import IngestionError, JobCancelled
from argus.ingestion.git_ops import GitClient, directory_size
from argus.ingestion.url_policy import parse_source, validate_ref
from argus.models import (
    AnalysisJob,
    JobStatus,
    RefType,
    Repository,
    RepositoryVersion,
    StageStatus,
    VersionStatus,
)
from argus.services import jobs as job_svc

log = logging.getLogger(__name__)


@contextmanager
def _file_lock(path: Path) -> Iterator[None]:
    """Serialise git operations on one cache repository across worker processes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


class IngestionPipeline:
    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker[Session],
        git: GitClient | None = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.git = git or GitClient(
            timeout=settings.git_timeout_seconds, allow_local=settings.git_allow_local_sources
        )

    # ------------------------------------------------------------------ helpers

    def _checkpoint(self, session: Session, job: AnalysisJob) -> None:
        session.commit()
        session.refresh(job, attribute_names=["cancel_requested"])
        if job.cancel_requested:
            raise JobCancelled()

    def _begin(self, session: Session, job: AnalysisJob, stage: str) -> None:
        self._checkpoint(session, job)
        job_svc.set_stage(job, stage, StageStatus.RUNNING)
        session.commit()

    def _done(
        self,
        session: Session,
        job: AnalysisJob,
        stage: str,
        message: str,
        details: dict[str, Any] | None = None,
        *,
        skipped: bool = False,
    ) -> None:
        job_svc.set_stage(
            job, stage, StageStatus.SKIPPED if skipped else StageStatus.SUCCEEDED, message, details
        )
        session.commit()

    # --------------------------------------------------------------------- run

    def run(self, job_id: uuid.UUID) -> JobStatus:
        with self.session_factory() as session:
            job = job_svc.get_job(session, job_id)
            if job is None:
                log.error("job not found", extra={"job_id": str(job_id)})
                return JobStatus.FAILED
            if job.status != JobStatus.QUEUED:
                log.info("job not runnable", extra={"job_id": str(job_id), "status": job.status})
                return job.status
            job.status = JobStatus.RUNNING
            job.started_at = job_svc.now()
            session.commit()
            log.info("ingestion started", extra={"job_id": str(job_id)})
            try:
                self._run(session, job)
            except JobCancelled:
                session.rollback()
                job_svc.mark_cancelled(job)
                log.info("ingestion cancelled", extra={"job_id": str(job_id)})
            except IngestionError as exc:
                session.rollback()
                self._fail(job, str(exc))
                log.warning("ingestion failed", extra={"job_id": str(job_id), "error": str(exc)})
            except Exception as exc:
                session.rollback()
                self._fail(job, f"Internal error ({type(exc).__name__}); see worker logs")
                log.exception("ingestion crashed", extra={"job_id": str(job_id)})
            session.commit()
            return job.status

    def _fail(self, job: AnalysisJob, message: str) -> None:
        job.status = JobStatus.FAILED
        job.error_message = message[:4000]
        job.finished_at = job_svc.now()
        for stage in job.stages:
            if stage.status == StageStatus.RUNNING:
                stage.status = StageStatus.FAILED
                stage.message = message[:4000]
                stage.finished_at = job_svc.now()
            elif stage.status == StageStatus.PENDING:
                stage.status = StageStatus.SKIPPED

    def _run(self, session: Session, job: AnalysisJob) -> None:
        s = self.settings
        repo = session.get(Repository, job.repository_id)
        if repo is None:
            raise IngestionError("Repository no longer exists")

        # 1. validate_source -- re-checked here because the policy may have changed.
        self._begin(session, job, "validate_source")
        loc = parse_source(repo.url, s.git_allowed_hosts, s.git_allow_local_sources)
        ref = validate_ref(job.parameters.get("ref"))
        self._done(session, job, "validate_source", f"Source accepted: {loc.canonical_url}")

        # 2. resolve_ref
        self._begin(session, job, "resolve_ref")
        resolved = self.git.resolve_ref(loc.url, ref)
        self._done(
            session,
            job,
            "resolve_ref",
            f"{resolved.ref_type.value} {ref or 'HEAD'} -> {resolved.commit_sha}",
            {"commit_sha": resolved.commit_sha, "ref_type": resolved.ref_type.value},
        )
        job.result = {"commit_sha": resolved.commit_sha}

        existing = session.scalar(
            select(RepositoryVersion).where(
                RepositoryVersion.repository_id == repo.id,
                RepositoryVersion.commit_sha == resolved.commit_sha,
            )
        )
        if (
            existing is not None
            and existing.status == VersionStatus.READY
            and existing.storage_path
            and (s.storage_root / existing.storage_path).is_dir()
        ):
            for stage in ("fetch", "export_snapshot", "collect_metadata"):
                self._begin(session, job, stage)
                self._done(
                    session, job, stage, "Commit already ingested; reusing snapshot", skipped=True
                )
            self._begin(session, job, "finalize")
            job.repository_version_id = existing.id
            self._finish(session, job, existing, reused=True)
            return

        # 3. fetch
        self._begin(session, job, "fetch")
        cache = s.git_cache_dir / f"{repo.id}.git"
        with _file_lock(cache.with_suffix(".lock")):
            self.git.ensure_cache(cache, loc.url)
            self.git.fetch_commit(cache, resolved.commit_sha)
        cache_bytes = directory_size(cache)
        if cache_bytes > s.git_max_repo_bytes:
            raise IngestionError(
                f"Repository cache is {cache_bytes} bytes, over the {s.git_max_repo_bytes} limit"
            )
        info = self.git.commit_info(cache, resolved.commit_sha)
        self._done(
            session,
            job,
            "fetch",
            f"Fetched commit {info.commit_sha[:12]}",
            {"cache_bytes": cache_bytes, "tree_sha": info.tree_sha},
        )

        # 4. export_snapshot
        self._begin(session, job, "export_snapshot")
        rel = Path("snapshots") / str(repo.id) / info.commit_sha
        dest = s.storage_root / rel
        with _file_lock(cache.with_suffix(".lock")):
            self.git.export_tree(cache, info.commit_sha, dest)
        self._done(session, job, "export_snapshot", f"Snapshot stored at {rel}")

        # 5. collect_metadata
        self._begin(session, job, "collect_metadata")
        meta = md.collect(dest, s.metadata_max_file_bytes)
        self._done(
            session,
            job,
            "collect_metadata",
            f"{meta.file_count} files ({meta.php_file_count} PHP), "
            f"primary language {meta.primary_language or 'unknown'}, "
            f"framework {meta.framework or 'none detected'}",
            {"framework_evidence": meta.framework_evidence},
        )

        # 6. finalize
        self._begin(session, job, "finalize")
        version = existing or RepositoryVersion(repository_id=repo.id, commit_sha=info.commit_sha)
        version.tree_sha = info.tree_sha
        version.requested_ref = ref
        version.ref_type = resolved.ref_type
        version.release_version = (
            ref if resolved.ref_type == RefType.TAG else None
        ) or meta.release_version
        version.commit_date = info.commit_date
        version.commit_author = info.author
        version.commit_subject = info.subject[:2000]
        version.status = VersionStatus.READY
        version.storage_path = str(rel)
        version.size_bytes = meta.size_bytes
        version.file_count = meta.file_count
        version.php_file_count = meta.php_file_count
        version.primary_language = meta.primary_language
        version.language_stats = meta.language_stats
        version.framework = meta.framework
        version.framework_evidence = meta.framework_evidence
        version.license = meta.license
        version.php_version_constraint = meta.php_version_constraint
        version.composer_metadata = meta.composer
        version.ingested_at = job_svc.now()
        session.add(version)
        try:
            session.flush()
        except IntegrityError:
            # A concurrent job ingested the same commit first; use its row.
            session.rollback()
            version = session.scalars(
                select(RepositoryVersion).where(
                    RepositoryVersion.repository_id == repo.id,
                    RepositoryVersion.commit_sha == info.commit_sha,
                )
            ).one()
            job_svc.set_stage(job, "finalize", StageStatus.RUNNING)
        job.repository_version_id = version.id
        self._finish(session, job, version, reused=False)

    def _finish(
        self, session: Session, job: AnalysisJob, version: RepositoryVersion, *, reused: bool
    ) -> None:
        repo = session.get(Repository, version.repository_id)
        assert repo is not None
        repo.primary_language = version.primary_language
        repo.framework = version.framework
        repo.license = version.license
        repo.last_ingested_at = job_svc.now()
        job.result = {
            "commit_sha": version.commit_sha,
            "repository_version_id": str(version.id),
            "reused_existing_snapshot": reused,
            "file_count": version.file_count,
            "php_file_count": version.php_file_count,
            "framework": version.framework,
        }
        job_svc.set_stage(
            job,
            "finalize",
            StageStatus.SUCCEEDED,
            "Reused existing version" if reused else "Repository version recorded",
        )
        job.status = JobStatus.SUCCEEDED
        job.progress = 100
        job.current_stage = None
        job.finished_at = job_svc.now()
        session.commit()
        log.info("ingestion succeeded", extra={"job_id": str(job.id), "commit": version.commit_sha})
