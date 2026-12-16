from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from argus.db.base import Base, Timestamps, UUIDPrimaryKey, pg_enum
from argus.models.enums import RefType, SourceType, VersionStatus

if TYPE_CHECKING:
    from argus.models.project import Project
    from argus.models.source import SourceIndex


class Repository(UUIDPrimaryKey, Timestamps, Base):
    """A source repository registered in a project. Identity is its canonical URL."""

    __tablename__ = "repositories"
    __table_args__ = (UniqueConstraint("project_id", "canonical_url"),)

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_type: Mapped[SourceType] = mapped_column(
        pg_enum(SourceType, "source_type"), nullable=False, default=SourceType.GIT
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    host: Mapped[str | None] = mapped_column(String(255))
    owner: Mapped[str | None] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(255), nullable=False)

    # Values below are refreshed from the most recent successful ingestion.
    primary_language: Mapped[str | None] = mapped_column(String(64))
    framework: Mapped[str | None] = mapped_column(String(64))
    license: Mapped[str | None] = mapped_column(String(128))
    last_ingested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    project: Mapped[Project] = relationship(back_populates="repositories")
    versions: Mapped[list[RepositoryVersion]] = relationship(
        back_populates="repository",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="RepositoryVersion.created_at.desc()",
    )


class RepositoryVersion(UUIDPrimaryKey, Timestamps, Base):
    """One immutable snapshot of a repository at an exact commit.

    Every later research artifact (source index, findings, ...) hangs off this row so it
    stays traceable to the exact code it was derived from.
    """

    __tablename__ = "repository_versions"
    __table_args__ = (
        UniqueConstraint("repository_id", "commit_sha"),
        CheckConstraint("commit_sha ~ '^[0-9a-f]{40}$'", name="commit_sha_hex40"),
    )

    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    commit_sha: Mapped[str] = mapped_column(String(40), nullable=False)
    tree_sha: Mapped[str | None] = mapped_column(String(40))
    requested_ref: Mapped[str | None] = mapped_column(String(255))
    ref_type: Mapped[RefType] = mapped_column(pg_enum(RefType, "ref_type"), nullable=False)
    release_version: Mapped[str | None] = mapped_column(String(128))

    commit_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    commit_author: Mapped[str | None] = mapped_column(String(255))
    commit_subject: Mapped[str | None] = mapped_column(Text)

    status: Mapped[VersionStatus] = mapped_column(
        pg_enum(VersionStatus, "version_status"), nullable=False, default=VersionStatus.PENDING
    )
    storage_path: Mapped[str | None] = mapped_column(Text)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    file_count: Mapped[int | None] = mapped_column(Integer)
    php_file_count: Mapped[int | None] = mapped_column(Integer)

    primary_language: Mapped[str | None] = mapped_column(String(64))
    language_stats: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    framework: Mapped[str | None] = mapped_column(String(64))
    framework_evidence: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    license: Mapped[str | None] = mapped_column(String(128))
    php_version_constraint: Mapped[str | None] = mapped_column(String(128))
    composer_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    repository: Mapped[Repository] = relationship(back_populates="versions")
    source_index: Mapped[SourceIndex | None] = relationship(
        viewonly=True, lazy="selectin", uselist=False
    )
