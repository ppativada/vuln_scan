from __future__ import annotations

import enum


class SourceType(enum.StrEnum):
    GIT = "git"


class RefType(enum.StrEnum):
    COMMIT = "commit"
    TAG = "tag"
    BRANCH = "branch"
    HEAD = "head"


class VersionStatus(enum.StrEnum):
    PENDING = "pending"
    READY = "ready"
    FAILED = "failed"


class JobType(enum.StrEnum):
    INGEST_REPOSITORY = "ingest_repository"


class JobStatus(enum.StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        return self in {JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED}


class StageStatus(enum.StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"
