# Implementation status

_Last updated: 2026-12-14. Milestone 1 complete. Milestone 2 not started._

## Milestone 1: Foundation ✅

Acceptance criterion: *a user can register a public PHP repository, ingest a specific commit
and monitor the ingestion job.* **Met and verified** (details below).

| Component | Status |
|---|---|
| Project structure, config, JSON logging | done |
| PostgreSQL models + Alembic migration 0001 (upgrade/downgrade tested) | done |
| FastAPI: projects, repositories, versions, ingest, jobs (list/get/cancel), health, stats, OpenAPI | done |
| Celery worker + Redis broker, durable job/stage state in Postgres | done |
| Ingestion: allow-listed https sources, commit/tag/branch/HEAD, shallow fetch, snapshot, metadata, dedup, cancel, limits | done |
| React/TypeScript/Mantine dashboard: Overview, Projects, Project, Repository, Jobs, Job detail | done |
| Docker Compose (postgres, redis, migrate, api, worker, dashboard) with health checks | done |
| Docs, `.env.example`, backup script, environment check script | done |

## Test results (2026-12-14, cloud build container)

| Suite | Result |
|---|---|
| Backend `pytest` (PostgreSQL 16, real migrations) | **79 passed**, 0 failed. 92% line coverage of `argus/` (Celery wrapper modules are covered by the live runs below, not by pytest) |
| Including network test: real GitHub repo `WordPress/hello-dolly` @ `5a6f8b3c…cdb6` | passed |
| `ruff check`, `ruff format --check`, `mypy --strict argus` | clean |
| Frontend `vitest` (4 tests), `tsc -b`, `oxlint`, `vite build` | all pass |
| Live run (native uvicorn + Celery + Redis + Postgres): `WordPress/wordpress-importer` @ tags `0.9.7` and `0.9.6` | succeeded: 356 files / 246 PHP, wordpress-plugin, GPL-2.0-or-later, PHP >=7.2 |
| Live run: unknown tag | failed cleanly at `resolve_ref` with a readable error |
| Docker Compose run (all 6 services healthy, backend as uid 10001): ingest `hello-dolly` @ pinned commit through the dashboard's nginx → API → Celery | succeeded |

### How the Docker verification differed from production (be aware)

The sandbox can't reach Debian apt mirrors, so the **production `backend/Dockerfile`
(python:3.12-slim + `apt-get install git`) was not built here**. The stack was verified with an
equivalent sandbox-only Dockerfile based on `python:3.12` (which already contains git). Every
other step was identical. The worker reached GitHub through a sandbox-only proxy relay. The
first build on the target server confirms the slim image.

## Known issues / limitations

- No API authentication. Bind to localhost only (the default).
- Framework detection is heuristic (manifests and headers) until the M2 AST work.
- Abbreviated commit SHAs are rejected by design. Use 40-char SHAs, tags, or branches.
- No GitHub/GitLab API metadata yet (stars, topics, releases list) and no discovery/search
  crawler. Ingestion is from a given URL only (discovery is part of Module 1, scheduled with M2).
- No global disk quota across repositories.
- Progress updates by polling (1–3 s), not push.
- No GPU code exists yet, and nothing GPU-related has been measured (no GPU in the build environment).

## Next tasks (Milestone 2: PHP intelligence)

1. Add a PHP analysis container (PHP CLI + nikic/PHP-Parser) run with no network and resource
   limits. It emits JSON ASTs and symbol tables for a snapshot.
2. Tables `source_files` (content hash), `source_functions`, `call_graph_edges`, plus
   classes/namespaces/includes/superglobal uses, all FK'd to `repository_versions`.
3. Tree-sitter PHP indexer for fast structural search. Incremental by content hash.
4. Framework detection v2 (WordPress hooks/AJAX/REST registrations, Laravel routes, Symfony
   controllers) and Composer lockfile dependency graph.
5. Repository Explorer page (files, symbols, callers/callees) and a `parse` job type.
6. Repository discovery (GitHub/GitLab/WordPress.org/Packagist) with rate limiting.

## Architectural decisions

See docs/ARCHITECTURE.md §5 (D1–D9).
