#!/usr/bin/env bash
# Back up the Argus PostgreSQL database and the repository-snapshot volume.
# Usage: scripts/backup.sh [backup-dir]   (run from the repository root, stack running)
set -euo pipefail
DEST="${1:-./backups}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$DEST"
# shellcheck disable=SC1091
source .env
docker compose exec -T postgres pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom \
  > "$DEST/argus-db-$STAMP.dump"
docker compose run --rm --no-deps -T --entrypoint tar worker -C /data -czf - . \
  > "$DEST/argus-data-$STAMP.tar.gz"
echo "Wrote $DEST/argus-db-$STAMP.dump and $DEST/argus-data-$STAMP.tar.gz"
