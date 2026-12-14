"""Static metadata collection over an exported snapshot.

Pure file reading: nothing in the snapshot is executed or interpreted beyond JSON /
plain-text parsing. Framework detection here is a lightweight *hint* recorded with its
evidence; Milestone 2 replaces it with AST-based detection.
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

LANGUAGE_BY_EXT: dict[str, str] = {
    ".php": "PHP",
    ".phtml": "PHP",
    ".inc": "PHP",
    ".module": "PHP",
    ".install": "PHP",
    ".theme": "PHP",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".css": "CSS",
    ".scss": "SCSS",
    ".less": "Less",
    ".html": "HTML",
    ".htm": "HTML",
    ".twig": "Twig",
    ".py": "Python",
    ".rb": "Ruby",
    ".go": "Go",
    ".java": "Java",
    ".sh": "Shell",
    ".sql": "SQL",
    ".xml": "XML",
    ".yml": "YAML",
    ".yaml": "YAML",
    ".json": "JSON",
    ".md": "Markdown",
}
# Data/markup formats never count as a repository's *primary* language.
_NON_PRIMARY = {"JSON", "YAML", "XML", "Markdown", "HTML", "CSS", "SCSS", "Less", "SQL"}
_PHP_LANGS = {"PHP", "Blade"}
_SKIP_DIRS = {".git", "node_modules"}

_LICENSE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("GPL-3.0", re.compile(r"GNU GENERAL PUBLIC LICENSE\s+Version 3", re.I)),
    ("GPL-2.0", re.compile(r"GNU GENERAL PUBLIC LICENSE\s+Version 2", re.I)),
    ("LGPL", re.compile(r"GNU LESSER GENERAL PUBLIC LICENSE", re.I)),
    ("AGPL-3.0", re.compile(r"GNU AFFERO GENERAL PUBLIC LICENSE", re.I)),
    ("Apache-2.0", re.compile(r"Apache License,?\s+Version 2\.0", re.I)),
    ("MIT", re.compile(r"Permission is hereby granted, free of charge", re.I)),
    ("BSD-3-Clause", re.compile(r"Neither the name of", re.I)),
    ("MPL-2.0", re.compile(r"Mozilla Public License,?\s+(v\.|version)\s*2\.0", re.I)),
]
_WP_PLUGIN = re.compile(r"^[ \t/*#@]*Plugin Name\s*:\s*(.+)$", re.M | re.I)
_WP_THEME = re.compile(r"^[ \t/*#@]*Theme Name\s*:\s*(.+)$", re.M | re.I)
_WP_VERSION = re.compile(r"^[ \t/*#@]*Version\s*:\s*([^\s*]+)", re.M | re.I)
_WP_REQUIRES_PHP = re.compile(r"^[ \t/*#@]*Requires PHP\s*:\s*([^\s*]+)", re.M | re.I)
_WP_STABLE_TAG = re.compile(r"^Stable tag\s*:\s*(\S+)", re.M | re.I)

_COMPOSER_FRAMEWORKS: list[tuple[str, str]] = [
    ("laravel/framework", "laravel"),
    ("symfony/framework-bundle", "symfony"),
    ("drupal/core", "drupal"),
    ("drupal/core-recommended", "drupal"),
    ("magento/framework", "magento"),
    ("cakephp/cakephp", "cakephp"),
    ("yiisoft/yii2", "yii"),
    ("codeigniter4/framework", "codeigniter"),
    ("laminas/laminas-mvc", "laminas"),
    ("slim/slim", "slim"),
]
_COMPOSER_TYPES: dict[str, str] = {
    "wordpress-plugin": "wordpress-plugin",
    "wordpress-theme": "wordpress-theme",
    "drupal-module": "drupal-module",
    "drupal-theme": "drupal-theme",
    "magento2-module": "magento-module",
    "symfony-bundle": "symfony-bundle",
    "laravel-package": "laravel-package",
}


@dataclass
class RepositoryMetadata:
    file_count: int = 0
    size_bytes: int = 0
    php_file_count: int = 0
    language_stats: dict[str, dict[str, int]] = field(default_factory=dict)
    primary_language: str | None = None
    framework: str | None = None
    framework_evidence: list[dict[str, Any]] = field(default_factory=list)
    license: str | None = None
    php_version_constraint: str | None = None
    composer: dict[str, Any] | None = None
    release_version: str | None = None


def _read_text(path: Path, limit: int) -> str | None:
    try:
        if path.is_symlink() or not path.is_file():
            return None
        with path.open("rb") as fh:
            return fh.read(limit).decode("utf-8", errors="replace")
    except OSError:
        return None


def _language_for(name: str) -> str | None:
    lower = name.lower()
    if lower.endswith(".blade.php"):
        return "Blade"
    return LANGUAGE_BY_EXT.get(os.path.splitext(lower)[1])


def collect(root: Path, max_file_bytes: int = 1024**2) -> RepositoryMetadata:
    meta = RepositoryMetadata()
    files: Counter[str] = Counter()
    sizes: Counter[str] = Counter()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        for fname in filenames:
            full = os.path.join(dirpath, fname)
            try:
                st = os.lstat(full)
            except OSError:
                continue
            meta.file_count += 1
            meta.size_bytes += st.st_size
            lang = _language_for(fname)
            if lang:
                files[lang] += 1
                sizes[lang] += st.st_size
            if lang in _PHP_LANGS:
                meta.php_file_count += 1
    meta.language_stats = {
        lang: {"files": files[lang], "bytes": sizes[lang]} for lang in sorted(files)
    }
    code = {k: v for k, v in sizes.items() if k not in _NON_PRIMARY}
    if code:
        primary = max(code, key=lambda k: code[k])
        meta.primary_language = "PHP" if primary == "Blade" else primary

    _composer(root, meta, max_file_bytes)
    _wordpress(root, meta)
    _drupal_magento(root, meta)
    if meta.license is None:
        meta.license = _license_file(root)
    if meta.framework_evidence:
        meta.framework = meta.framework_evidence[0]["framework"]
    return meta


def _composer(root: Path, meta: RepositoryMetadata, limit: int) -> None:
    text = _read_text(root / "composer.json", limit + 1)
    if text is None:
        return
    if len(text) > limit:
        meta.composer = {"error": "composer.json exceeds size limit"}
        return
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        meta.composer = {"error": f"invalid composer.json: {exc.msg}"}
        return
    if not isinstance(data, dict):
        meta.composer = {"error": "composer.json is not an object"}
        return

    def _str_map(v: Any) -> dict[str, str]:
        return {str(k): str(x) for k, x in v.items()} if isinstance(v, dict) else {}

    require = _str_map(data.get("require"))
    require_dev = _str_map(data.get("require-dev"))
    lic = data.get("license")
    license_str = (
        " OR ".join(map(str, lic)) if isinstance(lic, list) else (str(lic) if lic else None)
    )
    meta.composer = {
        "name": data.get("name") if isinstance(data.get("name"), str) else None,
        "description": data.get("description")
        if isinstance(data.get("description"), str)
        else None,
        "type": data.get("type") if isinstance(data.get("type"), str) else None,
        "version": data.get("version") if isinstance(data.get("version"), str) else None,
        "license": license_str,
        "require": require,
        "require_dev": require_dev,
        "has_lockfile": (root / "composer.lock").is_file(),
    }
    if license_str:
        meta.license = license_str[:128]
    if "php" in require:
        meta.php_version_constraint = require["php"][:128]
    if meta.composer["version"]:
        meta.release_version = meta.composer["version"]
    ctype = meta.composer["type"]
    if ctype in _COMPOSER_TYPES:
        meta.framework_evidence.append(
            {
                "framework": _COMPOSER_TYPES[ctype],
                "source": "composer.json",
                "reason": f"type={ctype}",
            }
        )
    for pkg, fw in _COMPOSER_FRAMEWORKS:
        if pkg in require:
            meta.framework_evidence.append(
                {
                    "framework": fw,
                    "source": "composer.json",
                    "reason": f"require {pkg} {require[pkg]}",
                }
            )


def _wordpress(root: Path, meta: RepositoryMetadata) -> None:
    # Plugin header lives in a top-level PHP file (WordPress only scans one level deep).
    for php in sorted(root.glob("*.php")):
        head = _read_text(php, 8192)
        if head and (m := _WP_PLUGIN.search(head)):
            meta.framework_evidence.insert(
                0,
                {
                    "framework": "wordpress-plugin",
                    "source": php.name,
                    "reason": f"Plugin Name: {m.group(1).strip()[:100]}",
                },
            )
            if (v := _WP_VERSION.search(head)) and not meta.release_version:
                meta.release_version = v.group(1)[:128]
            if (r := _WP_REQUIRES_PHP.search(head)) and not meta.php_version_constraint:
                meta.php_version_constraint = f">={r.group(1)}"[:128]
            break
    style = _read_text(root / "style.css", 8192)
    if style and (m := _WP_THEME.search(style)):
        meta.framework_evidence.insert(
            0,
            {
                "framework": "wordpress-theme",
                "source": "style.css",
                "reason": f"Theme Name: {m.group(1).strip()[:100]}",
            },
        )
        if (v := _WP_VERSION.search(style)) and not meta.release_version:
            meta.release_version = v.group(1)[:128]
    readme = _read_text(root / "readme.txt", 16384)
    if readme and (s := _WP_STABLE_TAG.search(readme)) and not meta.release_version:
        meta.release_version = s.group(1)[:128]


def _drupal_magento(root: Path, meta: RepositoryMetadata) -> None:
    for info in sorted(root.glob("*.info.yml")):
        text = _read_text(info, 8192) or ""
        if re.search(r"^type:\s*module", text, re.M):
            meta.framework_evidence.append(
                {"framework": "drupal-module", "source": info.name, "reason": "type: module"}
            )
            break
    reg = _read_text(root / "registration.php", 8192)
    if reg and "ComponentRegistrar" in reg:
        meta.framework_evidence.append(
            {
                "framework": "magento-module",
                "source": "registration.php",
                "reason": "ComponentRegistrar::register",
            }
        )


def _license_file(root: Path) -> str | None:
    for name in ("LICENSE", "LICENSE.txt", "LICENSE.md", "COPYING", "license.txt"):
        text = _read_text(root / name, 16384)
        if text:
            for spdx, pattern in _LICENSE_PATTERNS:
                if pattern.search(text):
                    return spdx
            return "unrecognised"
    return None
