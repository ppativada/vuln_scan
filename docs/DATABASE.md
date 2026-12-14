# Database

PostgreSQL 16. The schema is managed only through Alembic (`backend/migrations`). The
test-suite fails if the models and migrations drift (`tests/test_migrations.py`).

## Milestone 1 tables

| Table | Purpose | Key constraints |
|---|---|---|
| `projects` | research projects | unique `name`, unique `slug` |
| `repositories` | registered sources | unique (`project_id`, `canonical_url`), FK → projects (cascade) |
| `repository_versions` | immutable snapshot at one commit. **The anchor every later artifact references** | unique (`repository_id`, `commit_sha`), CHECK `commit_sha ~ '^[0-9a-f]{40}$'` |
| `analysis_jobs` | background jobs and their status/progress/result | CHECK progress 0–100, indexes on status / project / repository |
| `analysis_stages` | ordered per-job stages with status, message, details | unique (`job_id`, `name`), unique (`job_id`, `position`) |

Enums are native Postgres enums storing lower-case values (`job_status`, `stage_status`,
`ref_type`, `version_status`, `job_type`, `source_type`). Primary keys are UUIDs. All
timestamps are `timestamptz`.

Constraint names follow a fixed convention (`pk_`, `fk_`, `uq_`, `ck_`, `ix_`) so migrations stay
deterministic.

## Planned (later milestones)

`source_files`, `source_functions`, `call_graph_edges` (M2) · `security_sources`, `security_sinks`,
`security_controls`, `taint_paths`, `static_findings` (M3) · `model_runs`, `agent_runs` (M4) ·
`validation_runs`, `test_artifacts` (M5) · `cve_records`, `advisories`, `patch_records` (M6) ·
`vulnerability_candidates`, `vulnerability_evidence`, `research_reports`, `disclosure_records`
(M3–M7). All of these will FK to `repository_versions`.

## Commands

```bash
cd backend
alembic upgrade head          # apply
alembic downgrade -1          # roll back one
alembic revision --autogenerate -m "..."   # after changing models; review the file
alembic check                 # fails if models and migrations differ
```
