"""Milestone 2: PHP source indexing against a fixture corpus (real PHP + nikic/PHP-Parser).

The corpus (tests/fixtures/php_corpus) mixes a WordPress plugin, Laravel routes, a Symfony
controller, a namespaced class hierarchy with a trait, a file with a syntax error, a
vendored library and Composer manifests. Assertions cover positive *and* negative cases:
dynamic calls, ambiguous method names and unknown receivers must NOT be linked.
"""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from argus.indexing.extractor import PhpExtractor
from argus.indexing.pipeline import IndexingPipeline
from argus.models import (
    CallGraphEdge,
    ComposerDependency,
    FrameworkRegistration,
    IndexStatus,
    JobStatus,
    ParseStatus,
    RepositoryVersion,
    SourceClass,
    SourceFile,
    SourceFunction,
    SourceGlobalUse,
    SourceInclude,
    SourceIndex,
)
from argus.services import jobs as job_svc
from tests.conftest import SyncDispatcher, _git

CORPUS = Path(__file__).parent / "fixtures" / "php_corpus"


def _make_repo(tmp_path: Path) -> dict[str, str]:
    repo = tmp_path / "corpus"
    shutil.copytree(CORPUS, repo)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "corpus v1")
    c1 = _git(repo, "rev-parse", "HEAD")
    with (repo / "includes" / "helpers.php").open("a") as fh:
        fh.write("\nfunction acme_added_in_v2() {\n    return acme_format_one(2);\n}\n")
    _git(repo, "commit", "-q", "-am", "corpus v2")
    c2 = _git(repo, "rev-parse", "HEAD")
    return {"path": str(repo), "c1": c1, "c2": c2}


@pytest.fixture
def corpus_repo(tmp_path: Path) -> dict[str, str]:
    return _make_repo(tmp_path)


def _ingest_and_index(client, repo_path: str, ref: str) -> dict:
    p = client.post("/api/v1/projects", json={"name": f"m2-{uuid.uuid4().hex[:6]}"}).json()
    repo = client.post(f"/api/v1/projects/{p['id']}/repositories", json={"url": repo_path}).json()
    job = client.post(f"/api/v1/repositories/{repo['id']}/ingest", json={"ref": ref}).json()
    job = client.get(f"/api/v1/jobs/{job['id']}").json()
    assert job["status"] == "succeeded", job
    vid = job["repository_version_id"]
    r = client.post(f"/api/v1/repository-versions/{vid}/index")
    assert r.status_code == 202, r.text
    ijob = client.get(f"/api/v1/jobs/{r.json()['id']}").json()
    assert ijob["status"] == "succeeded", ijob
    return {"project": p, "repo": repo, "version_id": vid, "index_job": ijob}


@pytest.fixture
def indexed(client, corpus_repo) -> dict:
    return _ingest_and_index(client, corpus_repo["path"], corpus_repo["c1"])


def _fn(s, vid, fqn) -> SourceFunction:
    return s.scalars(
        select(SourceFunction).where(
            SourceFunction.repository_version_id == vid, SourceFunction.fqn == fqn
        )
    ).one()


def _edges_from(s, fn_id, name=None) -> list[CallGraphEdge]:
    q = select(CallGraphEdge).where(CallGraphEdge.caller_function_id == fn_id)
    if name:
        q = q.where(CallGraphEdge.callee_name == name)
    return list(s.scalars(q.order_by(CallGraphEdge.line)))


# ----------------------------------------------------------------------- job


def test_index_job_stages_and_summary(indexed, session_factory):
    job = indexed["index_job"]
    assert job["job_type"] == "index_source" and job["progress"] == 100
    assert [s["name"] for s in job["stages"]] == [n for n, _ in job_svc.INDEX_STAGES]
    assert all(s["status"] == "succeeded" for s in job["stages"]), job["stages"]
    assert job["result"]["files"] == 9  # .php files only; composer.* are not PHP
    with session_factory() as s:
        idx = s.scalars(select(SourceIndex)).one()
        assert idx.status == IndexStatus.READY
        assert idx.parser_version.startswith("v5.")
        assert idx.stats["parse_status"] == {"ok": 8, "partial": 1}
        assert idx.stats["vendor_files"] == 1


def test_files_and_parse_status(indexed, session_factory):
    with session_factory() as s:
        files = {f.path: f for f in s.scalars(select(SourceFile))}
    assert "composer.json" not in files
    broken = files["admin/broken.php"]
    assert broken.parse_status == ParseStatus.PARTIAL
    assert broken.parse_errors and broken.parse_errors[0]["line"] == 7
    assert files["vendor/acme/lib/src/Logger.php"].is_vendor
    assert not files["acme-plugin.php"].is_vendor
    assert len(files["acme-plugin.php"].sha256) == 64
    assert files["includes/class-repo.php"].namespaces == ["Acme\\Db"]


def test_analysed_code_is_never_executed(indexed, settings, session_factory):
    with session_factory() as s:
        v = s.get(RepositoryVersion, uuid.UUID(indexed["version_id"]))
        snap = settings.storage_root / v.storage_path
    assert snap.is_dir()
    assert not (snap / "ARGUS_EXECUTED").exists()
    assert not list(settings.storage_root.rglob("ARGUS_EXECUTED"))


def test_classes_traits_and_hierarchy(indexed, session_factory):
    with session_factory() as s:
        classes = {c.fqn: c for c in s.scalars(select(SourceClass))}
    repo = classes["Acme\\Db\\Repo"]
    assert repo.extends == ["Acme\\Db\\BaseRepo"]
    assert repo.implements == ["JsonSerializable"]
    assert repo.traits == ["Acme\\Db\\LoggerTrait"]
    assert classes["Acme\\Db\\LoggerTrait"].kind.value == "trait"
    assert classes["Acme\\Db\\BaseRepo"].is_abstract
    assert "Acme_Loader" in classes  # global namespace class


def test_functions_methods_closures(indexed, session_factory):
    vid = uuid.UUID(indexed["version_id"])
    with session_factory() as s:
        fns = list(s.scalars(select(SourceFunction)))
        by_fqn = {f.fqn: f for f in fns}
        find = by_fqn["Acme\\Db\\Repo::find"]
        assert find.is_static and find.visibility == "public"
        assert find.params == [
            {
                "name": "id",
                "type": "int",
                "default": None,
                "byref": False,
                "variadic": False,
                "promoted": False,
            }
        ]
        assert find.class_id is not None
        assert by_fqn["Acme\\Db\\LoggerTrait::log"].visibility == "protected"
        closures = [f for f in fns if f.kind.value == "closure"]
        # shortcode closure, rest_api_init closure, Laravel route closure
        assert len(closures) == 3
        assert any(c.fqn == "{closure}@acme-plugin.php:17" for c in closures)
        # partial parse still yields the valid function before the error
        assert "acme_broken_ok" in by_fqn
        lookup = _fn(s, vid, "acme_ajax_lookup")
        assert lookup.superglobal_reads == 1
        assert lookup.metrics["returns"] == 1


# ---------------------------------------------------------------- call graph


def test_call_resolution_positive_cases(indexed, session_factory):
    vid = uuid.UUID(indexed["version_id"])
    with session_factory() as s:
        fid = lambda fqn: _fn(s, vid, fqn).id  # noqa: E731
        save = _fn(s, vid, "acme_ajax_save")
        e_new = _edges_from(s, save.id, "__construct")[0]
        # Repo has no own constructor: found on the parent class
        assert e_new.callee_function_id == fid("Acme\\Db\\BaseRepo::__construct")
        assert e_new.resolution == "class_hierarchy" and e_new.confidence == 0.9
        e_save = _edges_from(s, save.id, "save")[0]
        assert e_save.callee_function_id == fid("Acme\\Db\\Repo::save")
        assert e_save.resolution == "local_type" and e_save.confidence == 0.8
        e_ext = _edges_from(s, save.id, "check_ajax_referer")[0]
        assert e_ext.target.value == "external" and e_ext.callee_function_id is None

        load = _fn(s, vid, "Acme\\Db\\Repo::load")
        e_log = _edges_from(s, load.id, "log")[0]
        assert e_log.callee_function_id == fid("Acme\\Db\\LoggerTrait::log")
        assert e_log.resolution == "trait"
        e_self = _edges_from(s, load.id, "table")[0]
        assert e_self.callee_function_id == fid("Acme\\Db\\Repo::table")
        assert e_self.confidence == 1.0
        # namespaced code calling a global function: PHP's namespace fallback
        e_fb = _edges_from(s, load.id, "acme_format")[0]
        assert e_fb.callee_function_id == fid("acme_format")
        assert e_fb.resolution == "namespace_fallback"

        rsave = _fn(s, vid, "Acme\\Db\\Repo::save")
        e_parent = _edges_from(s, rsave.id, "connect")[0]
        assert e_parent.callee_function_id == fid("Acme\\Db\\BaseRepo::connect")
        e_unser = _edges_from(s, rsave.id, "unserialize")[0]
        assert e_unser.target.value == "internal" and e_unser.callee_fqn == "unserialize"
        # imported alias resolved through `use ... as Log`, into vendored code
        e_info = _edges_from(s, rsave.id, "info")[0]
        assert e_info.callee_function_id == fid("Acme\\Lib\\Logger::info")

        e_static = _edges_from(s, _fn(s, vid, "acme_rest_get_item").id, "find")[0]
        assert e_static.callee_function_id == fid("Acme\\Db\\Repo::find")

        lookup = _fn(s, vid, "acme_ajax_lookup")
        cb = [e for e in _edges_from(s, lookup.id) if e.call_kind.value == "callback"]
        assert len(cb) == 1 and cb[0].callee_function_id == fid("acme_format_one")


def test_call_resolution_negative_cases(indexed, session_factory):
    vid = uuid.UUID(indexed["version_id"])
    with session_factory() as s:
        lookup = _fn(s, vid, "acme_ajax_lookup")
        edges = _edges_from(s, lookup.id)
        dyn = [e for e in edges if e.resolution == "dynamic"]
        assert len(dyn) == 1 and dyn[0].callee_function_id is None  # $fn($rows)
        wpdb = next(e for e in edges if e.callee_name == "get_results")
        assert wpdb.receiver == "$wpdb" and wpdb.callee_function_id is None
        assert wpdb.resolution == "unknown_receiver" and wpdb.confidence == 0.0

        delete = _fn(s, vid, "acme_rest_delete")
        edges = {e.callee_name: e for e in _edges_from(s, delete.id)}
        # remove() exists on exactly one class -> weak link, clearly marked
        assert edges["remove"].resolution == "unique_method_name"
        assert edges["remove"].confidence == 0.4
        # render() exists on two classes -> never guessed
        assert edges["render"].callee_function_id is None
        assert edges["render"].resolution == "ambiguous"
        assert edges["render"].candidate_count == 2


def test_includes(indexed, session_factory):
    with session_factory() as s:
        rows = s.execute(
            select(SourceInclude, SourceFile.path)
            .outerjoin(SourceFile, SourceFile.id == SourceInclude.resolved_file_id)
            .order_by(SourceInclude.line)
        ).all()
    got = [(i.template, i.resolution, p) for i, p in rows]
    assert got == [
        ("{DIR}/includes/helpers.php", "dir_relative", "includes/helpers.php"),
        ("{DIR}/includes/class-repo.php", "dir_relative", "includes/class-repo.php"),
        ("{DIR}/includes/class-loader.php", "dir_relative", "includes/class-loader.php"),
        ("{CONST:ABSPATH}wp-admin/includes/file.php", "file_not_found", None),
        ("{VAR}", "dynamic", None),
    ]


def test_superglobals_and_globals(indexed, session_factory):
    with session_factory() as s:
        uses = {(g.name, g.key, g.kind) for g in s.scalars(select(SourceGlobalUse))}
    assert ("$_POST", "item", "superglobal") in uses
    assert ("$_GET", "id", "superglobal") in uses
    assert ("$_REQUEST", "x", "superglobal") in uses  # inside the partially parsed file
    assert ("$wpdb", None, "global") in uses


# --------------------------------------------------------------- frameworks


def test_wordpress_entry_points(indexed, session_factory):
    vid = uuid.UUID(indexed["version_id"])
    with session_factory() as s:
        regs = list(
            s.scalars(
                select(FrameworkRegistration).where(FrameworkRegistration.framework == "wordpress")
            )
        )
        by = {(r.kind, r.name): r for r in regs}
        ajax = by[("ajax", "acme_save")]
        assert ajax.callback_function_id == _fn(s, vid, "acme_ajax_save").id
        nopriv = by[("ajax_nopriv", "acme_lookup")]
        assert nopriv.details["priority"] == 20
        assert nopriv.callback_function_id == _fn(s, vid, "acme_ajax_lookup").id
        flt = by[("filter", "the_content")]
        assert flt.callback_function_id == _fn(s, vid, "Acme\\Db\\Repo::filter_content").id
        sc = by[("shortcode", "acme_box")]
        assert sc.callback_resolution == "closure" and sc.callback_function_id is not None

        rest_get = by[("rest_route", "/acme/v1/items/(?P<id>\\d+)")]
        assert rest_get.http_methods == ["GET"]
        assert rest_get.details["permission_callback"] == "__return_true"
        assert rest_get.details["permission_callback_public"] is True
        assert rest_get.callback_function_id == _fn(s, vid, "acme_rest_get_item").id
        # rest_api_init closure is the registering scope
        assert rest_get.function_id is not None

        items = [r for r in regs if r.kind == "rest_route" and r.name == "/acme/v1/items"]
        assert len(items) == 2
        create = next(r for r in items if r.http_methods != ["DELETE"])
        assert create.http_methods == ["WP_REST_Server::CREATABLE"]
        assert create.callback_function_id == _fn(s, vid, "Acme\\Db\\Repo::rest_create").id
        assert create.details["permission_callback_function_id"] == str(
            _fn(s, vid, "acme_can_edit").id
        )
        delete = next(r for r in items if r.http_methods == ["DELETE"])
        assert delete.details["permission_callback_present"] is False

        page = by[("admin_page", "acme")]
        assert page.details["capability"] == "manage_options"
        assert page.callback_function_id == _fn(s, vid, "acme_render_admin").id
        assert (
            by[("activation_hook", "{FILE}")].callback_function_id
            == _fn(s, vid, "acme_activate").id
        )
        loader = [r for r in regs if r.details and r.details.get("via") == "loader_method"]
        # the call inside Acme_Loader::add_action is a real add_action with variables, and
        # `$loader->add_action('init', $loader, 'boot')` is the boilerplate-loader pattern
        assert len(loader) == 1 and loader[0].name == "init" and loader[0].confidence == 0.6
        assert loader[0].callback_function_id == _fn(s, vid, "Acme_Loader::boot").id


def test_laravel_symfony_drupal_entry_points(indexed, session_factory):
    vid = uuid.UUID(indexed["version_id"])
    with session_factory() as s:
        regs = list(s.scalars(select(FrameworkRegistration)))
        lara = {r.name: r for r in regs if r.framework == "laravel"}
        show = lara["/users/{id}"]
        assert show.http_methods == ["GET"]
        assert (
            show.callback_function_id
            == _fn(s, vid, "App\\Http\\Controllers\\UserController::show").id
        )
        store = lara["/users"]
        assert (
            store.callback_function_id
            == _fn(s, vid, "App\\Http\\Controllers\\UserController::store").id
        )
        assert lara["/hook"].http_methods == ["GET", "POST"]
        assert lara["/hook"].callback_resolution == "closure"
        assert lara["photos"].kind == "resource_route"

        sym = {r.name: r for r in regs if r.framework == "symfony"}
        dash = sym["/admin/dashboard"]
        assert dash.http_methods == ["GET"] and dash.confidence == 1.0
        assert dash.details["is_granted"] == [
            "Symfony\\Component\\Security\\Http\\Attribute\\IsGranted"
        ]
        assert (
            dash.callback_function_id
            == _fn(s, vid, "App\\Controller\\AdminController::dashboard").id
        )
        assert sym["/admin/legacy"].details["declared_by"] == "annotation"


def test_framework_detection(indexed, session_factory):
    with session_factory() as s:
        idx = s.scalars(select(SourceIndex)).one()
    names = [d["framework"] for d in idx.frameworks]
    assert idx.primary_framework == "wordpress"
    assert {"wordpress", "laravel", "symfony"} <= set(names)
    wp = idx.frameworks[0]
    assert wp["confidence"] == "high"
    assert any(e["kind"].startswith("manifest:") for e in wp["evidence"])


def test_composer_dependencies(indexed, session_factory):
    with session_factory() as s:
        deps = {d.name: d for d in s.scalars(select(ComposerDependency))}
    assert set(deps) == {"php", "ext-json", "acme/lib", "phpunit/phpunit", "psr/log"}
    lib = deps["acme/lib"]
    assert lib.constraint == "^1.2" and lib.locked_version == "1.2.3" and lib.is_direct
    assert lib.locked_reference == "abc123" and lib.license == ["MIT"]
    assert deps["psr/log"].is_direct is False and deps["psr/log"].required_by == ["acme/lib"]
    assert deps["phpunit/phpunit"].is_dev
    assert deps["php"].is_platform and deps["php"].constraint == ">=7.4"


# -------------------------------------------------------------- incremental


def test_reindexing_new_commit_reuses_unchanged_files(client, corpus_repo, session_factory):
    first = _ingest_and_index(client, corpus_repo["path"], corpus_repo["c1"])
    parse = next(s for s in first["index_job"]["stages"] if s["name"] == "parse")
    repo_id = first["repo"]["id"]
    job = client.post(
        f"/api/v1/repositories/{repo_id}/ingest", json={"ref": corpus_repo["c2"]}
    ).json()
    v2 = client.get(f"/api/v1/jobs/{job['id']}").json()["repository_version_id"]
    ijob = client.post(f"/api/v1/repository-versions/{v2}/index").json()
    ijob = client.get(f"/api/v1/jobs/{ijob['id']}").json()
    assert ijob["status"] == "succeeded"
    parse2 = next(s for s in ijob["stages"] if s["name"] == "parse")
    # Only helpers.php changed between the commits; every other file comes from the cache.
    assert parse2["details"]["parsed"] == 1
    assert parse2["details"]["reused_from_cache"] == 8
    assert parse["details"]["parsed"] + parse["details"]["reused_from_cache"] == 9
    with session_factory() as s:
        added = s.scalars(
            select(SourceFunction).where(SourceFunction.fqn == "acme_added_in_v2")
        ).all()
        assert [str(f.repository_version_id) for f in added] == [v2]
        # both versions keep their own complete index
        assert len(s.scalars(select(SourceIndex)).all()) == 2


def test_rebuild_replaces_rows(client, indexed, session_factory):
    vid = indexed["version_id"]
    with session_factory() as s:
        before = len(s.scalars(select(SourceFunction)).all())
    r = client.post(f"/api/v1/repository-versions/{vid}/index")
    assert client.get(f"/api/v1/jobs/{r.json()['id']}").json()["status"] == "succeeded"
    with session_factory() as s:
        assert len(s.scalars(select(SourceFunction)).all()) == before


def test_auto_index_after_ingest(client, corpus_repo, dispatcher: SyncDispatcher):
    dispatcher.chain_index = True
    p = client.post("/api/v1/projects", json={"name": "auto"}).json()
    repo = client.post(
        f"/api/v1/projects/{p['id']}/repositories", json={"url": corpus_repo["path"]}
    ).json()
    client.post(f"/api/v1/repositories/{repo['id']}/ingest", json={"ref": corpus_repo["c1"]})
    assert len(dispatcher.indexed) == 1
    # Re-ingesting the same commit reuses the snapshot and does not re-index.
    client.post(f"/api/v1/repositories/{repo['id']}/ingest", json={"ref": corpus_repo["c1"]})
    assert len(dispatcher.indexed) == 1
    # Opt-out per request.
    client.post(
        f"/api/v1/repositories/{repo['id']}/ingest",
        json={"ref": corpus_repo["c2"], "index": False},
    )
    assert len(dispatcher.indexed) == 1
    versions = client.get(f"/api/v1/repositories/{repo['id']}/versions").json()
    states = {v["commit_sha"]: (v["source_index"] or {}).get("status") for v in versions}
    assert states == {corpus_repo["c1"]: "ready", corpus_repo["c2"]: None}


# ------------------------------------------------------------------ failures


def test_missing_extractor_fails_cleanly(client, corpus_repo, settings, session_factory):
    ctx = _ingest_and_index(client, corpus_repo["path"], corpus_repo["c1"])
    vid = uuid.UUID(ctx["version_id"])
    with session_factory() as s:
        v = s.get(RepositoryVersion, vid)
        repo = v.repository
        job = job_svc.create_index_job(s, repo.project_id, repo.id, vid)
        s.commit()
        job_id = job.id
    bad = PhpExtractor("php", Path("/nonexistent/argus-extract.php"))
    status = IndexingPipeline(settings, session_factory, extractor=bad).run(job_id)
    assert status == JobStatus.FAILED
    with session_factory() as s:
        job = job_svc.get_job(s, job_id)
        assert "extractor script not found" in job.error_message
        assert [st.status.value for st in job.stages][:2] == ["failed", "skipped"]
        idx = s.scalars(select(SourceIndex).where(SourceIndex.repository_version_id == vid)).one()
        # prepare failed before touching the index: the previous good index is untouched
        assert idx.status == IndexStatus.READY
        assert s.scalars(select(SourceFunction)).first() is not None


def test_cancel_mid_index_clears_partial_rows(client, corpus_repo, settings, session_factory):
    ctx = _ingest_and_index(client, corpus_repo["path"], corpus_repo["c1"])
    vid = uuid.UUID(ctx["version_id"])
    with session_factory() as s:
        v = s.get(RepositoryVersion, vid)
        job = job_svc.create_index_job(s, v.repository.project_id, v.repository_id, vid)
        s.commit()
        job_id = job.id

    class CancellingPipeline(IndexingPipeline):
        def _begin(self, session, job, stage):  # type: ignore[no-untyped-def]
            if stage == "resolve_relationships":
                with session_factory() as other:
                    j = job_svc.get_job(other, job.id)
                    job_svc.request_cancel(other, j)
                    other.commit()
            super()._begin(session, job, stage)

    assert CancellingPipeline(settings, session_factory).run(job_id) == JobStatus.CANCELLED
    with session_factory() as s:
        idx = s.scalars(select(SourceIndex).where(SourceIndex.repository_version_id == vid)).one()
        assert idx.status == IndexStatus.FAILED and "cancelled" in idx.error_message
        assert s.scalars(select(SourceFile)).first() is None
        assert s.scalars(select(SourceFunction)).first() is None


def test_index_requires_ready_version(client):
    p = client.post("/api/v1/projects", json={"name": "x"}).json()
    assert client.post(f"/api/v1/repository-versions/{uuid.uuid4()}/index").status_code == 404
    assert client.get(f"/api/v1/repository-versions/{uuid.uuid4()}/index").status_code == 404
    assert p["id"]
