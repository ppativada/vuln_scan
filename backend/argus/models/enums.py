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
    INDEX_SOURCE = "index_source"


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


class IndexStatus(enum.StrEnum):
    RUNNING = "running"
    READY = "ready"
    FAILED = "failed"


class ParseStatus(enum.StrEnum):
    OK = "ok"
    PARTIAL = "partial"  # parsed with recoverable syntax errors
    ERROR = "error"
    SKIPPED = "skipped"  # not parsed (too large, unreadable, limit reached)


class ClassKind(enum.StrEnum):
    CLASS = "class"
    INTERFACE = "interface"
    TRAIT = "trait"
    ENUM = "enum"


class FunctionKind(enum.StrEnum):
    FUNCTION = "function"
    METHOD = "method"
    CLOSURE = "closure"
    ARROW_FUNCTION = "arrow_function"


class CallKind(enum.StrEnum):
    FUNCTION = "function"
    METHOD = "method"
    STATIC = "static"
    NEW = "new"
    CALLBACK = "callback"  # a callable registered/passed by name, e.g. add_action(.., 'fn')


class CallTarget(enum.StrEnum):
    PROJECT = "project"  # resolved to a function/method defined in this repository version
    INTERNAL = "internal"  # a PHP built-in function
    EXTERNAL = "external"  # named, but not defined here (framework core, extension, dependency)
    UNKNOWN = "unknown"  # dynamic or unresolvable
