from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from argus.db.base import Base, Timestamps, UUIDPrimaryKey

if TYPE_CHECKING:
    from argus.models.repository import Repository


class Project(UUIDPrimaryKey, Timestamps, Base):
    """A research project: a named collection of repositories under investigation."""

    __tablename__ = "projects"

    name: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    slug: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)

    repositories: Mapped[list[Repository]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
