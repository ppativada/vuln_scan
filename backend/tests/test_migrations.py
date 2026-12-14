"""Migrations: models and migration history must agree, and downgrade must be clean."""

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text

from argus.db.base import Base
from argus.db.session import get_engine
from tests.conftest import alembic_config


def test_models_match_migrations():
    with get_engine().connect() as conn:
        diff = compare_metadata(
            MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata
        )
    assert diff == []


def test_downgrade_and_upgrade_roundtrip():
    cfg = alembic_config()
    command.downgrade(cfg, "base")
    with get_engine().connect() as conn:
        tables = conn.execute(
            text(
                "select count(*) from information_schema.tables where table_schema='public' "
                "and table_name <> 'alembic_version'"
            )
        ).scalar()
        enums = conn.execute(text("select count(*) from pg_type where typtype='e'")).scalar()
    assert tables == 0 and enums == 0
    command.upgrade(cfg, "head")


def test_commit_sha_check_constraint(session_factory):
    import pytest
    from sqlalchemy.exc import IntegrityError

    from argus.models import Project, RefType, Repository, RepositoryVersion

    with session_factory() as s:
        p = Project(name="c", slug="c")
        r = Repository(project=p, url="u", canonical_url="u", name="n")
        s.add_all([p, r])
        s.flush()
        s.add(
            RepositoryVersion(repository_id=r.id, commit_sha="NOT-A-SHA", ref_type=RefType.COMMIT)
        )
        with pytest.raises(IntegrityError):
            s.flush()
