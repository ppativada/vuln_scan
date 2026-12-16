"""Source index HTTP API: the 'searchable structured representation' acceptance checks.

The spec's questions, answered through the API:
  where is this function defined? -> /search, /functions
  which functions call it?        -> /source-functions/{id} callers, /reachability callers
  which routes invoke it?         -> /reachability?direction=callers entry_points
  where does its data originate?  -> /inputs, function globals
  does it reach a sensitive op?   -> /reachability?direction=callees (internal leaves)
"""

from __future__ import annotations

import uuid

import pytest

from tests.test_indexing import _ingest_and_index, _make_repo


@pytest.fixture
def ctx(client, tmp_path):
    repo = _make_repo(tmp_path)
    return _ingest_and_index(client, repo["path"], repo["c1"])


def _get(client, url, **params):
    r = client.get(url, params=params)
    assert r.status_code == 200, (url, r.text)
    return r.json()


def _function(client, vid, fqn):
    items = _get(client, f"/api/v1/repository-versions/{vid}/functions", q=fqn)["items"]
    return next(f for f in items if f["fqn"] == fqn)


def test_index_summary_and_version_brief(client, ctx):
    vid = ctx["version_id"]
    idx = _get(client, f"/api/v1/repository-versions/{vid}/index")
    assert idx["status"] == "ready" and idx["primary_framework"] == "wordpress"
    assert idx["stats"]["files"] == 9
    v = _get(client, f"/api/v1/repository-versions/{vid}")
    assert v["source_index"]["status"] == "ready"
    assert _get(client, "/api/v1/stats")["indexed_versions"] == 1
    lst = _get(client, "/api/v1/source-indexes")
    assert lst["total"] == 1 and lst["items"][0]["repository_version_id"] == vid
    assert lst["items"][0]["repository_name"] == "corpus"
    other = _get(client, "/api/v1/source-indexes", project_id=str(uuid.uuid4()))
    assert other["total"] == 0


def test_files_listing_detail_and_content(client, ctx):
    vid = ctx["version_id"]
    files = _get(client, f"/api/v1/repository-versions/{vid}/files")
    assert files["total"] == 9
    no_vendor = _get(client, f"/api/v1/repository-versions/{vid}/files", include_vendor=False)
    assert no_vendor["total"] == 8
    partial = _get(client, f"/api/v1/repository-versions/{vid}/files", parse_status="partial")
    assert [f["path"] for f in partial["items"]] == ["admin/broken.php"]
    # LIKE wildcards in the query are literal
    assert _get(client, f"/api/v1/repository-versions/{vid}/files", q="%")["total"] == 0

    plugin = _get(client, f"/api/v1/repository-versions/{vid}/files", q="acme-plugin")["items"][0]
    detail = _get(client, f"/api/v1/source-files/{plugin['id']}")
    assert {f["fqn"] for f in detail["functions"]} >= {"acme_ajax_save", "acme_ajax_lookup"}
    assert [i["resolved_path"] for i in detail["includes"]][:3] == [
        "includes/helpers.php",
        "includes/class-repo.php",
        "includes/class-loader.php",
    ]
    kinds = {r["kind"] for r in detail["registrations"]}
    assert {"ajax", "ajax_nopriv", "rest_route", "shortcode", "admin_page"} <= kinds

    helpers = _get(client, f"/api/v1/repository-versions/{vid}/files", q="helpers")["items"][0]
    hd = _get(client, f"/api/v1/source-files/{helpers['id']}")
    assert [i["file_path"] for i in hd["included_by"]] == ["acme-plugin.php"]

    r = client.get(f"/api/v1/source-files/{plugin['id']}/content")
    assert r.status_code == 200 and "Plugin Name: Acme Corpus Plugin" in r.text
    assert r.headers["x-argus-truncated"] == "false"
    assert r.headers["content-type"].startswith("text/plain")
    assert client.get(f"/api/v1/source-files/{uuid.uuid4()}/content").status_code == 404


def test_where_is_it_defined_and_who_calls_it(client, ctx):
    vid = ctx["version_id"]
    found = _get(client, f"/api/v1/repository-versions/{vid}/search", q="acme_format")
    assert {f["fqn"] for f in found["functions"]} == {"acme_format", "acme_format_one"}
    assert found["call_sites"] >= 4
    fmt = _function(client, vid, "acme_format_one")
    assert fmt["file_path"] == "includes/helpers.php" and fmt["start_line"] == 8

    detail = _get(client, f"/api/v1/source-functions/{fmt['id']}")
    callers = {(c["caller_fqn"], c["call_kind"]) for c in detail["callers"]}
    assert ("acme_format", "function") in callers
    assert ("acme_ajax_lookup", "callback") in callers  # via array_map('acme_format_one')


def test_which_entry_points_reach_it(client, ctx):
    vid = ctx["version_id"]
    fmt = _function(client, vid, "acme_format")
    g = _get(
        client,
        f"/api/v1/source-functions/{fmt['id']}/reachability",
        direction="callers",
        depth=4,
    )
    labels = {n["label"] for n in g["nodes"]}
    assert {"acme_ajax_lookup", "Acme\\Db\\Repo::load", "Acme\\Db\\Repo::find"} <= labels
    eps = {(e["kind"], e["name"]) for e in g["entry_points"]}
    # unauthenticated AJAX -> acme_ajax_lookup -> acme_format
    assert ("ajax_nopriv", "acme_lookup") in eps
    # public REST route -> acme_rest_get_item -> Repo::find -> Repo::load -> acme_format
    assert ("rest_route", "/acme/v1/items/(?P<id>\\d+)") in eps


def test_what_it_reaches(client, ctx):
    vid = ctx["version_id"]
    save = _function(client, vid, "acme_ajax_save")
    g = _get(client, f"/api/v1/source-functions/{save['id']}/reachability", depth=3)
    internal = {n["label"] for n in g["nodes"] if n["kind"] == "internal"}
    # acme_ajax_save -> Repo::save -> unserialize (a PHP built-in sink, reached via $_POST)
    assert "unserialize" in internal
    detail = _get(client, f"/api/v1/source-functions/{save['id']}")
    assert [(gl["name"], gl["key"]) for gl in detail["globals"]] == [("$_POST", "item")]
    assert detail["entry_points"][0]["kind"] == "ajax"
    # weak edges are excluded when the caller asks for higher confidence
    strict = _get(
        client,
        f"/api/v1/source-functions/{save['id']}/reachability",
        depth=3,
        min_confidence=0.95,
    )
    assert not any(n["label"] == "Acme\\Db\\Repo::save" for n in strict["nodes"])


def test_calls_entry_points_inputs_dependencies(client, ctx):
    vid = ctx["version_id"]
    calls = _get(client, f"/api/v1/repository-versions/{vid}/calls", callee="unserialize")
    assert calls["total"] == 1
    assert calls["items"][0]["caller_fqn"] == "Acme\\Db\\Repo::save"
    assert calls["items"][0]["target"] == "internal"
    ambiguous = _get(client, f"/api/v1/repository-versions/{vid}/calls", callee="render")
    assert any(c["resolution"] == "ambiguous" for c in ambiguous["items"])

    eps = _get(client, f"/api/v1/repository-versions/{vid}/entry-points", framework="wordpress")
    assert eps["total"] >= 9
    rest = _get(client, f"/api/v1/repository-versions/{vid}/entry-points", kind="rest_route")
    assert rest["total"] == 3

    inputs = _get(client, f"/api/v1/repository-versions/{vid}/inputs", name="$_GET")
    assert [(i["key"], i["function_fqn"]) for i in inputs["items"]] == [("id", "acme_ajax_lookup")]

    deps = _get(client, f"/api/v1/repository-versions/{vid}/dependencies")
    assert {d["name"] for d in deps} >= {"acme/lib", "psr/log"}


def test_classes_endpoint_and_detail(client, ctx):
    vid = ctx["version_id"]
    traits = _get(client, f"/api/v1/repository-versions/{vid}/classes", kind="trait")
    assert [c["fqn"] for c in traits["items"]] == ["Acme\\Db\\LoggerTrait"]
    repo = _get(client, f"/api/v1/repository-versions/{vid}/classes", q="Repo")["items"]
    repo_cls = next(c for c in repo if c["fqn"] == "Acme\\Db\\Repo")
    d = _get(client, f"/api/v1/source-classes/{repo_cls['id']}")
    assert {p["fqn"] for p in d["parents"]} == {"Acme\\Db\\BaseRepo", "Acme\\Db\\LoggerTrait"}
    assert "save" in {m["name"] for m in d["methods"]}
    base = next(c for c in repo if c["fqn"] == "Acme\\Db\\BaseRepo")
    bd = _get(client, f"/api/v1/source-classes/{base['id']}")
    assert [c["fqn"] for c in bd["children"]] == ["Acme\\Db\\Repo"]


def test_not_found_and_validation(client, ctx):
    vid = ctx["version_id"]
    assert client.get(f"/api/v1/source-functions/{uuid.uuid4()}").status_code == 404
    assert client.get(f"/api/v1/source-classes/{uuid.uuid4()}").status_code == 404
    assert (
        client.get(f"/api/v1/repository-versions/{vid}/search", params={"q": "a"}).status_code
        == 422
    )
    fn = _function(client, vid, "acme_format")
    r = client.get(f"/api/v1/source-functions/{fn['id']}/reachability", params={"depth": 50})
    assert r.status_code == 422
