"""Client for the PHP extractor sidecar (``php-indexer/bin/argus-extract.php``).

The extractor uses nikic/PHP-Parser to *parse* PHP files and prints a JSON description of
each one. Analysed code is never executed: PHP-Parser is a pure parser, the extractor
never includes/evals its input, auto-prepend/append files are disabled, and the process
runs with a memory limit and a wall-clock timeout per batch. A batch that times out or
crashes is retried file by file, so one pathological file can't sink the whole index.
"""

from __future__ import annotations

import json
import logging
import subprocess
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from argus.core.errors import JobError

log = logging.getLogger(__name__)


def sanitize(value: Any) -> Any:
    """PostgreSQL text/JSONB can't store NUL: PHP string literals such as "\\0" become the
    visible two-character escape ``\\0``."""
    if isinstance(value, str):
        return value.replace("\x00", "\\0") if "\x00" in value else value
    if isinstance(value, list):
        return [sanitize(v) for v in value]
    if isinstance(value, dict):
        return {k: sanitize(v) for k, v in value.items()}
    return value


class ExtractorUnavailable(JobError):
    """PHP or the extractor's dependencies are missing or broken."""


@dataclass(frozen=True)
class ExtractorInfo:
    extractor_version: str
    php_version: str
    parser_version: str
    internal_functions: frozenset[str]

    @property
    def fingerprint(self) -> str:
        """Cache key component: results are only reusable for the same extractor + parser."""
        return f"x{self.extractor_version}-p{self.parser_version}"


@dataclass(frozen=True)
class FileRequest:
    abs_path: Path
    rel_path: str


class PhpExtractor:
    def __init__(
        self,
        php_binary: str,
        script: Path,
        *,
        memory_limit: str = "1024M",
        batch_timeout: int = 300,
    ) -> None:
        self.php_binary = php_binary
        self.script = script
        self.memory_limit = memory_limit
        self.batch_timeout = batch_timeout

    def _cmd(self, *extra: str) -> list[str]:
        return [
            self.php_binary,
            "-d",
            "auto_prepend_file=",
            "-d",
            "auto_append_file=",
            "-d",
            f"memory_limit={self.memory_limit}",
            "-d",
            "display_errors=stderr",
            str(self.script),
            *extra,
        ]

    def info(self) -> ExtractorInfo:
        if not self.script.is_file():
            raise ExtractorUnavailable(f"PHP extractor script not found at {self.script}")
        try:
            proc = subprocess.run(
                self._cmd("--info"), capture_output=True, text=True, timeout=60, check=False
            )
        except FileNotFoundError as exc:
            raise ExtractorUnavailable(f"PHP binary not found: {self.php_binary}") from exc
        except subprocess.TimeoutExpired as exc:
            raise ExtractorUnavailable("PHP extractor did not answer --info in 60 s") from exc
        if proc.returncode != 0:
            raise ExtractorUnavailable(
                "PHP extractor failed to start (is `composer install` done in php-indexer/?): "
                + proc.stderr.strip()[-500:]
            )
        data = json.loads(proc.stdout)
        return ExtractorInfo(
            extractor_version=str(data["extractor_version"]),
            php_version=str(data["php_version"]),
            parser_version=str(data["parser_version"]),
            internal_functions=frozenset(f.lower() for f in data["internal_functions"]),
        )

    def _run_batch(self, batch: Sequence[FileRequest]) -> dict[str, dict[str, Any]]:
        payload = "".join(
            json.dumps({"path": str(f.abs_path), "rel": f.rel_path}) + "\n" for f in batch
        )
        proc = subprocess.run(
            self._cmd(),
            input=payload,
            capture_output=True,
            text=True,
            timeout=self.batch_timeout,
            check=False,
        )
        results: dict[str, dict[str, Any]] = {}
        for line in proc.stdout.splitlines():
            if not line.strip():
                continue
            try:
                doc = json.loads(line)
            except json.JSONDecodeError:
                log.warning("unparseable extractor output line", extra={"head": line[:200]})
                continue
            results[str(doc.get("rel"))] = doc
        if proc.returncode != 0 and len(results) < len(batch):
            raise RuntimeError(f"extractor exited {proc.returncode}: {proc.stderr.strip()[-300:]}")
        return results

    def extract(self, files: Sequence[FileRequest], batch_size: int) -> Iterator[dict[str, Any]]:
        """Yield one result document per requested file (in batches)."""
        for start in range(0, len(files), batch_size):
            batch = files[start : start + batch_size]
            try:
                results = self._run_batch(batch)
            except (subprocess.TimeoutExpired, RuntimeError) as exc:
                log.warning(
                    "extractor batch failed; retrying file by file",
                    extra={"error": str(exc)[:300], "files": len(batch)},
                )
                results = {}
                for f in batch:
                    try:
                        results.update(self._run_batch([f]))
                    except (subprocess.TimeoutExpired, RuntimeError) as one_exc:
                        reason = (
                            "timed out"
                            if isinstance(one_exc, subprocess.TimeoutExpired)
                            else str(one_exc)[:300]
                        )
                        results[f.rel_path] = {
                            "rel": f.rel_path,
                            "status": "error",
                            "transient": True,
                            "errors": [{"message": f"extractor {reason}", "line": None}],
                        }
            for f in batch:
                yield sanitize(
                    results.get(
                        f.rel_path,
                        {
                            "rel": f.rel_path,
                            "status": "error",
                            "transient": True,
                            "errors": [{"message": "no extractor output", "line": None}],
                        },
                    )
                )
