"""Ingestion pipeline against a local fixture repository (no network)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from sqlalchemy import select

from argus.ingestion.git_ops import GitClient
from argus.ingestion.pipeline import IngestionPipeline
from argus.models import (
    AnalysisJob,
    JobStatus,
    Project,
    RefType,
    Repository,
    RepositoryVersion,
    StageStatus,
)
from argus.services import jobs as job_svc
from argus.services.repositories import register_repository


def _setup(session_factory, settings, repo_path: str, ref: str | None):
    with session_factory() as s:
        p = Project(name=f"p-{os.urandom(3).hex()}", slug=f"p-{os.urandom(3).hex()}")
        s.add(p)
        s.flush()
        r = register_repository(s, settings, p, repo_path)
        job = job_svc.create_ingest_job(s, p.id, r.id, ref)
        s.commit()
        return p.id, r.id, job.id


def _run(session_factory, settings, job_id):
    return IngestionPipeline(settings, session_factory).run(job_id)


def _load(session_factory, job_id) -> AnalysisJob:
    with session_factory() as s:
        job = job_svc.get_job(s, job_id)
        assert job is not None
        s.expunge_all()
        return job


@pytest.mark.parametrize(
    ("ref_key", "ref_type", "expect_commit"),
    [
        ("c1", RefType.COMMIT, "c1"),
        ("v1.0.0", RefType.TAG, "c1"),
        ("v1.1.0", RefType.TAG, "c2"),
        ("feature", RefType.BRANCH, "c1"),
        ("main", RefType.BRANCH, "c2"),
        (None, RefType.HEAD, "c2"),
    ],
)
def test_ingest_resolves_refs(
    session_factory, settings, local_repo, ref_key, ref_type, expect_commit
):
    ref = local_repo[ref_key] if ref_key in ("c1", "c2") else ref_key
    _, repo_id, job_id = _setup(session_factory, settings, local_repo["path"], ref)
    assert _run(session_factory, settings, job_id) == JobStatus.SUCCEEDED

    job = _load(session_factory, job_id)
    assert job.progress == 100
    assert all(st.status == StageStatus.SUCCEEDED for st in job.stages)
    with session_factory() as s:
        v = s.scalars(
            select(RepositoryVersion).where(RepositoryVersion.repository_id == repo_id)
        ).one()
        assert v.commit_sha == local_repo[expect_commit]
        assert v.ref_type == ref_type
        assert v.framework == "wordpress-plugin"
        assert v.php_version_constraint == ">=7.4"
        assert job.repository_version_id == v.id
        snap = settings.storage_root / v.storage_path
        assert (snap / "argus-fixture.php").is_file()
        assert (snap / "includes" / "rest.php").exists() == (expect_commit == "c2")
        assert not (snap / ".git").exists()
        repo = s.get(Repository, repo_id)
        assert repo.framework == "wordpress-plugin" and repo.last_ingested_at is not None


def test_tag_sets_release_version(session_factory, settings, local_repo):
    _, _, job_id = _setup(session_factory, settings, local_repo["path"], "v1.1.0")
    _run(session_factory, settings, job_id)
    with session_factory() as s:
        v = s.scalars(select(RepositoryVersion)).one()
        assert v.release_version == "v1.1.0"
        assert v.commit_subject == "add REST handler"


def test_symlink_is_materialised_as_plain_file(session_factory, settings, local_repo):
    _, _, job_id = _setup(session_factory, settings, local_repo["path"], "v1.0.0")
    _run(session_factory, settings, job_id)
    with session_factory() as s:
        v = s.scalars(select(RepositoryVersion)).one()
    link = settings.storage_root / v.storage_path / "escape-link"
    assert link.exists() and not link.is_symlink()
    assert link.read_text() == "/etc/passwd"  # the link *target text*, not the file


def test_reingest_same_commit_reuses_snapshot(session_factory, settings, local_repo):
    project_id, repo_id, job1 = _setup(session_factory, settings, local_repo["path"], "v1.0.0")
    _run(session_factory, settings, job1)
    with session_factory() as s:
        job2 = job_svc.create_ingest_job(s, project_id, repo_id, local_repo["c1"]).id
        s.commit()
    assert _run(session_factory, settings, job2) == JobStatus.SUCCEEDED
    j2 = _load(session_factory, job2)
    assert j2.result["reused_existing_snapshot"] is True
    assert job_svc.stage_by_name(j2, "fetch").status == StageStatus.SKIPPED
    with session_factory() as s:
        assert len(s.scalars(select(RepositoryVersion)).all()) == 1


def test_second_commit_is_fetched_into_same_cache(session_factory, settings, local_repo):
    project_id, repo_id, job1 = _setup(session_factory, settings, local_repo["path"], "v1.0.0")
    _run(session_factory, settings, job1)
    with session_factory() as s:
        job2 = job_svc.create_ingest_job(s, project_id, repo_id, "main").id
        s.commit()
    assert _run(session_factory, settings, job2) == JobStatus.SUCCEEDED
    with session_factory() as s:
        shas = {v.commit_sha for v in s.scalars(select(RepositoryVersion))}
    assert shas == {local_repo["c1"], local_repo["c2"]}


@pytest.mark.parametrize(
    ("ref", "needle"),
    [
        ("does-not-exist", "was not found"),
        ("abc1234", "abbreviated commit SHAs"),
        ("0" * 40, "failed"),
    ],
)
def test_unknown_ref_fails_cleanly(session_factory, settings, local_repo, ref, needle):
    _, _, job_id = _setup(session_factory, settings, local_repo["path"], ref)
    assert _run(session_factory, settings, job_id) == JobStatus.FAILED
    job = _load(session_factory, job_id)
    assert needle in job.error_message
    failed = [st for st in job.stages if st.status == StageStatus.FAILED]
    assert len(failed) == 1
    assert all(
        st.status in (StageStatus.SUCCEEDED, StageStatus.SKIPPED, StageStatus.FAILED)
        for st in job.stages
    )
    assert job.finished_at is not None


def test_size_limit(session_factory, settings, local_repo):
    small = settings.model_copy(update={"git_max_repo_bytes": 10})
    _, _, job_id = _setup(session_factory, settings, local_repo["path"], "main")
    assert _run(session_factory, small, job_id) == JobStatus.FAILED
    assert "limit" in _load(session_factory, job_id).error_message


def test_cancel_before_start(session_factory, settings, local_repo):
    _, _, job_id = _setup(session_factory, settings, local_repo["path"], "main")
    with session_factory() as s:
        job = job_svc.get_job(s, job_id)
        job_svc.request_cancel(s, job)
        s.commit()
    assert _run(session_factory, settings, job_id) == JobStatus.CANCELLED


def test_cancel_while_running(session_factory, settings, local_repo):
    """A cancel request recorded mid-run stops the job at the next stage boundary."""
    _, _, job_id = _setup(session_factory, settings, local_repo["path"], "main")

    class CancellingGit(GitClient):
        def resolve_ref(self, url, ref):
            with session_factory() as s:
                s.get(AnalysisJob, job_id).cancel_requested = True
                s.commit()
            return super().resolve_ref(url, ref)

    pipe = IngestionPipeline(settings, session_factory, CancellingGit(allow_local=True, timeout=60))
    assert pipe.run(job_id) == JobStatus.CANCELLED
    job = _load(session_factory, job_id)
    statuses = {st.name: st.status for st in job.stages}
    assert statuses["validate_source"] == StageStatus.SUCCEEDED
    assert statuses["fetch"] == StageStatus.CANCELLED
    with session_factory() as s:
        assert s.scalars(select(RepositoryVersion)).all() == []


def test_policy_rechecked_at_run_time(session_factory, settings, local_repo):
    _, _, job_id = _setup(session_factory, settings, local_repo["path"], "main")
    strict = settings.model_copy(update={"git_allow_local_sources": False})
    assert _run(session_factory, strict, job_id) == JobStatus.FAILED
    job = _load(session_factory, job_id)
    assert job_svc.stage_by_name(job, "validate_source").status == StageStatus.FAILED


def test_repository_hooks_are_never_run(tmp_path: Path, local_repo, settings):
    """A hook planted in the *source* repo must not run during fetch/export."""
    marker = tmp_path / "pwned"
    hook = Path(local_repo["path"]) / ".git" / "hooks" / "post-checkout"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
    hook.chmod(0o755)
    git = GitClient(allow_local=True, timeout=60)
    cache = tmp_path / "cache.git"
    git.ensure_cache(cache, "file://" + local_repo["path"])
    git.fetch_commit(cache, local_repo["c2"])
    git.export_tree(cache, local_repo["c2"], tmp_path / "out")
    assert (tmp_path / "out" / "argus-fixture.php").exists()
    assert not marker.exists()
    assert not (cache / "hooks").exists()


def test_file_protocol_refused_without_opt_in(tmp_path: Path, local_repo):
    git = GitClient(allow_local=False, timeout=30)
    from argus.ingestion.errors import GitCommandError

    with pytest.raises(GitCommandError):
        git.resolve_ref("file://" + local_repo["path"], "main")
