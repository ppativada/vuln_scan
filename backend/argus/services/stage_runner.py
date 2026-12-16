"""Shared skeleton for background jobs made of named stages (ingestion, indexing, ...).

Each stage commits its state so the API/dashboard can watch progress live, and the job
checks for a cancellation request at every stage boundary.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from argus.core.config import Settings
from argus.core.errors import JobCancelled, JobError
from argus.models import AnalysisJob, JobStatus, StageStatus
from argus.services import jobs as job_svc

log = logging.getLogger(__name__)


class StagedJobRunner:
    #: Used in log messages ("ingestion started", ...).
    label = "job"

    def __init__(self, settings: Settings, session_factory: sessionmaker[Session]) -> None:
        self.settings = settings
        self.session_factory = session_factory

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

    # ----------------------------------------------------------------- hooks

    def _run(self, session: Session, job: AnalysisJob) -> None:
        raise NotImplementedError

    def _on_stopped(self, session: Session, job: AnalysisJob) -> None:
        """Called after a failure or cancellation has been recorded (clean-up hook)."""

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
            log.info(f"{self.label} started", extra={"job_id": str(job_id)})
            try:
                self._run(session, job)
            except JobCancelled:
                session.rollback()
                job_svc.mark_cancelled(job)
                log.info(f"{self.label} cancelled", extra={"job_id": str(job_id)})
            except JobError as exc:
                session.rollback()
                self._fail(job, str(exc))
                log.warning(
                    f"{self.label} failed", extra={"job_id": str(job_id), "error": str(exc)}
                )
            except Exception as exc:
                session.rollback()
                self._fail(job, f"Internal error ({type(exc).__name__}); see worker logs")
                log.exception(f"{self.label} crashed", extra={"job_id": str(job_id)})
            session.commit()
            if job.status != JobStatus.SUCCEEDED:
                try:
                    self._on_stopped(session, job)
                    session.commit()
                except Exception:
                    session.rollback()
                    log.exception(f"{self.label} clean-up failed", extra={"job_id": str(job_id)})
            return job.status
