"""HTTP API behaviour (FastAPI TestClient; ingestion runs inline via SyncDispatcher)."""

from __future__ import annotations

import uuid

from tests.conftest import SyncDispatcher


def _project(client, name="WordPress plugins") -> dict:
    r = client.post("/api/v1/projects", json={"name": name, "description": "d"})
    assert r.status_code == 201, r.text
    return r.json()


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    names = {c["name"]: c["ok"] for c in body["components"]}
    assert names["postgres"] is True and names["storage"] is True
    assert "x-request-id" in r.headers


def test_project_crud_and_conflict(client):
    p = _project(client)
    assert p["slug"] == "wordpress-plugins" and p["repository_count"] == 0
    assert client.post("/api/v1/projects", json={"name": "WordPress plugins"}).status_code == 409
    assert client.post("/api/v1/projects", json={"name": ""}).status_code == 422
    lst = client.get("/api/v1/projects").json()
    assert lst["total"] == 1 and lst["items"][0]["id"] == p["id"]
    assert client.get(f"/api/v1/projects/{p['id']}").json()["name"] == "WordPress plugins"
    assert client.get(f"/api/v1/projects/{uuid.uuid4()}").status_code == 404
    assert client.get("/api/v1/projects/not-a-uuid").status_code == 422


def test_register_repository_validation_and_duplicates(client):
    p = _project(client)
    url = f"/api/v1/projects/{p['id']}/repositories"
    r = client.post(url, json={"url": "https://github.com/WordPress/hello-dolly"})
    assert r.status_code == 201, r.text
    repo = r.json()
    assert repo["canonical_url"] == "https://github.com/wordpress/hello-dolly"
    assert repo["host"] == "github.com" and repo["name"] == "hello-dolly"
    dup = client.post(url, json={"url": "https://github.com/wordpress/HELLO-DOLLY.git"})
    assert dup.status_code == 409
    for bad in [
        "http://github.com/a/b",
        "https://10.0.0.1/a/b",
        "ext::sh -c id",
        "https://evil.example/a/b",
    ]:
        assert client.post(url, json={"url": bad}).status_code == 422, bad
    assert client.get(url).json()["total"] == 1
    assert client.get(f"/api/v1/projects/{p['id']}").json()["repository_count"] == 1


def test_ingest_specific_commit_and_monitor(client, local_repo, dispatcher: SyncDispatcher):
    """Milestone 1 acceptance flow: register -> ingest a specific commit -> monitor job."""
    p = _project(client)
    repo = client.post(
        f"/api/v1/projects/{p['id']}/repositories", json={"url": local_repo["path"]}
    ).json()
    r = client.post(f"/api/v1/repositories/{repo['id']}/ingest", json={"ref": local_repo["c1"]})
    assert r.status_code == 202, r.text
    job_id = r.json()["id"]
    assert dispatcher.dispatched == [uuid.UUID(job_id)]

    job = client.get(f"/api/v1/jobs/{job_id}").json()
    assert job["status"] == "succeeded", job
    assert job["progress"] == 100
    assert [s["name"] for s in job["stages"]] == [
        "validate_source",
        "resolve_ref",
        "fetch",
        "export_snapshot",
        "collect_metadata",
        "finalize",
    ]
    assert job["result"]["commit_sha"] == local_repo["c1"]

    versions = client.get(f"/api/v1/repositories/{repo['id']}/versions").json()
    assert len(versions) == 1
    v = versions[0]
    assert v["commit_sha"] == local_repo["c1"] and v["ref_type"] == "commit"
    assert v["framework"] == "wordpress-plugin"
    assert v["php_file_count"] == 2
    assert client.get(f"/api/v1/repository-versions/{v['id']}").json()["id"] == v["id"]
    repo_after = client.get(f"/api/v1/repositories/{repo['id']}").json()
    assert repo_after["primary_language"] == "PHP"

    jobs = client.get("/api/v1/jobs", params={"repository_id": repo["id"]}).json()
    assert jobs["total"] == 1
    assert client.get("/api/v1/jobs", params={"status": "failed"}).json()["total"] == 0
    stats = client.get("/api/v1/stats").json()
    assert stats == {
        "projects": 1,
        "repositories": 1,
        "repository_versions": 1,
        "indexed_versions": 0,
        "jobs_by_status": {"succeeded": 1},
    }


def test_ingest_rejects_bad_ref(client, local_repo):
    p = _project(client)
    repo = client.post(
        f"/api/v1/projects/{p['id']}/repositories", json={"url": local_repo["path"]}
    ).json()
    r = client.post(f"/api/v1/repositories/{repo['id']}/ingest", json={"ref": "--upload-pack=x"})
    assert r.status_code == 422
    assert client.get("/api/v1/jobs").json()["total"] == 0


def test_failed_job_is_reported(client, local_repo):
    p = _project(client)
    repo = client.post(
        f"/api/v1/projects/{p['id']}/repositories", json={"url": local_repo["path"]}
    ).json()
    job = client.post(
        f"/api/v1/repositories/{repo['id']}/ingest", json={"ref": "no-such-tag"}
    ).json()
    job = client.get(f"/api/v1/jobs/{job['id']}").json()
    assert job["status"] == "failed"
    assert "was not found" in job["error_message"]


def test_cancel_queued_job(local_repo):
    from fastapi.testclient import TestClient

    from argus.api.deps import get_dispatcher
    from argus.api.main import create_app

    d = SyncDispatcher(run=False)
    app = create_app()
    app.dependency_overrides[get_dispatcher] = lambda: d
    with TestClient(app) as client:
        p = _project(client)
        repo = client.post(
            f"/api/v1/projects/{p['id']}/repositories", json={"url": local_repo["path"]}
        ).json()
        job = client.post(f"/api/v1/repositories/{repo['id']}/ingest", json={}).json()
        assert job["status"] == "queued"
        r = client.post(f"/api/v1/jobs/{job['id']}/cancel")
        assert r.status_code == 200
        assert r.json()["status"] == "cancelled"
        assert all(s["status"] == "cancelled" for s in r.json()["stages"])
        assert d.revoked == [f"sync-{job['id']}"]
        assert client.post(f"/api/v1/jobs/{job['id']}/cancel").status_code == 409


def test_dispatch_failure_marks_job_failed(local_repo):
    from fastapi.testclient import TestClient

    from argus.api.deps import get_dispatcher
    from argus.api.main import create_app

    class Broken:
        def dispatch_ingest(self, job_id):
            raise ConnectionError("redis down")

        def revoke(self, task_id):
            pass

    app = create_app()
    app.dependency_overrides[get_dispatcher] = lambda: Broken()
    with TestClient(app) as client:
        p = _project(client)
        repo = client.post(
            f"/api/v1/projects/{p['id']}/repositories", json={"url": local_repo["path"]}
        ).json()
        r = client.post(f"/api/v1/repositories/{repo['id']}/ingest", json={})
        assert r.status_code == 503
        jobs = client.get("/api/v1/jobs").json()
        assert jobs["items"][0]["status"] == "failed"
        assert "Could not queue" in jobs["items"][0]["error_message"]


def test_openapi_documents_endpoints(client):
    paths = client.get("/openapi.json").json()["paths"]
    for p in [
        "/api/v1/projects",
        "/api/v1/repositories/{repository_id}/ingest",
        "/api/v1/jobs/{job_id}",
        "/api/v1/jobs/{job_id}/cancel",
    ]:
        assert p in paths
