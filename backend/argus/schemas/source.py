"""API contracts for the source index (Milestone 2)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from argus.models import CallKind, CallTarget, ClassKind, FunctionKind, IndexStatus, ParseStatus
from argus.schemas.api import ORM


class SourceIndexOut(ORM):
    id: uuid.UUID
    repository_version_id: uuid.UUID
    job_id: uuid.UUID | None
    status: IndexStatus
    extractor_version: str | None
    parser_version: str | None
    php_version: str | None
    stats: dict[str, Any] | None
    frameworks: list[dict[str, Any]] | None
    primary_framework: str | None
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None


class SourceIndexListItem(SourceIndexOut):
    project_id: uuid.UUID
    repository_id: uuid.UUID
    repository_name: str
    repository_owner: str | None
    commit_sha: str
    requested_ref: str | None


class SourceFileOut(ORM):
    id: uuid.UUID
    repository_version_id: uuid.UUID
    path: str
    sha256: str
    size_bytes: int
    line_count: int | None
    is_vendor: bool
    is_test: bool
    parse_status: ParseStatus
    parse_errors: list[dict[str, Any]] | None
    namespaces: list[str] | None
    class_count: int
    function_count: int


class ClassOut(ORM):
    id: uuid.UUID
    file_id: uuid.UUID
    kind: ClassKind
    name: str | None
    fqn: str
    namespace: str | None
    extends: list[str]
    implements: list[str]
    traits: list[str]
    is_abstract: bool
    is_final: bool
    is_anonymous: bool
    start_line: int
    end_line: int
    file_path: str | None = None


class FunctionOut(ORM):
    id: uuid.UUID
    file_id: uuid.UUID
    class_id: uuid.UUID | None
    parent_function_id: uuid.UUID | None
    kind: FunctionKind
    name: str | None
    fqn: str
    class_fqn: str | None
    visibility: str | None
    is_static: bool
    is_abstract: bool
    params: list[dict[str, Any]]
    return_type: str | None
    start_line: int
    end_line: int
    metrics: dict[str, int] | None
    superglobal_reads: int
    file_path: str | None = None


class IncludeOut(ORM):
    id: uuid.UUID
    file_id: uuid.UUID
    function_id: uuid.UUID | None
    line: int
    kind: str
    template: str | None
    resolved_file_id: uuid.UUID | None
    resolution: str
    confidence: float
    file_path: str | None = None
    resolved_path: str | None = None


class GlobalUseOut(ORM):
    id: uuid.UUID
    file_id: uuid.UUID
    function_id: uuid.UUID | None
    line: int
    kind: str
    name: str
    key: str | None
    file_path: str | None = None
    function_fqn: str | None = None


class CallSiteOut(ORM):
    id: uuid.UUID
    file_id: uuid.UUID
    line: int
    call_kind: CallKind
    caller_function_id: uuid.UUID | None
    callee_name: str | None
    callee_class: str | None
    callee_fqn: str | None
    callee_function_id: uuid.UUID | None
    target: CallTarget
    resolution: str
    confidence: float
    receiver: str | None
    arguments: list[dict[str, Any]] | None
    candidate_count: int | None
    file_path: str | None = None
    caller_fqn: str | None = None


class RegistrationOut(ORM):
    id: uuid.UUID
    file_id: uuid.UUID
    function_id: uuid.UUID | None
    line: int
    framework: str
    kind: str
    name: str | None
    http_methods: list[str] | None
    callback: str | None
    callback_function_id: uuid.UUID | None
    callback_resolution: str | None
    confidence: float
    details: dict[str, Any] | None
    file_path: str | None = None


class DependencyOut(ORM):
    id: uuid.UUID
    name: str
    constraint: str | None
    locked_version: str | None
    locked_reference: str | None
    is_dev: bool
    is_direct: bool
    is_platform: bool
    package_type: str | None
    source_url: str | None
    license: list[str] | None
    required_by: list[str] | None


class FileDetailOut(BaseModel):
    file: SourceFileOut
    imports: list[dict[str, Any]] | None
    classes: list[ClassOut]
    functions: list[FunctionOut]
    includes: list[IncludeOut]
    included_by: list[IncludeOut]
    registrations: list[RegistrationOut]
    globals: list[GlobalUseOut]


class ClassDetailOut(BaseModel):
    cls: ClassOut
    attributes: list[dict[str, Any]] | None
    annotations: list[dict[str, Any]] | None
    properties: list[dict[str, Any]] | None
    methods: list[FunctionOut]
    parents: list[ClassOut]
    children: list[ClassOut]


class FunctionDetailOut(BaseModel):
    function: FunctionOut
    attributes: list[dict[str, Any]] | None
    annotations: list[dict[str, Any]] | None
    callers: list[CallSiteOut]
    callees: list[CallSiteOut]
    entry_points: list[RegistrationOut]
    registered_here: list[RegistrationOut]
    globals: list[GlobalUseOut]
    closures: list[FunctionOut]


class GraphNode(BaseModel):
    id: str
    function_id: uuid.UUID | None
    label: str
    kind: str  # function kind, or "external"/"internal"/"entry_point"
    depth: int
    file_path: str | None = None
    line: int | None = None


class GraphEdge(BaseModel):
    source: str
    target: str
    kind: str
    line: int | None
    confidence: float
    resolution: str


class ReachabilityOut(BaseModel):
    root: uuid.UUID
    direction: str
    max_depth: int
    min_confidence: float
    truncated: bool
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    entry_points: list[RegistrationOut]


class SearchOut(BaseModel):
    query: str
    files: list[SourceFileOut]
    classes: list[ClassOut]
    functions: list[FunctionOut]
    call_sites: int
