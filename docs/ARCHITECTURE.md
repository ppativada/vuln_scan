# Argus architecture

## 1. Goals that shape the design

* **Evidence first.** Every research artifact links back to an immutable `repository_version`
  (repository + exact commit), so any later finding can be traced to the exact code.
* **Deterministic analysis before AI.** LLM agents (M4) only consume structured evidence
  produced by parsers, the security graph and static analyzers. They never see whole repositories.
* **Untrusted code is never executed on the host.** Ingestion only reads files. Execution happens
  only in disposable, network-isolated sandboxes (M5).
* **One host, four GPUs.** The target is a single Ubuntu rack server with 4 × RTX 4090. The
  GPUs are scheduled as four separate 24 GB devices on the same node, not one 96 GB pool.

## 2. Service layout (Docker Compose, single host)

```
                 ┌────────────┐      ┌──────────────┐
 browser ───────▶│ dashboard  │─/api▶│   api        │──┐  FastAPI (sync SQLAlchemy)
                 │ nginx+React│      │  (uvicorn)   │  │
                 └────────────┘      └──────┬───────┘  │
                                            │ enqueue  │ SQL
                                      ┌─────▼─────┐    │
                                      │  redis    │    │   broker + result backend
                                      └─────┬─────┘    │
                                            │          │
                                      ┌─────▼─────┐  ┌─▼────────┐
                                      │ worker    │─▶│ postgres │
                                      │ (celery)  │  └──────────┘
                                      └─────┬─────┘
                                            │ git (https only, read-only)
                                      ┌─────▼─────────────────┐
                                      │ /data volume          │
                                      │  git/<repo>.git       │  shallow, bare object cache
                                      │  snapshots/<repo>/<sha>│ immutable exported trees
                                      └───────────────────────┘

 Later: qdrant (M2/M6) · inference-gpu{0..3} + model-router (M4) · sandbox-runner (M5)
        · prometheus + grafana (monitoring)
```

## 3. Backend code layout (`backend/argus`)

| Package | Responsibility |
|---|---|
| `core/` | settings (env-driven), JSON logging |
| `db/` | declarative base (naming convention), engine/session |
| `models/` | ORM tables + enums |
| `schemas/` | Pydantic API contracts |
| `services/` | DB operations shared by API and worker (projects, repositories, jobs) |
| `ingestion/` | URL/ref policy, hardened git client, metadata collection, the pipeline |
| `worker/` | Celery app + tasks (thin wrappers around pipelines) |
| `api/` | FastAPI app, routers, dependencies (incl. the swappable job dispatcher) |

Later milestones add sibling packages: `php/` (parsing, indexing), `graph/`, `analyzers/`,
`ai/` (router, agents), `sandbox/`, `intel/`, `reporting/`.

## 4. Ingestion pipeline (Milestone 1)

Stages, each persisted in `analysis_stages` so progress is visible live:

1. `validate_source`: re-applies the source policy at run time.
2. `resolve_ref`: `git ls-remote` maps tag/branch/HEAD to a commit. A full SHA is taken as given.
3. `fetch`: shallow fetch of exactly that commit into a per-repository bare cache.
   Skipped if the cache already has it. Size limit enforced.
4. `export_snapshot`: checkout into a temp dir, then an atomic rename to
   `snapshots/<repo>/<sha>`. Symlinks become plain files.
5. `collect_metadata`: file and language stats, composer.json, license, PHP constraint, and
   framework hints (each with recorded evidence).
6. `finalize`: upserts `repository_versions` and refreshes the repository summary.

If the same commit was already ingested and its snapshot exists, stages 3–5 are marked
`skipped` and the existing version is reused. Unchanged repositories are never re-downloaded.
Cancellation is checked at every stage boundary.

## 5. Decisions

| # | Decision | Why / trade-off |
|---|---|---|
| D1 | PostgreSQL for all relational data and (later) graph records | Spec requirement. The graph layer will sit behind an interface so a graph DB can be added later |
| D2 | Celery + Redis for jobs; job state lives in **Postgres**, not the Celery result backend | The dashboard needs durable, queryable history and per-stage detail. Celery is only the transport |
| D3 | Sync SQLAlchemy in both API and worker | One data-access path. FastAPI runs sync endpoints in a threadpool, which is plenty for a single-user research tool. Revisit if the API becomes I/O-heavy (SSE, LLM streaming) |
| D4 | Polling (1–3 s) for live progress in the dashboard | Simple and robust. SSE/WebSocket can be added when M4 introduces streaming agent output |
| D5 | Ingest by shallow fetch of one commit + exported snapshot | Exact reproducibility, minimal bandwidth, immutable inputs for later analysis |
| D6 | Abbreviated SHAs are rejected | Ambiguous, and they can't be fetched by SHA from remotes. Users give the full 40-char SHA, a tag, or a branch |
| D7 | Source allow-list (https + known public forges) | Prevents SSRF, local-file reads and command-running git transports (`ext::`) |
| D8 | Framework detection in M1 is a *hint* with evidence | Real framework modelling needs the AST (M2) |
| D9 | Mantine component library for the dashboard | Mature, accessible, no CSS framework lock-in |

## 6. Implementation plan

| Milestone | Scope | Acceptance |
|---|---|---|
| **M1 Foundation** ✅ | structure, compose, FastAPI, Postgres, Redis, Celery, dashboard, ingestion | register a public PHP repo, ingest a specific commit, monitor the job |
| M2 PHP intelligence | nikic/PHP-Parser runner (in a container, PHP CLI), tree-sitter index, `source_files`, `source_functions`, `call_graph_edges`, framework detection, Composer deps, content-hash incremental indexing, Repository Explorer page | parse a repo into a searchable structured representation |
| M3 Static analysis | adapters for Semgrep, Psalm (taint), PHPStan + custom rules, with normalisation, evidence, tool versions, dedup, and the source/sink/sanitizer model | multiple tools → normalised traceable findings |
| M4 Local AI | GPU discovery (NVML), per-GPU inference services (vLLM), router, typed agent contracts, model_runs/agent_runs, benchmark tool, GPU and model pages | candidates investigated by local models with saved evidence |
| M5 Dynamic analysis | sandbox runner (no network, resource limits), PHP version detection, Composer install, DB provisioning, PHPUnit and Xdebug coverage | controlled tests with reproducible evidence |
| M6 Research intelligence | OSV/GHSA/NVD/CWE import, patch diffing, fingerprints, Qdrant similarity, novelty and dedup | candidate classified as known / duplicate / distinct |
| M7 Disclosure | reports, CWE mapping, evidence packages, CVE prep, approval-gated workflow | validated finding → disclosure package |

### GPU plan for the single 4×4090 server (M4, to be verified on the hardware)

* One inference process per GPU by default (`CUDA_VISIBLE_DEVICES=N`), each its own compose service,
  so a crash or OOM on one GPU does not take down the others.
* Optional 2-GPU tensor-parallel group (e.g. GPUs 0+1) for a model that does not fit in 24 GB.
  RTX 4090 has no NVLink, so TP traffic goes over PCIe. This has to be benchmarked before it's
  adopted.
* The router reads live VRAM and utilisation through NVML and routes by task class
  (summary / investigation / adversarial review / embedding). Nothing is hardcoded. GPU count
  and placement come from env config plus runtime detection.
