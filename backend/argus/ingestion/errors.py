from __future__ import annotations

from argus.core.errors import JobCancelled, JobError

__all__ = ["GitCommandError", "IngestionError", "JobCancelled", "SourcePolicyError"]


class IngestionError(JobError):
    """An expected, user-reportable ingestion failure (bad URL, unknown ref, too large...)."""


class SourcePolicyError(IngestionError):
    """The repository source is not allowed by the configured source policy."""


class GitCommandError(IngestionError):
    pass
