"""Discover the PHP files of a snapshot and hash them (streaming, symlinks never followed)."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

PHP_EXTENSIONS = (".php", ".phtml", ".inc", ".module", ".install", ".theme", ".profile")
# Blade templates are compiled by Laravel into PHP; their source isn't PHP syntax.
_EXCLUDED_SUFFIXES = (".blade.php",)
_SKIP_DIRS = {".git", "node_modules", "bower_components", ".svn", ".hg"}
_VENDOR_DIRS = {"vendor", "third-party", "third_party", "thirdparty"}
_TEST_DIRS = {"test", "tests", "spec", "specs", "__tests__", "fixtures"}


@dataclass(frozen=True)
class DiscoveredFile:
    rel_path: str
    abs_path: Path
    size_bytes: int
    sha256: str
    oversized: bool  # over the parse size limit: listed and hashed, not parsed
    is_vendor: bool
    is_test: bool


def is_php_path(name: str) -> bool:
    lower = name.lower()
    return lower.endswith(PHP_EXTENSIONS) and not lower.endswith(_EXCLUDED_SUFFIXES)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def discover(root: Path, max_file_bytes: int) -> list[DiscoveredFile]:
    """All PHP files under ``root``, sorted by path."""
    out: list[DiscoveredFile] = []
    root = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
        for fname in sorted(filenames):
            if not is_php_path(fname):
                continue
            full = Path(dirpath) / fname
            try:
                st = full.lstat()
            except OSError:
                continue
            if not os.path.isfile(full) or full.is_symlink():
                continue
            rel = full.relative_to(root).as_posix()
            parts = {p.lower() for p in rel.split("/")[:-1]}
            out.append(
                DiscoveredFile(
                    rel_path=rel,
                    abs_path=full,
                    size_bytes=st.st_size,
                    sha256=_sha256(full),
                    oversized=st.st_size > max_file_bytes,
                    is_vendor=bool(parts & _VENDOR_DIRS),
                    is_test=bool(parts & _TEST_DIRS) or fname.endswith("Test.php"),
                )
            )
    out.sort(key=lambda f: f.rel_path)
    return out
