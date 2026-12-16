# Implementation status

_Last updated: 2026-12-16. Milestone 2 complete (pending review). Milestone 3 not started._

## Milestone 1: Foundation ✅

Acceptance criterion met and verified on 2026-12-14 (see git history of this file for the
detailed M1 test record): register a public PHP repository, ingest a specific commit, monitor
the job.

## Milestone 2: PHP intelligence ✅

Acceptance criterion: *ARGUS can parse a PHP repository and produce a searchable structured
representation of its source code.* **Met and verified** (details below).

| Component | Status |
|---|---|
| PHP extractor: nikic/php-parser 5.10, name resolution, error recovery, parse-only | done |
| Extracted: files, namespaces, imports, classes/interfaces/traits/enums, functions/methods/closures, params, return types, calls (function/method/static/new), literal argument summaries, includes, superglobals, `global`, attributes, doc annotations, branch/loop/return/try metrics | done |
| Tables + migration 0002 (upgrade/downgrade tested) | done |
| Call graph: namespace fallback, aliases, hierarchy, traits, `$this`/`self`/`static`/`parent`, local type inference, callbacks into built-ins, confidence + resolution per edge | done |
| Include resolution (`__DIR__`, `dirname(__FILE__)`, `plugin_dir_path`, relative, constant-prefixed suffix match) | done |
| Framework entry points: WordPress, Laravel, Symfony, Drupal (hooks) | done |
| Framework detection v2 (AST evidence + manifest hints, scored with evidence) | done |
| Composer dependency analysis (json + lock, direct/transitive, required_by) | done |
| Incremental indexing by content hash (parse cache) | done |
| `index_source` job: stages, progress, cancel, failure clean-up, auto-queue after ingestion | done |
| API: index, files, content, classes, functions, function detail, reachability, calls, entry points, inputs, dependencies, search | done |
| Dashboard: Repository Explorer (summary, files, symbols, entry points, inputs, call search), file view, function view with reachability | done |
| Tree-sitter index | deferred (ARCHITECTURE.md D12) |
| Repository discovery (GitHub/GitLab/WordPress.org/Packagist search) | not started; moved to a later milestone |

## Test results (2026-12-16, cloud build container, no GPU)

| Suite | Result |
|---|---|
| Backend `pytest -m "not network"` (PostgreSQL 16, real migrations, real PHP 8.3 + extractor) | **111 passed**, 0 failed. 92% line coverage of `argus/` |
| Network tests: hello-dolly ingest; WordPress Importer 0.9.7 ingest + auto-index | **2 passed**. 246 files, 0 parse errors, 5,471 call sites, 64% resolved to project code or PHP built-ins, framework `wordpress`, in 2.9 s |
| `ruff check`, `ruff format --check`, `mypy --strict argus` | clean |
| Frontend `vitest` (8 tests), `tsc -b`, `oxlint`, `vite build` | all pass |
| Live run (native uvicorn + Celery + Redis + Postgres + Vite): ingest WordPress Importer through the API, Celery chains indexing on the `indexing` queue | succeeded; Explorer pages checked with Playwright screenshots |
| Scale run: WordPress core 6.7.1 | 1,644 files, 0 parse errors, 11,068 functions/methods, 111,451 call sites (71% resolved to project code, 24% PHP built-ins, 3% unresolved), 1,654 entry points, 39 s, 122 MB peak RSS; re-index from cache 26 s |
| Docker Compose run (postgres, redis, migrate, api, worker as uid 10001) | ingest + auto-index of the fixture corpus succeeded; the "must never run" file was not created |

### How the Docker verification differed from production (be aware)

The sandbox still can't reach Debian apt mirrors, so the production `backend/Dockerfile`
(python:3.12-slim + `apt-get install git php-cli`) was **not built here**. The compose run used a
sandbox-only image: same `composer:2` stage for the extractor, `python:3.12-bookworm` base with
the PHP 8.3 binary copied from `php:8.3-cli-bookworm`. The first build on the server confirms
the slim image (Debian's `php-cli` includes the tokenizer extension the parser needs).

## Known issues / limitations

- No API authentication. Bind to localhost only (the default).
- Call graph is syntactic: no data flow yet (M3 taint analysis). Method calls on receivers of
  unknown type are linked only when the method name is unique (confidence 0.4) and never when
  ambiguous. Property types (`$this->repo->save()`) aren't inferred yet.
- WordPress dynamic hook names (`'wp_ajax_' . $action`) are recorded with no name; core's
  `admin-ajax.php` dispatch is not modelled.
- Laravel route groups/middleware and Symfony YAML/XML routes and Drupal `*.routing.yml` aren't
  parsed yet; Magento has detection only.
- Files over 2 MB are listed but not parsed (configurable).
- Index rows are rebuilt per version (parse results are cached). Very large monorepos
  (>60k PHP files) are refused by default (`ARGUS_INDEX_MAX_FILES`).
- No GPU code exists yet, and nothing GPU-related has been measured.

## Next tasks (Milestone 3: static analysis)

1. Source/sink/sanitizer model files (WordPress first: `$_GET`/`$_POST`, `$wpdb->query`,
   `echo`, `unserialize`, `include`…, `esc_*`, `sanitize_*`, `prepare`), with positive and
   negative test cases.
2. Interprocedural taint propagation over `call_graph_edges` (+ argument summaries) → `taint_paths`.
3. Adapters for Semgrep, Psalm (taint mode) and PHPStan: sandboxed runs, normalised findings,
   original evidence, tool versions, dedup → `static_findings`, `vulnerability_candidates` (state
   `OBSERVATION`/`CANDIDATE` only).
4. Security controls: capability checks, nonces (not treated as authorization), REST
   permission callbacks → `security_controls`.
5. Findings pages in the dashboard.

## Architectural decisions

See docs/ARCHITECTURE.md §5 (D1–D15).
