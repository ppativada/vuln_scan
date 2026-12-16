"""Test fixtures.

Tests run against a real PostgreSQL database (``ARGUS_TEST_DATABASE_URL``) because the
schema uses PostgreSQL features (JSONB, native enums, regex CHECK constraints). The
schema is created with the real Alembic migrations, so migrations are tested too.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

TEST_DB = os.environ.get(
    "ARGUS_TEST_DATABASE_URL", "postgresql+psycopg://postgres@127.0.0.1:5432/argus_test"
)
_STORAGE = Path(tempfile.mkdtemp(prefix="argus-test-storage-"))
os.environ.update(
    ARGUS_DATABASE_URL=TEST_DB,
    ARGUS_ENVIRONMENT="test",
    ARGUS_STORAGE_ROOT=str(_STORAGE),
    ARGUS_GIT_ALLOW_LOCAL_SOURCES="true",
    ARGUS_LOG_JSON="false",
    ARGUS_LOG_LEVEL="WARNING",
)

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from argus.api.deps import get_dispatcher  # noqa: E402
from argus.api.main import create_app  # noqa: E402
from argus.core.config import get_settings  # noqa: E402
from argus.db.session import get_engine, get_sessionmaker  # noqa: E402
from argus.indexing.pipeline import IndexingPipeline  # noqa: E402
from argus.ingestion.pipeline import IngestionPipeline  # noqa: E402
from argus.services.indexing import index_after_ingest  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]


def alembic_config() -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.attributes["database_url"] = TEST_DB
    cfg.attributes["configure_logger"] = False
    return cfg


def reset_schema() -> None:
    with get_engine().begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))


@pytest.fixture(scope="session", autouse=True)
def _database() -> Iterator[None]:
    reset_schema()
    command.upgrade(alembic_config(), "head")
    yield
    get_engine().dispose()


@pytest.fixture(autouse=True)
def _clean_tables() -> Iterator[None]:
    yield
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "TRUNCATE analysis_stages, analysis_jobs, repository_versions, repositories, "
                "projects CASCADE"
            )
        )


@pytest.fixture
def settings():  # type: ignore[no-untyped-def]
    return get_settings()


@pytest.fixture
def session_factory():  # type: ignore[no-untyped-def]
    return get_sessionmaker()


class SyncDispatcher:
    """Runs jobs inline instead of via Celery; records what was dispatched.

    Mirrors the worker: a successful ingestion chains an indexing job when ``chain_index``.
    """

    def __init__(self, run: bool = True, chain_index: bool = False) -> None:
        self.run = run
        self.chain_index = chain_index
        self.dispatched: list[uuid.UUID] = []
        self.indexed: list[uuid.UUID] = []
        self.revoked: list[str] = []

    def dispatch_ingest(self, job_id: uuid.UUID) -> str:
        self.dispatched.append(job_id)
        if self.run:
            IngestionPipeline(get_settings(), get_sessionmaker()).run(job_id)
            if self.chain_index:
                with get_sessionmaker()() as s:
                    index_after_ingest(s, job_id, self)
        return f"sync-{job_id}"

    def dispatch_index(self, job_id: uuid.UUID) -> str:
        self.indexed.append(job_id)
        if self.run:
            IndexingPipeline(get_settings(), get_sessionmaker()).run(job_id)
        return f"sync-index-{job_id}"

    def revoke(self, task_id: str) -> None:
        self.revoked.append(task_id)


@pytest.fixture
def dispatcher() -> SyncDispatcher:
    return SyncDispatcher()


@pytest.fixture
def client(dispatcher: SyncDispatcher) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[get_dispatcher] = lambda: dispatcher
    with TestClient(app) as c:
        yield c


def _git(cwd: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Argus Test",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "Argus Test",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    return subprocess.run(
        ["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True
    ).stdout.strip()


PLUGIN_V1 = """<?php
/**
 * Plugin Name: Argus Fixture Plugin
 * Version: 1.0.0
 * Requires PHP: 7.4
 */
add_action('wp_ajax_argus_fixture', 'argus_fixture_handler');
function argus_fixture_handler() { echo esc_html($_GET['q'] ?? ''); }
"""


@pytest.fixture
def local_repo(tmp_path: Path) -> dict[str, str]:
    """A small local git repository shaped like a WordPress plugin, with history:

    c1 (annotated tag v1.0.0) -> c2 (lightweight tag v1.1.0, branch main)
    plus a branch ``feature`` at c1, and a symlink pointing outside the repo.
    """
    repo = tmp_path / "fixture-plugin"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "argus-fixture.php").write_text(PLUGIN_V1)
    (repo / "readme.txt").write_text("=== Argus Fixture ===\nStable tag: 1.0.0\n")
    (repo / "includes").mkdir()
    (repo / "includes" / "admin.php").write_text("<?php\nfunction argus_admin() {}\n")
    (repo / "assets.js").write_text("console.log('x');\n")
    os.symlink("/etc/passwd", repo / "escape-link")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "initial release")
    c1 = _git(repo, "rev-parse", "HEAD")
    _git(repo, "tag", "-a", "v1.0.0", "-m", "release 1.0.0")
    _git(repo, "branch", "feature")
    (repo / "includes" / "rest.php").write_text("<?php\nfunction argus_rest() {}\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "add REST handler")
    c2 = _git(repo, "rev-parse", "HEAD")
    _git(repo, "tag", "v1.1.0")
    return {"path": str(repo), "c1": c1, "c2": c2}
