"""Composer dependency analysis from ``composer.json`` and ``composer.lock`` (JSON only;
Composer itself is never run, so no plugin or script from the repository executes)."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Dependency:
    name: str
    constraint: str | None = None
    locked_version: str | None = None
    locked_reference: str | None = None
    is_dev: bool = False
    is_direct: bool = False
    is_platform: bool = False
    package_type: str | None = None
    source_url: str | None = None
    license: list[str] | None = None
    required_by: list[str] = field(default_factory=list)


@dataclass
class ComposerAnalysis:
    has_manifest: bool = False
    has_lock: bool = False
    dependencies: list[Dependency] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _is_platform(name: str) -> bool:
    n = name.lower()
    return n in (
        "php",
        "php-64bit",
        "hhvm",
        "composer",
        "composer-plugin-api",
        "composer-runtime-api",
    ) or n.startswith(("ext-", "lib-"))


def _load(path: Path, max_bytes: int) -> tuple[dict[str, Any] | None, str | None]:
    if not path.is_file() or path.is_symlink():
        return None, None
    if path.stat().st_size > max_bytes:
        return None, f"{path.name} is larger than {max_bytes} bytes; skipped"
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except ValueError as exc:
        return None, f"{path.name} is not valid JSON: {exc}"
    if not isinstance(data, dict):
        return None, f"{path.name} is not a JSON object"
    return data, None


def analyze(root: Path, max_bytes: int = 8 * 1024**2) -> ComposerAnalysis:
    result = ComposerAnalysis()
    manifest, warn = _load(root / "composer.json", max_bytes)
    if warn:
        result.warnings.append(warn)
    lock, warn = _load(root / "composer.lock", max_bytes)
    if warn:
        result.warnings.append(warn)
    result.has_manifest = manifest is not None
    result.has_lock = lock is not None

    deps: dict[str, Dependency] = {}

    def dep(name: str) -> Dependency:
        key = name.lower()
        if key not in deps:
            deps[key] = Dependency(name=name, is_platform=_is_platform(name))
        return deps[key]

    if manifest:
        for section, dev in (("require", False), ("require-dev", True)):
            reqs = manifest.get(section)
            if isinstance(reqs, dict):
                for name, constraint in reqs.items():
                    d = dep(str(name))
                    d.constraint = str(constraint)[:255]
                    d.is_direct = True
                    d.is_dev = dev

    required_by: dict[str, set[str]] = defaultdict(set)
    if lock:
        for section, dev in (("packages", False), ("packages-dev", True)):
            pkgs = lock.get(section)
            if not isinstance(pkgs, list):
                continue
            for pkg in pkgs:
                if not isinstance(pkg, dict) or "name" not in pkg:
                    continue
                d = dep(str(pkg["name"]))
                d.locked_version = str(pkg.get("version") or "")[:128] or None
                src = pkg.get("source") if isinstance(pkg.get("source"), dict) else None
                dist = pkg.get("dist") if isinstance(pkg.get("dist"), dict) else None
                d.locked_reference = str((src or dist or {}).get("reference") or "")[:128] or None
                d.source_url = (src or {}).get("url") or (dist or {}).get("url")
                d.package_type = str(pkg.get("type") or "")[:64] or None
                lic = pkg.get("license")
                d.license = [str(x) for x in lic] if isinstance(lic, list) else None
                if not d.is_direct:
                    d.is_dev = dev
                reqs_of = pkg.get("require")
                for req in reqs_of if isinstance(reqs_of, dict) else {}:
                    required_by[str(req).lower()].add(str(pkg["name"]))
    for key, d in deps.items():
        d.required_by = sorted(required_by.get(key, set()))
    # Transitive platform requirements (ext-*, php) of locked packages are noise; keep the
    # root's own platform requirements only.
    result.dependencies = sorted(
        (d for d in deps.values() if d.is_direct or not d.is_platform), key=lambda d: d.name.lower()
    )
    return result
