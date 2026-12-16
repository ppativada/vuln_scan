"""Source-code intelligence (Milestone 2): the structured index of one repository version.

Every row carries ``repository_version_id`` so it stays traceable to the exact commit it
was derived from, and deleting a version removes its index. Relationships that are
*inferred* (call targets, include targets, registration callbacks) store a ``resolution``
label and a ``confidence`` instead of pretending to be facts.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from argus.db.base import Base, Timestamps, UUIDPrimaryKey, pg_enum
from argus.models.enums import (
    CallKind,
    CallTarget,
    ClassKind,
    FunctionKind,
    IndexStatus,
    ParseStatus,
)

_VERSION_FK = "repository_versions.id"


def _version_id() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey(_VERSION_FK, ondelete="CASCADE"), nullable=False, index=True)


def _file_id() -> Mapped[uuid.UUID]:
    return mapped_column(
        ForeignKey("source_files.id", ondelete="CASCADE"), nullable=False, index=True
    )


def _function_id_nullable() -> Mapped[uuid.UUID | None]:
    return mapped_column(ForeignKey("source_functions.id", ondelete="CASCADE"), index=True)


class SourceIndex(UUIDPrimaryKey, Timestamps, Base):
    """Status and summary of the source index of one repository version."""

    __tablename__ = "source_indexes"

    repository_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(_VERSION_FK, ondelete="CASCADE"), nullable=False, unique=True
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("analysis_jobs.id", ondelete="SET NULL")
    )
    status: Mapped[IndexStatus] = mapped_column(
        pg_enum(IndexStatus, "index_status"), nullable=False
    )
    extractor_version: Mapped[str | None] = mapped_column(String(32))
    parser_version: Mapped[str | None] = mapped_column(String(32))
    php_version: Mapped[str | None] = mapped_column(String(32))
    stats: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    frameworks: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    primary_framework: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SourceFile(UUIDPrimaryKey, Base):
    __tablename__ = "source_files"
    __table_args__ = (UniqueConstraint("repository_version_id", "path"),)

    repository_version_id: Mapped[uuid.UUID] = _version_id()
    path: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    line_count: Mapped[int | None] = mapped_column(Integer)
    is_vendor: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_test: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    parse_status: Mapped[ParseStatus] = mapped_column(
        pg_enum(ParseStatus, "parse_status"), nullable=False
    )
    parse_errors: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    namespaces: Mapped[list[str] | None] = mapped_column(JSONB)
    imports: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    class_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    function_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class SourceClass(UUIDPrimaryKey, Base):
    """A class, interface, trait or enum declaration."""

    __tablename__ = "source_classes"
    __table_args__ = (
        Index("ix_source_classes_version_fqn_lower", "repository_version_id", text("lower(fqn)")),
        Index("ix_source_classes_version_name_lower", "repository_version_id", text("lower(name)")),
    )

    repository_version_id: Mapped[uuid.UUID] = _version_id()
    file_id: Mapped[uuid.UUID] = _file_id()
    kind: Mapped[ClassKind] = mapped_column(pg_enum(ClassKind, "class_kind"), nullable=False)
    name: Mapped[str | None] = mapped_column(String(255))
    fqn: Mapped[str] = mapped_column(Text, nullable=False)
    namespace: Mapped[str | None] = mapped_column(Text)
    extends: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    implements: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    traits: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    is_abstract: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_final: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_anonymous: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    start_line: Mapped[int] = mapped_column(Integer, nullable=False)
    end_line: Mapped[int] = mapped_column(Integer, nullable=False)
    attributes: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    annotations: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    properties: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)


class SourceFunction(UUIDPrimaryKey, Base):
    """A function, method, closure or arrow function."""

    __tablename__ = "source_functions"
    __table_args__ = (
        Index("ix_source_functions_version_fqn_lower", "repository_version_id", text("lower(fqn)")),
        Index(
            "ix_source_functions_version_name_lower", "repository_version_id", text("lower(name)")
        ),
    )

    repository_version_id: Mapped[uuid.UUID] = _version_id()
    file_id: Mapped[uuid.UUID] = _file_id()
    class_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("source_classes.id", ondelete="CASCADE"), index=True
    )
    parent_function_id: Mapped[uuid.UUID | None] = _function_id_nullable()
    kind: Mapped[FunctionKind] = mapped_column(
        pg_enum(FunctionKind, "function_kind"), nullable=False
    )
    name: Mapped[str | None] = mapped_column(String(255))
    fqn: Mapped[str] = mapped_column(Text, nullable=False)
    class_fqn: Mapped[str | None] = mapped_column(Text)
    visibility: Mapped[str | None] = mapped_column(String(16))
    is_static: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_abstract: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    params: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    return_type: Mapped[str | None] = mapped_column(Text)
    start_line: Mapped[int] = mapped_column(Integer, nullable=False)
    end_line: Mapped[int] = mapped_column(Integer, nullable=False)
    attributes: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    annotations: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    metrics: Mapped[dict[str, int] | None] = mapped_column(JSONB)
    superglobal_reads: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class CallGraphEdge(UUIDPrimaryKey, Base):
    """One call site. ``caller_function_id`` is NULL for file-scope code.

    ``callee_function_id`` is set only when the target was resolved to a definition in the
    same repository version; ``resolution``/``confidence`` say how.
    """

    __tablename__ = "call_graph_edges"
    __table_args__ = (
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
        Index(
            "ix_call_graph_edges_version_callee_lower",
            "repository_version_id",
            text("lower(callee_name)"),
        ),
    )

    repository_version_id: Mapped[uuid.UUID] = _version_id()
    file_id: Mapped[uuid.UUID] = _file_id()
    caller_function_id: Mapped[uuid.UUID | None] = _function_id_nullable()
    line: Mapped[int] = mapped_column(Integer, nullable=False)
    call_kind: Mapped[CallKind] = mapped_column(pg_enum(CallKind, "call_kind"), nullable=False)
    callee_name: Mapped[str | None] = mapped_column(Text)
    callee_class: Mapped[str | None] = mapped_column(Text)
    callee_fqn: Mapped[str | None] = mapped_column(Text)
    callee_function_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("source_functions.id", ondelete="SET NULL"), index=True
    )
    target: Mapped[CallTarget] = mapped_column(pg_enum(CallTarget, "call_target"), nullable=False)
    resolution: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    receiver: Mapped[str | None] = mapped_column(Text)
    arguments: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    candidate_count: Mapped[int | None] = mapped_column(Integer)


class SourceInclude(UUIDPrimaryKey, Base):
    __tablename__ = "source_includes"
    __table_args__ = (
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
    )

    repository_version_id: Mapped[uuid.UUID] = _version_id()
    file_id: Mapped[uuid.UUID] = _file_id()
    function_id: Mapped[uuid.UUID | None] = _function_id_nullable()
    line: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    template: Mapped[str | None] = mapped_column(Text)
    expression: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    resolved_file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("source_files.id", ondelete="SET NULL")
    )
    resolution: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)


class SourceGlobalUse(UUIDPrimaryKey, Base):
    """A superglobal access (``$_GET['id']``) or ``global $x`` statement."""

    __tablename__ = "source_global_uses"
    __table_args__ = (Index("ix_source_global_uses_version_name", "repository_version_id", "name"),)

    repository_version_id: Mapped[uuid.UUID] = _version_id()
    file_id: Mapped[uuid.UUID] = _file_id()
    function_id: Mapped[uuid.UUID | None] = _function_id_nullable()
    line: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    key: Mapped[str | None] = mapped_column(Text)


class FrameworkRegistration(UUIDPrimaryKey, Base):
    """A framework entry point: WordPress hook/AJAX/REST/shortcode registration, a Laravel
    or Symfony route, a Drupal hook implementation, ..."""

    __tablename__ = "framework_registrations"
    __table_args__ = (
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
        Index("ix_framework_registrations_version_kind", "repository_version_id", "kind"),
    )

    repository_version_id: Mapped[uuid.UUID] = _version_id()
    file_id: Mapped[uuid.UUID] = _file_id()
    function_id: Mapped[uuid.UUID | None] = _function_id_nullable()
    line: Mapped[int] = mapped_column(Integer, nullable=False)
    framework: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(48), nullable=False)
    name: Mapped[str | None] = mapped_column(Text)
    http_methods: Mapped[list[str] | None] = mapped_column(JSONB)
    callback: Mapped[str | None] = mapped_column(Text)
    callback_function_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("source_functions.id", ondelete="SET NULL"), index=True
    )
    callback_resolution: Mapped[str | None] = mapped_column(String(32))
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class ComposerDependency(UUIDPrimaryKey, Base):
    __tablename__ = "composer_dependencies"
    __table_args__ = (UniqueConstraint("repository_version_id", "name"),)

    repository_version_id: Mapped[uuid.UUID] = _version_id()
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    constraint: Mapped[str | None] = mapped_column(String(255))
    locked_version: Mapped[str | None] = mapped_column(String(128))
    locked_reference: Mapped[str | None] = mapped_column(String(128))
    is_dev: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_direct: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_platform: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    package_type: Mapped[str | None] = mapped_column(String(64))
    source_url: Mapped[str | None] = mapped_column(Text)
    license: Mapped[list[str] | None] = mapped_column(JSONB)
    required_by: Mapped[list[str] | None] = mapped_column(JSONB)
