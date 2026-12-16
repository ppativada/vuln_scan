# Changelog

## 0.2.0 (2026-12-16): Milestone 2, PHP intelligence

### Added
- PHP extractor (`backend/php-indexer`): nikic/php-parser 5.10, parse-only, JSON-lines protocol,
  error-recovering (files with syntax errors are indexed as `partial`).
- `index_source` job (Celery queue `indexing`) with 8 stages, live progress and cancellation;
  queued automatically after a successful ingestion (`index: false` in the ingest request, or
  `ARGUS_INDEX_AFTER_INGEST=false`, opts out).
- Content-addressed parse cache: unchanged files are never re-parsed across commits.
- Tables (migration `0002`): `source_indexes`, `source_files`, `source_classes`,
  `source_functions`, `call_graph_edges`, `source_includes`, `source_global_uses`,
  `framework_registrations`, `composer_dependencies`.
- Call resolution with PHP namespace fallback, imports/aliases, class hierarchy and traits,
  `$this`/`self`/`static`/`parent`, local type inference, callbacks passed to built-ins
  (`array_map`, `call_user_func`, …), and explicit confidence for every inferred edge.
- Framework entry points: WordPress (actions, filters, AJAX incl. `nopriv`, admin-post, REST
  routes with `permission_callback`, shortcodes, admin pages with capability, lifecycle hooks,
  plugin-boilerplate loader), Laravel routes, Symfony route attributes and annotations, Drupal
  hook implementations. Framework detection v2 from AST evidence + manifest hints.
- Composer dependency analysis (composer.json + composer.lock).
- API: index status, files, file content, classes, functions, function detail, reachability
  (callees/callers + reaching entry points), call-site search, entry points, inputs,
  dependencies, search, list of indexes.
- Dashboard: Repository Explorer (summary, files, functions & classes, entry points, inputs,
  call search), file view with source, function view with callers/callees/reachability; index
  status and Build/Rebuild index on repository versions; "Indexed versions" on Overview.

### Changed
- Shared `StagedJobRunner` for ingestion and indexing; `JobError` base exception.
- Backend image adds `php-cli` and a `composer:2` build stage.
- "System Settings" moved to Milestone 3 in the navigation (not built yet).

## 0.1.0 (2026-12-14): Milestone 1, Foundation

### Added
- Backend package `argus`: FastAPI API (`/api/v1`), SQLAlchemy 2 models, Alembic migration
  `0001`, Celery worker with an `ingestion` queue, JSON structured logging.
- Tables: `projects`, `repositories`, `repository_versions`, `analysis_jobs`, `analysis_stages`.
- Repository ingestion pipeline (validate → resolve ref → shallow fetch → snapshot →
  metadata → finalize) with per-stage progress, cancellation, failure reporting, and reuse of
  already-ingested commits.
- Metadata: language stats, composer.json (name, type, license, PHP constraint, requires),
  license detection, WordPress/Laravel/Symfony/Drupal/Magento framework hints with evidence.
- Security hardening for untrusted repositories (see SECURITY.md).
- React + TypeScript + Mantine dashboard: Overview, Projects, Project (register + ingest),
  Repository (versions), Analysis Jobs, Job detail (live stages, stop). Future pages are marked
  with their milestone.
- Docker Compose stack: postgres, redis, migrate, api, worker, dashboard, with health checks
  and persistent volumes.
- `scripts/env_check.py`, `scripts/backup.sh`, and the documentation set.
