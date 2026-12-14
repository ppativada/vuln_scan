# Changelog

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
