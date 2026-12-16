"""ORM models. Importing this package registers every table on ``Base.metadata``."""

from argus.models.enums import (
    CallKind,
    CallTarget,
    ClassKind,
    FunctionKind,
    IndexStatus,
    JobStatus,
    JobType,
    ParseStatus,
    RefType,
    SourceType,
    StageStatus,
    VersionStatus,
)
from argus.models.job import AnalysisJob, AnalysisStage
from argus.models.project import Project
from argus.models.repository import Repository, RepositoryVersion
from argus.models.source import (
    CallGraphEdge,
    ComposerDependency,
    FrameworkRegistration,
    SourceClass,
    SourceFile,
    SourceFunction,
    SourceGlobalUse,
    SourceInclude,
    SourceIndex,
)

__all__ = [
    "AnalysisJob",
    "AnalysisStage",
    "CallGraphEdge",
    "CallKind",
    "CallTarget",
    "ClassKind",
    "ComposerDependency",
    "FrameworkRegistration",
    "FunctionKind",
    "IndexStatus",
    "JobStatus",
    "JobType",
    "ParseStatus",
    "Project",
    "RefType",
    "Repository",
    "RepositoryVersion",
    "SourceClass",
    "SourceFile",
    "SourceFunction",
    "SourceGlobalUse",
    "SourceInclude",
    "SourceIndex",
    "SourceType",
    "StageStatus",
    "VersionStatus",
]
