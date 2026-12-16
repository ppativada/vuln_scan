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
| `indexing/` | PHP extractor client, parse cache, file discovery, symbol table and resolver, framework models, Composer analysis, the indexing pipeline (M2) |
| `worker/` | Celery app + tasks (thin wrappers around pipelines) |
| `api/` | FastAPI app, routers, dependencies (incl. the swappable job dispatcher) |

Later milestones add sibling packages: `graph/`, `analyzers/`,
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

## 4b. Source indexing (Milestone 2)

```
snapshot ──discover──► PHP files (+SHA-256) ──cache miss──► php argus-extract.php (nikic/php-parser)
                                   │                                  │ JSON per file
                                   └─────── cache hit ◄── index-cache/<extractor>/<sha256>.json.gz
pass 1: files, classes, functions ──► Postgres   +  in-memory symbol table (declarations only)
pass 2: per file, resolve calls / callbacks / includes / registrations against the symbol table ──► Postgres
then:   framework detection (AST evidence + manifest hint), composer.json/lock ──► Postgres
```

Stages: `prepare`, `discover_files`, `parse`, `store_symbols`, `resolve_relationships`,
`detect_frameworks`, `analyze_composer`, `finalize`. Each is visible live on the job page.
A failed or cancelled run deletes its partial rows and marks the index `failed`; a failure in
`prepare` (e.g. PHP missing) leaves a previous good index untouched.

Questions the index answers through the API (spec, Module 2):

| Question | Endpoint |
|---|---|
| Where is this function defined? | `GET /repository-versions/{v}/search?q=`, `/functions?q=` |
| Which functions call it? | `GET /source-functions/{id}` (`callers`), `/reachability?direction=callers` |
| Which routes invoke it? | `/reachability?direction=callers` → `entry_points` (hooks, AJAX, REST, routes whose callback reaches it) |
| Where does its data originate? | `globals` on the function, `GET /repository-versions/{v}/inputs` (superglobal reads) |
| What processes its arguments? / Does it reach a sensitive operation? | `/reachability?direction=callees` lists reachable project functions and the built-in/external calls at the leaves (e.g. `unserialize`) |
| What security checks are applied along the path? | registrations carry `permission_callback`, capability, nonce-related hooks as written; real control modelling is M3 |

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
| D10 | nikic/PHP-Parser in a PHP subprocess, not a Python PHP parser | It is the reference PHP parser (exact name resolution, error recovery, PHP 8.4 syntax). Python talks to it over JSON lines in batches; cost is one PHP process per 200 files |
| D11 | Parse inside the worker container (separate process with limits), not a separate sandbox | Parsing never executes repository code, so the M5 execution sandbox isn't needed for it. Risk is limited to parser bugs (memory/time), contained by memory limit, per-batch timeout and file-by-file retry. Revisit if a parser vulnerability appears |
| D12 | Tree-sitter deferred | The spec lists it for fast structural search. PHP-Parser already gives exact, resolved structure at ~40 files/s on few cores, so tree-sitter would be a second parser to keep consistent. Reconsider for M3 pattern search if Semgrep isn't enough |
| D13 | Incremental = content-addressed parse cache + per-version row rebuild | Parsing is the expensive part and is reused across commits by file SHA-256; DB rows are rewritten per version so each version's index is complete and independent (simple deletes, no cross-version references) |
| D14 | Call graph stores *every* call site, including unresolved ones, with `target`, `resolution` and `confidence` | Unresolved calls (`$wpdb->query`, dynamic calls) are often what matters for security; hiding them would hide evidence. Nothing is linked by guesswork above 0.4 confidence |
| D15 | Framework knowledge as code (`indexing/frameworks.py`), not config files | Small, testable models for WordPress, Laravel, Symfony, Drupal. M3's source/sink/sanitizer models will be data-driven rule files |

## 6. Implementation plan

| Milestone | Scope | Acceptance |
|---|---|---|
| **M1 Foundation** ✅ | structure, compose, FastAPI, Postgres, Redis, Celery, dashboard, ingestion | register a public PHP repo, ingest a specific commit, monitor the job |
| **M2 PHP intelligence** ✅ | nikic/PHP-Parser extractor, source index tables, call graph with confidence, includes, inputs, framework entry points and detection, Composer deps, content-hash incremental indexing, Repository Explorer (tree-sitter deferred, D12) | parse a repo into a searchable structured representation |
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
