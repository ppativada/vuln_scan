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

## Milestone 2 tables (source index)

Every table has `repository_version_id` (FK → `repository_versions`, cascade), so the index is
traceable to one exact commit and is removed with it. Rebuilding an index deletes the
version's rows and writes them again.

| Table | Purpose | Notes |
|---|---|---|
| `source_indexes` | one row per version: status (`running`/`ready`/`failed`), parser/extractor/PHP versions, statistics, framework detection | unique `repository_version_id`; `job_id` → the job that built it |
| `source_files` | each PHP file: path, SHA-256, size, lines, vendor/test flags, `parse_status` (`ok`/`partial`/`error`/`skipped`), parse errors, namespaces, imports | unique (`repository_version_id`, `path`), index on `sha256` |
| `source_classes` | classes, interfaces, traits, enums: FQN, extends/implements/traits, flags, lines, attributes, doc annotations, properties | functional index on (`version`, `lower(fqn)`) and `lower(name)` (PHP class names are case-insensitive) |
| `source_functions` | functions, methods, closures, arrow functions: FQN, class, enclosing function, params, return type, lines, metrics (branches, loops, returns…), `superglobal_reads` | closures are named `{closure}@path:line` |
| `call_graph_edges` | every call site: caller (NULL = file scope), callee name/class/FQN, `callee_function_id` when resolved inside the repo, `target` (`project`/`internal`/`external`/`unknown`), `resolution`, `confidence`, receiver, literal argument summary | CHECK confidence 0–1; index on (`version`, `lower(callee_name)`) |
| `source_includes` | include/require sites: template (`{DIR}/inc/a.php`), resolved file, resolution, confidence | |
| `source_global_uses` | superglobal reads (`$_GET['id']`) and `global $x` statements, with the enclosing function | |
| `framework_registrations` | framework entry points: WordPress action/filter/ajax/ajax_nopriv/admin_post/rest_route/shortcode/admin_page/lifecycle hooks, Laravel routes, Symfony routes, Drupal hooks; callback as written + resolved function; security-relevant arguments as written (`permission_callback`, capability, priority) in `details` | CHECK confidence 0–1 |
| `composer_dependencies` | composer.json constraints joined with composer.lock versions/references, direct/transitive, dev, platform, `required_by` | unique (`version`, `name`) |

### Confidence of inferred relationships

Call targets, include targets and callbacks are *inferred*. Each row says how
(`resolution`) and how sure the resolver is (`confidence`):

| Confidence | Meaning | Example resolutions |
|---|---|---|
| 1.0 | determined by PHP's name-resolution rules | `exact`, `namespace_fallback`, `internal`, `self::`/`Foo::` on the declaring class |
| 0.9 | found in the class hierarchy, or `$this`/`static::` (a subclass override could win at runtime) | `class_hierarchy`, `trait` |
| 0.8 | receiver type inferred inside the function (`$x = new Foo`, typed parameter) | `local_type` |
| 0.4 | receiver unknown, but exactly one method of that name exists in the repo | `unique_method_name` |
| 0.0 | not linked | `dynamic`, `ambiguous` (with `candidate_count`), `unknown_receiver`, `not_in_repository`, `inherited_external` |

A call graph edge is a syntactic relationship, never a confirmed data flow. Taint paths come
in Milestone 3 (`taint_paths`) and will cite these edges as evidence.

## Planned (later milestones)

`security_sources`, `security_sinks`,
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
