from __future__ import annotations


class IngestionError(Exception):
    """An expected, user-reportable ingestion failure (bad URL, unknown ref, too large...)."""


class SourcePolicyError(IngestionError):
    """The repository source is not allowed by the configured source policy."""


class GitCommandError(IngestionError):
    pass


class JobCancelled(Exception):
    pass
