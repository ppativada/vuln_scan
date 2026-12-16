"""Content-addressed cache of extractor results.

Keyed by the file's SHA-256 and the extractor fingerprint, so unchanged files are parsed
once no matter how many versions (commits) of a repository, or how many repositories,
contain them. This is what makes re-indexing a new commit incremental.
"""

from __future__ import annotations

import contextlib
import gzip
import json
import os
import tempfile
from pathlib import Path
from typing import Any


class ExtractionCache:
    def __init__(self, root: Path, fingerprint: str) -> None:
        self.dir = root / fingerprint
        self.hits = 0
        self.misses = 0

    def _path(self, sha256: str) -> Path:
        return self.dir / sha256[:2] / f"{sha256}.json.gz"

    def has(self, sha256: str) -> bool:
        return self._path(sha256).is_file()

    def get(self, sha256: str) -> dict[str, Any] | None:
        path = self._path(sha256)
        try:
            with gzip.open(path, "rt", encoding="utf-8") as fh:
                doc: dict[str, Any] = json.load(fh)
        except FileNotFoundError:
            self.misses += 1
            return None
        except (OSError, ValueError, EOFError):
            # Corrupt entry (e.g. interrupted write on another host): drop it and re-parse.
            with contextlib.suppress(OSError):
                path.unlink()
            self.misses += 1
            return None
        self.hits += 1
        return doc

    def put(self, sha256: str, doc: dict[str, Any]) -> None:
        path = self._path(sha256)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb") as gz:
                gz.write(json.dumps(doc, separators=(",", ":")).encode("utf-8"))
            os.replace(tmp, path)  # atomic: readers never see a partial entry
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
