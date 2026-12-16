# Deployment (single Ubuntu server, 4 × RTX 4090)

Milestones 1–2 do not use the GPUs. These steps run the current stack. GPU services arrive
with Milestone 4.

1. Install Docker Engine + Compose plugin. For later milestones also install the NVIDIA
   driver and the NVIDIA Container Toolkit.
2. Assess the host: `python3 scripts/env_check.py` (records GPUs, VRAM, CPU, RAM, disk, Docker).
3. Configure: `cp .env.example .env`, set `POSTGRES_PASSWORD`, review
   `ARGUS_GIT_ALLOWED_HOSTS` and the size/timeout limits.
4. Start: `docker compose up -d --build`. The `migrate` service applies Alembic
   migrations before `api` and `worker` start.
5. Check: `docker compose ps` (all healthy), `curl localhost:8000/api/v1/health`.
6. Dashboard: `http://localhost:8080`. Ports are bound to 127.0.0.1 only. Use an SSH tunnel or
   a reverse proxy with authentication if you need remote access. **The API has no
   authentication yet**, so do not expose it to a network.

## Data

| Volume | Contents |
|---|---|
| `pgdata` | PostgreSQL |
| `redisdata` | Redis AOF (queue state) |
| `argus-data` | `git/` bare caches, `snapshots/<repo>/<commit>/` exported trees, `index-cache/<extractor>/` gzipped parse results keyed by file SHA-256 (safe to delete; it only makes re-indexing faster) |

Backups: `scripts/backup.sh [dir]` writes a `pg_dump` (custom format) and a tarball of
`argus-data`. Restore with `pg_restore -d argus --clean` and by extracting the tarball into the
volume.

## Upgrades

`git pull && docker compose up -d --build`. Migrations run automatically through `migrate`.

Upgrading from 0.1 (Milestone 1) to 0.2: the backend image now also contains PHP CLI and the
extractor (built in a `composer:2` stage), migration `0002` adds the source-index tables, and
the worker listens on the `ingestion` and `indexing` queues. Versions ingested before the
upgrade are not indexed automatically: open each repository page and click **Build index**,
or `POST /api/v1/repository-versions/{id}/index`.

Indexing cost, measured in the cloud build container (no GPU, few CPU cores): WordPress
core 6.7.1, 1,644 PHP files and 111k call sites, indexed in 39 s with a 122 MB Python
process; re-indexing the same files took 26 s because parsing came from the cache. Expect
the server to be faster. Tune `ARGUS_INDEX_*` in `.env` for very large repositories.

## Behind a TLS-intercepting proxy

Set `EXTRA_CA_CERT` in `.env` to the PEM text of the proxy CA so image builds trust it.
