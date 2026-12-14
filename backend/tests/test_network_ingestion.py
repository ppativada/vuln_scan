"""End-to-end ingestion of a real public PHP repository at a pinned commit.

Needs outbound HTTPS to github.com. Deselect with ``-m "not network"``.
"""

from __future__ import annotations

import pytest

from argus.api.deps import get_dispatcher
from argus.api.main import create_app
from tests.conftest import SyncDispatcher

# WordPress "Hello Dolly" plugin (GPL-2.0+), pinned to an exact commit.
REPO_URL = "https://github.com/WordPress/hello-dolly"
PINNED_COMMIT = "5a6f8b3c1541c6328fa8424da571a6d44a80cdb6"

pytestmark = pytest.mark.network


def test_ingest_public_wordpress_plugin_at_commit(monkeypatch):
    from fastapi.testclient import TestClient

    from argus.core.config import get_settings

    # Exercise the production source policy (no local sources).
    monkeypatch.setattr(get_settings(), "git_allow_local_sources", False)
    app = create_app()
    app.dependency_overrides[get_dispatcher] = lambda: SyncDispatcher()
    with TestClient(app) as client:
        p = client.post("/api/v1/projects", json={"name": "network-e2e"}).json()
        repo = client.post(
            f"/api/v1/projects/{p['id']}/repositories", json={"url": REPO_URL}
        ).json()
        job = client.post(
            f"/api/v1/repositories/{repo['id']}/ingest", json={"ref": PINNED_COMMIT}
        ).json()
        job = client.get(f"/api/v1/jobs/{job['id']}").json()
        assert job["status"] == "succeeded", job
        v = client.get(f"/api/v1/repositories/{repo['id']}/versions").json()[0]
        assert v["commit_sha"] == PINNED_COMMIT
        assert v["framework"] == "wordpress-plugin"
        assert v["php_file_count"] >= 1
        assert v["primary_language"] == "PHP"
