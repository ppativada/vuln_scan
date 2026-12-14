# Deployment (single Ubuntu server, 4 × RTX 4090)

Milestone 1 does not use the GPUs. These steps run the current stack. GPU services arrive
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
| `argus-data` | `git/` bare caches and `snapshots/<repo>/<commit>/` exported trees |

Backups: `scripts/backup.sh [dir]` writes a `pg_dump` (custom format) and a tarball of
`argus-data`. Restore with `pg_restore -d argus --clean` and by extracting the tarball into the
volume.

## Upgrades

`git pull && docker compose up -d --build`. Migrations run automatically through `migrate`.

## Behind a TLS-intercepting proxy

Set `EXTRA_CA_CERT` in `.env` to the PEM text of the proxy CA so image builds trust it.
