"""Pydantic request/response contracts for the HTTP API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from argus.models import (
    IndexStatus,
    JobStatus,
    JobType,
    RefType,
    SourceType,
    StageStatus,
    VersionStatus,
)

T = TypeVar("T")


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


# ---- projects ---------------------------------------------------------------


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=10_000)


class ProjectOut(ORM):
    id: uuid.UUID
    name: str
    slug: str
    description: str | None
    created_at: datetime
    updated_at: datetime
    repository_count: int = 0


# ---- repositories -----------------------------------------------------------


class RepositoryCreate(BaseModel):
    url: str = Field(min_length=1, max_length=2048, examples=["https://github.com/owner/name"])


class RepositoryOut(ORM):
    id: uuid.UUID
    project_id: uuid.UUID
    source_type: SourceType
    url: str
    canonical_url: str
    host: str | None
    owner: str | None
    name: str
    primary_language: str | None
    framework: str | None
    license: str | None
    last_ingested_at: datetime | None
    created_at: datetime


class RepositoryVersionOut(ORM):
    id: uuid.UUID
    repository_id: uuid.UUID
    commit_sha: str
    tree_sha: str | None
    requested_ref: str | None
    ref_type: RefType
    release_version: str | None
    commit_date: datetime | None
    commit_author: str | None
    commit_subject: str | None
    status: VersionStatus
    storage_path: str | None
    size_bytes: int | None
    file_count: int | None
    php_file_count: int | None
    primary_language: str | None
    language_stats: dict[str, Any] | None
    framework: str | None
    framework_evidence: list[dict[str, Any]] | None
    license: str | None
    php_version_constraint: str | None
    composer_metadata: dict[str, Any] | None
    ingested_at: datetime | None
    source_index: SourceIndexBrief | None = None


class SourceIndexBrief(ORM):
    status: IndexStatus
    primary_framework: str | None
    finished_at: datetime | None


class IngestRequest(BaseModel):
    ref: str | None = Field(
        default=None,
        max_length=255,
        description="Full 40-character commit SHA, tag, or branch. Omit for the remote HEAD.",
    )
    index: bool = Field(
        default=True,
        description="Queue PHP source indexing when ingestion succeeds (if the server has "
        "ARGUS_INDEX_AFTER_INGEST enabled and the version isn't indexed yet).",
    )


# ---- jobs -------------------------------------------------------------------


class StageOut(ORM):
    name: str
    position: int
    status: StageStatus
    message: str | None
    details: dict[str, Any] | None
    started_at: datetime | None
    finished_at: datetime | None


class JobOut(ORM):
    id: uuid.UUID
    job_type: JobType
    status: JobStatus
    project_id: uuid.UUID
    repository_id: uuid.UUID | None
    repository_version_id: uuid.UUID | None
    parameters: dict[str, Any]
    result: dict[str, Any] | None
    progress: int
    current_stage: str | None
    cancel_requested: bool
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    stages: list[StageOut]


# ---- system -----------------------------------------------------------------


class ComponentHealth(BaseModel):
    name: str
    ok: bool
    detail: str | None = None


class HealthOut(BaseModel):
    status: str
    version: str
    components: list[ComponentHealth]


class StatsOut(BaseModel):
    projects: int
    repositories: int
    repository_versions: int
    indexed_versions: int = 0
    jobs_by_status: dict[str, int]
