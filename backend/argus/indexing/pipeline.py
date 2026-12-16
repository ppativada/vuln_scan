"""Source indexing job: turn an ingested snapshot into a searchable structured index.

Stages (see ``services.jobs.INDEX_STAGES``):

1. ``prepare``                check the snapshot and the PHP extractor; clear any old index
2. ``discover_files``         list and hash PHP files (symlinks never followed)
3. ``parse``                  run the extractor on files whose content hash isn't cached yet
4. ``store_symbols``          pass 1: files, classes, functions -> DB and symbol table
5. ``resolve_relationships``  pass 2: call graph, callbacks, includes, globals, registrations
6. ``detect_frameworks``      score frameworks from AST evidence + manifest hints
7. ``analyze_composer``       composer.json / composer.lock dependency records
8. ``finalize``               statistics, index status

Memory stays bounded: extractor output is streamed through the on-disk cache, and only the
declaration-level symbol table is held in memory between the two passes.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session, sessionmaker

from argus.core.config import Settings
from argus.core.errors import JobError
from argus.indexing import composer as composer_mod
from argus.indexing import frameworks as fw
from argus.indexing.cache import ExtractionCache
from argus.indexing.extractor import FileRequest, PhpExtractor
from argus.indexing.files import DiscoveredFile, discover
from argus.indexing.resolver import ClassInfo, Resolution, SymbolTable, callback_edge
from argus.models import (
    AnalysisJob,
    CallGraphEdge,
    CallKind,
    ClassKind,
    ComposerDependency,
    FrameworkRegistration,
    FunctionKind,
    IndexStatus,
    JobStatus,
    ParseStatus,
    Repository,
    RepositoryVersion,
    SourceClass,
    SourceFile,
    SourceFunction,
    SourceGlobalUse,
    SourceInclude,
    SourceIndex,
    StageStatus,
    VersionStatus,
)
from argus.services import jobs as job_svc
from argus.services.stage_runner import StagedJobRunner

log = logging.getLogger(__name__)

# Insert order respects foreign keys; clear order is the reverse.
_INDEX_TABLES: list[type[Any]] = [
    SourceFile,
    SourceClass,
    SourceFunction,
    CallGraphEdge,
    SourceInclude,
    SourceGlobalUse,
    FrameworkRegistration,
    ComposerDependency,
]


def clear_index_rows(session: Session, version_id: uuid.UUID) -> None:
    for model in reversed(_INDEX_TABLES):
        session.execute(delete(model).where(model.repository_version_id == version_id))


class _RowBuffer:
    """Batches bulk inserts; flushes every table in FK order once any buffer is large."""

    def __init__(self, session: Session, limit: int = 2000) -> None:
        self.session = session
        self.limit = limit
        self.rows: dict[type[Any], list[dict[str, Any]]] = {m: [] for m in _INDEX_TABLES}
        self.counts: Counter[str] = Counter()

    def add(self, model: type[Any], row: dict[str, Any]) -> None:
        self.rows[model].append(row)
        self.counts[model.__tablename__] += 1
        if len(self.rows[model]) >= self.limit:
            self.flush()

    def flush(self) -> None:
        for model in _INDEX_TABLES:
            rows = self.rows[model]
            if rows:
                self.session.execute(insert(model), rows)
                rows.clear()


def _function_label(fn: dict[str, Any], rel: str) -> str:
    if fn["kind"] in ("function", "method") and fn.get("fqn"):
        return str(fn["fqn"])
    tag = "{closure}" if fn["kind"] == "closure" else "{fn}"
    return f"{tag}@{rel}:{fn['start']}"


class IndexingPipeline(StagedJobRunner):
    label = "indexing"

    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker[Session],
        extractor: PhpExtractor | None = None,
    ) -> None:
        super().__init__(settings, session_factory)
        self.extractor = extractor or PhpExtractor(
            settings.php_binary,
            settings.php_extractor_path,
            memory_limit=settings.php_extractor_memory_limit,
            batch_timeout=settings.index_batch_timeout_seconds,
        )

    # ------------------------------------------------------------------ helpers

    def _progress(
        self, session: Session, job: AnalysisJob, stage: str, done: int, total: int, **extra: Any
    ) -> None:
        stages = job_svc.STAGES[job.job_type]
        names = [n for n, _ in stages]
        i = names.index(stage)
        lo = stages[i - 1][1] if i else 0
        hi = stages[i][1]
        job.progress = int(lo + (hi - lo) * (done / total if total else 1))
        job_svc.stage_by_name(job, stage).details = {"done": done, "total": total, **extra}
        self._checkpoint(session, job)

    def _on_stopped(self, session: Session, job: AnalysisJob) -> None:
        if job.repository_version_id is None:
            return
        idx = session.scalar(
            select(SourceIndex).where(
                SourceIndex.repository_version_id == job.repository_version_id
            )
        )
        if idx is None or idx.job_id != job.id:
            return  # another job owns the index now; leave it alone
        clear_index_rows(session, job.repository_version_id)
        idx.status = IndexStatus.FAILED
        idx.error_message = job.error_message or (
            "Indexing was cancelled" if job.status == JobStatus.CANCELLED else "Indexing stopped"
        )
        idx.stats = None
        idx.finished_at = job_svc.now()

    # --------------------------------------------------------------------- run

    def _run(self, session: Session, job: AnalysisJob) -> None:
        t0 = time.monotonic()
        s = self.settings

        # 1. prepare
        self._begin(session, job, "prepare")
        version = (
            session.get(RepositoryVersion, job.repository_version_id)
            if job.repository_version_id
            else None
        )
        if version is None:
            raise JobError("Repository version no longer exists")
        if version.status != VersionStatus.READY or not version.storage_path:
            raise JobError("Repository version is not ingested (status must be ready)")
        root = (s.storage_root / version.storage_path).resolve()
        if not root.is_dir() or not root.is_relative_to(s.storage_root.resolve()):
            raise JobError(f"Snapshot directory missing: {version.storage_path}")
        info = self.extractor.info()
        clear_index_rows(session, version.id)
        idx = session.scalar(
            select(SourceIndex).where(SourceIndex.repository_version_id == version.id)
        )
        if idx is None:
            idx = SourceIndex(repository_version_id=version.id, status=IndexStatus.RUNNING)
            session.add(idx)
        idx.job_id = job.id
        idx.status = IndexStatus.RUNNING
        idx.extractor_version = info.extractor_version
        idx.parser_version = info.parser_version
        idx.php_version = info.php_version
        idx.stats = None
        idx.frameworks = None
        idx.primary_framework = None
        idx.error_message = None
        idx.started_at = job_svc.now()
        idx.finished_at = None
        self._done(
            session,
            job,
            "prepare",
            f"nikic/php-parser {info.parser_version} on PHP {info.php_version}, "
            f"extractor v{info.extractor_version}",
        )

        # 2. discover_files
        self._begin(session, job, "discover_files")
        files = discover(root, s.index_max_file_bytes)
        if len(files) > s.index_max_files:
            raise JobError(
                f"{len(files)} PHP files exceeds the index limit of {s.index_max_files} "
                "(ARGUS_INDEX_MAX_FILES)"
            )
        oversized = sum(f.oversized for f in files)
        self._done(
            session,
            job,
            "discover_files",
            f"{len(files)} PHP files ({oversized} over the parse size limit, "
            f"{sum(f.is_vendor for f in files)} vendored)",
        )

        # 3. parse
        self._begin(session, job, "parse")
        cache = ExtractionCache(s.extraction_cache_dir, info.fingerprint)
        transient: dict[str, dict[str, Any]] = {}
        todo = [f for f in files if not f.oversized and not cache.has(f.sha256)]
        cached = len(files) - oversized - len(todo)
        self._parse(session, job, todo, cache, transient, cached)
        self._done(
            session,
            job,
            "parse",
            f"Parsed {len(todo)} files; reused {cached} unchanged files from the content cache",
            {
                "parsed": len(todo),
                "reused_from_cache": cached,
                "transient_failures": len(transient),
            },
        )

        def load(f: DiscoveredFile) -> dict[str, Any]:
            if f.oversized:
                return {
                    "rel": f.rel_path,
                    "status": "skipped",
                    "errors": [{"message": "file over size limit; not parsed", "line": None}],
                }
            doc = transient.get(f.rel_path) or cache.get(f.sha256)
            if doc is None:
                return {
                    "rel": f.rel_path,
                    "status": "error",
                    "errors": [{"message": "extraction result missing", "line": None}],
                }
            return doc

        # 4. store_symbols
        self._begin(session, job, "store_symbols")
        symbols = SymbolTable(internal_functions=info.internal_functions)
        buf = _RowBuffer(session)
        fn_ids: dict[str, list[uuid.UUID]] = {}
        file_ids: dict[str, uuid.UUID] = {}
        parse_counts: Counter[str] = Counter()
        fn_kinds: Counter[str] = Counter()
        class_kinds: Counter[str] = Counter()
        for n, f in enumerate(files, 1):
            doc = load(f)
            fid = uuid.uuid4()
            file_ids[f.rel_path] = fid
            symbols.files[f.rel_path] = fid
            parse_counts[doc["status"]] += 1
            self._store_file(buf, version.id, f, fid, doc, symbols, fn_ids, fn_kinds, class_kinds)
            if n % 500 == 0:
                buf.flush()
                self._progress(session, job, "store_symbols", n, len(files))
        buf.flush()
        self._done(
            session,
            job,
            "store_symbols",
            f"{sum(class_kinds.values())} classes/interfaces/traits, "
            f"{sum(fn_kinds.values())} functions/methods/closures",
            {"classes": dict(class_kinds), "functions": dict(fn_kinds)},
        )

        # 5. resolve_relationships
        self._begin(session, job, "resolve_relationships")
        signals = fw.FrameworkSignals()
        edge_targets: Counter[str] = Counter()
        edge_resolutions: Counter[str] = Counter()
        include_res: Counter[str] = Counter()
        reg_kinds: Counter[str] = Counter()
        for n, f in enumerate(files, 1):
            doc = load(f)
            self._relate_file(
                buf,
                version.id,
                f,
                file_ids[f.rel_path],
                doc,
                symbols,
                fn_ids.get(f.rel_path, []),
                signals,
                edge_targets,
                edge_resolutions,
                include_res,
                reg_kinds,
            )
            if n % 500 == 0:
                buf.flush()
                self._progress(session, job, "resolve_relationships", n, len(files))
        buf.flush()
        total_edges = sum(edge_targets.values())
        self._done(
            session,
            job,
            "resolve_relationships",
            f"{total_edges} call sites ({edge_targets['project']} resolved to project code, "
            f"{edge_targets['internal']} PHP built-ins, {edge_targets['external']} external, "
            f"{edge_targets['unknown']} unresolved); {sum(reg_kinds.values())} framework "
            "entry points",
            {
                "call_targets": dict(edge_targets),
                "call_resolutions": dict(edge_resolutions),
                "includes": dict(include_res),
                "registrations": dict(reg_kinds),
            },
        )

        # 6. detect_frameworks
        self._begin(session, job, "detect_frameworks")
        detected = fw.detect(signals, version.framework, list(file_ids))
        primary = next((d["framework"] for d in detected if d["confidence"] != "low"), None)
        idx.frameworks = detected
        idx.primary_framework = primary
        if version.framework is None and primary is not None:
            # M1 manifest heuristics found nothing; the AST evidence did.
            version.framework = primary
            version.framework_evidence = [
                *(version.framework_evidence or []),
                {"source": "ast_index", "framework": primary},
            ]
            repo = session.get(Repository, version.repository_id)
            if repo is not None and repo.framework is None:
                repo.framework = primary
        self._done(
            session,
            job,
            "detect_frameworks",
            "Detected: "
            + (", ".join(f"{d['framework']} ({d['confidence']})" for d in detected) or "none"),
        )

        # 7. analyze_composer
        self._begin(session, job, "analyze_composer")
        comp = composer_mod.analyze(root)
        for d in comp.dependencies:
            buf.add(
                ComposerDependency,
                {
                    "id": uuid.uuid4(),
                    "repository_version_id": version.id,
                    "name": d.name[:255],
                    "constraint": d.constraint,
                    "locked_version": d.locked_version,
                    "locked_reference": d.locked_reference,
                    "is_dev": d.is_dev,
                    "is_direct": d.is_direct,
                    "is_platform": d.is_platform,
                    "package_type": d.package_type,
                    "source_url": d.source_url,
                    "license": d.license,
                    "required_by": d.required_by or None,
                },
            )
        buf.flush()
        self._done(
            session,
            job,
            "analyze_composer",
            (
                f"{len(comp.dependencies)} dependencies"
                + (" (composer.lock present)" if comp.has_lock else " (no composer.lock)")
            )
            if comp.has_manifest or comp.has_lock
            else "No composer.json in the repository root",
            {"warnings": comp.warnings} if comp.warnings else None,
            skipped=not (comp.has_manifest or comp.has_lock),
        )

        # 8. finalize
        self._begin(session, job, "finalize")
        resolved_project = edge_targets["project"]
        stats = {
            "files": len(files),
            "parse_status": dict(parse_counts),
            "vendor_files": sum(f.is_vendor for f in files),
            "test_files": sum(f.is_test for f in files),
            "classes": dict(class_kinds),
            "functions": dict(fn_kinds),
            "call_sites": total_edges,
            "call_targets": dict(edge_targets),
            "call_resolutions": dict(edge_resolutions),
            "resolvable_call_ratio": round(
                (resolved_project + edge_targets["internal"]) / total_edges, 4
            )
            if total_edges
            else None,
            "includes": dict(include_res),
            "registrations": dict(reg_kinds),
            "superglobal_uses": buf.counts["source_global_uses"],
            "composer_dependencies": len(comp.dependencies),
            "parse_cache": {"parsed_now": len(todo), "reused": cached},
            "duration_seconds": round(time.monotonic() - t0, 2),
        }
        idx.stats = stats
        idx.status = IndexStatus.READY
        idx.finished_at = job_svc.now()
        job.result = {
            "repository_version_id": str(version.id),
            "files": len(files),
            "classes": sum(class_kinds.values()),
            "functions": sum(fn_kinds.values()),
            "call_sites": total_edges,
            "entry_points": sum(reg_kinds.values()),
            "primary_framework": primary,
            "parse_errors": parse_counts["error"],
        }
        job_svc.set_stage(job, "finalize", StageStatus.SUCCEEDED, "Index ready")
        job.status = JobStatus.SUCCEEDED
        job.progress = 100
        job.current_stage = None
        job.finished_at = job_svc.now()
        session.commit()
        log.info("indexing succeeded", extra={"job_id": str(job.id), **job.result})

    # ------------------------------------------------------------------- parse

    def _parse(
        self,
        session: Session,
        job: AnalysisJob,
        todo: list[DiscoveredFile],
        cache: ExtractionCache,
        transient: dict[str, dict[str, Any]],
        cached: int,
    ) -> None:
        by_rel = {f.rel_path: f for f in todo}
        requests = [FileRequest(f.abs_path, f.rel_path) for f in todo]
        batch = max(1, self.settings.index_batch_size)
        done = 0
        for doc in self.extractor.extract(requests, batch):
            f = by_rel.get(str(doc.get("rel")))
            done += 1
            if f is None:
                continue
            if doc.get("transient"):
                transient[f.rel_path] = doc
            else:
                cache.put(f.sha256, doc)
            if done % batch == 0:
                self._progress(session, job, "parse", done, len(todo), reused_from_cache=cached)

    # ------------------------------------------------------------ pass 1: store

    def _store_file(
        self,
        buf: _RowBuffer,
        version_id: uuid.UUID,
        f: DiscoveredFile,
        file_id: uuid.UUID,
        doc: dict[str, Any],
        symbols: SymbolTable,
        fn_ids: dict[str, list[uuid.UUID]],
        fn_kinds: Counter[str],
        class_kinds: Counter[str],
    ) -> None:
        classes = doc.get("classes") or []
        functions = doc.get("functions") or []
        buf.add(
            SourceFile,
            {
                "id": file_id,
                "repository_version_id": version_id,
                "path": f.rel_path,
                "sha256": f.sha256,
                "size_bytes": f.size_bytes,
                "line_count": doc.get("lines"),
                "is_vendor": f.is_vendor,
                "is_test": f.is_test,
                "parse_status": ParseStatus(doc["status"]),
                "parse_errors": doc.get("errors") or None,
                "namespaces": sorted({n["name"] for n in doc.get("namespaces") or []}) or None,
                "imports": doc.get("uses") or None,
                "class_count": len(classes),
                "function_count": len(functions),
            },
        )
        class_ids: dict[str, uuid.UUID] = {}
        for c in classes:
            cid = uuid.uuid4()
            class_ids[c["fqn"].lower()] = cid
            class_kinds[c["kind"]] += 1
            symbols.add_class(ClassInfo(cid, c["fqn"], c["kind"], c["extends"], c["traits"]))
            buf.add(
                SourceClass,
                {
                    "id": cid,
                    "repository_version_id": version_id,
                    "file_id": file_id,
                    "kind": ClassKind(c["kind"]),
                    "name": (c.get("name") or "")[:255] or None,
                    "fqn": c["fqn"],
                    "namespace": c.get("namespace") or None,
                    "extends": c.get("extends") or [],
                    "implements": c.get("implements") or [],
                    "traits": c.get("traits") or [],
                    "is_abstract": bool(c.get("abstract")),
                    "is_final": bool(c.get("final")),
                    "is_anonymous": bool(c.get("anonymous")),
                    "start_line": c["start"],
                    "end_line": c["end"],
                    "attributes": c.get("attributes") or None,
                    "annotations": c.get("annotations") or None,
                    "properties": c.get("properties") or None,
                },
            )
        reads: Counter[int] = Counter(
            g["fn"]
            for g in doc.get("globals") or []
            if g["kind"] == "superglobal" and g["fn"] is not None
        )
        ids: list[uuid.UUID] = []
        for fn in functions:
            fid = uuid.uuid4()
            ids.append(fid)
            fn_kinds[fn["kind"]] += 1
            fqn = _function_label(fn, f.rel_path)
            symbols.add_function(
                fid, fn["kind"], fqn, fn.get("name"), fn.get("class_fqn"), f.rel_path, fn["start"]
            )
            parent = fn.get("parent_key")
            buf.add(
                SourceFunction,
                {
                    "id": fid,
                    "repository_version_id": version_id,
                    "file_id": file_id,
                    "class_id": class_ids.get(str(fn.get("class_fqn") or "").lower()),
                    "parent_function_id": ids[parent] if parent is not None else None,
                    "kind": FunctionKind(fn["kind"]),
                    "name": (fn.get("name") or "")[:255] or None,
                    "fqn": fqn,
                    "class_fqn": fn.get("class_fqn"),
                    "visibility": fn.get("visibility"),
                    "is_static": bool(fn.get("static")),
                    "is_abstract": bool(fn.get("abstract")),
                    "params": fn.get("params") or [],
                    "return_type": fn.get("return_type"),
                    "start_line": fn["start"],
                    "end_line": fn["end"],
                    "attributes": fn.get("attributes") or None,
                    "annotations": fn.get("annotations") or None,
                    "metrics": fn.get("metrics"),
                    "superglobal_reads": reads[fn["key"]],
                },
            )
        fn_ids[f.rel_path] = ids

    # ---------------------------------------------------------- pass 2: relate

    def _relate_file(
        self,
        buf: _RowBuffer,
        version_id: uuid.UUID,
        f: DiscoveredFile,
        file_id: uuid.UUID,
        doc: dict[str, Any],
        symbols: SymbolTable,
        ids: list[uuid.UUID],
        signals: fw.FrameworkSignals,
        edge_targets: Counter[str],
        edge_resolutions: Counter[str],
        include_res: Counter[str],
        reg_kinds: Counter[str],
    ) -> None:
        rel = f.rel_path
        signals.observe_file(doc)

        def scope(key: int | None) -> uuid.UUID | None:
            return ids[key] if key is not None and key < len(ids) else None

        def edge(call: dict[str, Any], kind: CallKind, res: Resolution, name: str | None) -> None:
            edge_targets[res.target.value] += 1
            edge_resolutions[res.resolution] += 1
            buf.add(
                CallGraphEdge,
                {
                    "id": uuid.uuid4(),
                    "repository_version_id": version_id,
                    "file_id": file_id,
                    "caller_function_id": scope(call.get("fn")),
                    "line": call["line"],
                    "call_kind": kind,
                    "callee_name": name,
                    "callee_class": call.get("class") if kind != CallKind.CALLBACK else None,
                    "callee_fqn": res.callee_fqn,
                    "callee_function_id": res.function_id,
                    "target": res.target,
                    "resolution": res.resolution,
                    "confidence": res.confidence,
                    "receiver": call.get("receiver"),
                    "arguments": call.get("args") or None,
                    "candidate_count": res.candidate_count,
                },
            )

        def registration(reg: fw.Registration) -> None:
            signals.observe_registration(reg)
            reg_kinds[f"{reg.framework}:{reg.kind}"] += 1
            cb_text: str | None = None
            cb_id: uuid.UUID | None = None
            cb_res: str | None = None
            if reg.callback_fn_key is not None:
                cb_id = scope(reg.callback_fn_key)
                cb_text = symbols.function_fqn.get(cb_id) if cb_id else None
                cb_res = "declared_on_function"
            else:
                text, res = fw.resolve_registration_callback(reg, symbols, rel)
                cb_text = text
                if res is not None:
                    cb_id, cb_res = res.function_id, res.resolution
            details = dict(reg.details)
            perm_value = details.pop("_permission_value", None)
            if perm_value is not None:
                ptext, pres = symbols.resolve_callable(perm_value, rel)
                details["permission_callback"] = ptext
                details["permission_callback_function_id"] = (
                    str(pres.function_id) if pres.function_id else None
                )
                details["permission_callback_resolution"] = pres.resolution
            buf.add(
                FrameworkRegistration,
                {
                    "id": uuid.uuid4(),
                    "repository_version_id": version_id,
                    "file_id": file_id,
                    "function_id": None if reg.callback_fn_key is not None else scope(reg.fn_key),
                    "line": reg.line,
                    "framework": reg.framework,
                    "kind": reg.kind,
                    "name": reg.name,
                    "http_methods": reg.http_methods,
                    "callback": cb_text,
                    "callback_function_id": cb_id,
                    "callback_resolution": cb_res,
                    "confidence": reg.confidence,
                    "details": details or None,
                },
            )

        for call in doc.get("calls") or []:
            signals.observe_call(call)
            res = symbols.resolve_call(call)
            shown = call.get("name")
            if call["kind"] == "function":
                shown = call.get("fallback") or call.get("name")
            edge(call, CallKind(call["kind"]), res, shown)
            cb = callback_edge(symbols, call, rel)
            if cb is not None:
                text, cres = cb
                edge(call, CallKind.CALLBACK, cres, text)
            for reg in fw.wordpress_registrations(call) + fw.laravel_registrations(call):
                registration(reg)

        class_docs = {c["fqn"].lower(): c for c in doc.get("classes") or []}
        for fn in doc.get("functions") or []:
            cdoc = class_docs.get(str(fn.get("class_fqn") or "").lower())
            for reg in fw.symfony_registrations(fn, cdoc) + fw.drupal_registrations(fn, rel):
                registration(reg)

        for inc in doc.get("includes") or []:
            target, how, conf = symbols.resolve_include(inc.get("template"), rel)
            include_res[how] += 1
            buf.add(
                SourceInclude,
                {
                    "id": uuid.uuid4(),
                    "repository_version_id": version_id,
                    "file_id": file_id,
                    "function_id": scope(inc.get("fn")),
                    "line": inc["line"],
                    "kind": inc["kind"],
                    "template": inc.get("template"),
                    "expression": inc.get("expr"),
                    "resolved_file_id": target,
                    "resolution": how,
                    "confidence": conf,
                },
            )

        for g in doc.get("globals") or []:
            buf.add(
                SourceGlobalUse,
                {
                    "id": uuid.uuid4(),
                    "repository_version_id": version_id,
                    "file_id": file_id,
                    "function_id": scope(g.get("fn")),
                    "line": g["line"],
                    "kind": g["kind"],
                    "name": g["name"][:64],
                    "key": g.get("key"),
                },
            )


def snapshot_root(settings: Settings, version: RepositoryVersion) -> Path | None:
    if not version.storage_path:
        return None
    return settings.storage_root / version.storage_path


__all__ = ["IndexingPipeline", "clear_index_rows", "snapshot_root"]
