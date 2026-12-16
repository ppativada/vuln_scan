"""Extractor client, cache and file discovery units (no database needed)."""

from __future__ import annotations

import gzip
import os
from pathlib import Path

from argus.core.config import get_settings
from argus.indexing.cache import ExtractionCache
from argus.indexing.extractor import FileRequest, PhpExtractor
from argus.indexing.files import discover


def _extractor(**kw) -> PhpExtractor:
    s = get_settings()
    return PhpExtractor(s.php_binary, s.php_extractor_path, **kw)


def test_info_reports_parser_and_internal_functions():
    info = _extractor().info()
    assert info.parser_version.startswith("v5.")
    assert "unserialize" in info.internal_functions and "add_action" not in info.internal_functions
    assert info.fingerprint.startswith("x1-p")


def test_one_bad_file_does_not_sink_the_batch(tmp_path: Path):
    good = tmp_path / "good.php"
    good.write_text("<?php function ok() {}\n")
    unreadable = tmp_path / "missing.php"  # never created
    docs = list(
        _extractor().extract(
            [FileRequest(good, "good.php"), FileRequest(unreadable, "missing.php")], 10
        )
    )
    assert [d["status"] for d in docs] == ["ok", "error"]
    assert docs[0]["functions"][0]["fqn"] == "ok"


def test_batch_timeout_falls_back_to_per_file(tmp_path: Path):
    f = tmp_path / "a.php"
    f.write_text("<?php echo 1;\n")
    ex = _extractor(batch_timeout=0)  # every run times out
    docs = list(ex.extract([FileRequest(f, "a.php")], 5))
    assert docs[0]["status"] == "error" and docs[0]["transient"] is True
    assert "timed out" in docs[0]["errors"][0]["message"]


def test_cache_roundtrip_and_corruption(tmp_path: Path):
    c = ExtractionCache(tmp_path, "fp")
    sha = "ab" * 32
    assert c.get(sha) is None and not c.has(sha)
    c.put(sha, {"status": "ok"})
    assert c.has(sha) and c.get(sha) == {"status": "ok"}
    path = tmp_path / "fp" / "ab" / f"{sha}.json.gz"
    path.write_bytes(b"not gzip")
    assert c.get(sha) is None and not path.exists()
    assert (c.hits, c.misses) == (1, 2)
    with gzip.open(path, "wt") as fh:
        fh.write('{"status": "partial"}')
    assert c.get(sha) == {"status": "partial"}


def test_discover_flags_and_skips(tmp_path: Path):
    (tmp_path / "vendor" / "x").mkdir(parents=True)
    (tmp_path / "vendor" / "x" / "a.php").write_text("<?php")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "FooTest.php").write_text("<?php")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "n.php").write_text("<?php")
    (tmp_path / "view.blade.php").write_text("@if(1)")
    (tmp_path / "big.php").write_text("<?php " + "x" * 100)
    (tmp_path / "mod.module").write_text("<?php")
    os.symlink("/etc/passwd", tmp_path / "link.php")
    files = {f.rel_path: f for f in discover(tmp_path, max_file_bytes=50)}
    assert set(files) == {"vendor/x/a.php", "tests/FooTest.php", "big.php", "mod.module"}
    assert files["vendor/x/a.php"].is_vendor and files["tests/FooTest.php"].is_test
    assert files["big.php"].oversized and not files["mod.module"].oversized


def test_nul_bytes_are_made_storable(tmp_path: Path):
    f = tmp_path / "nul.php"
    f.write_text('<?php strpos($a, "\\0"); foo("a\\0b");\n')
    doc = next(_extractor().extract([FileRequest(f, "nul.php")], 1))
    vals = [a.get("v") for c in doc["calls"] for a in c["args"]]
    assert "\\0" in vals and "a\\0b" in vals
    assert "\x00" not in str(doc)
