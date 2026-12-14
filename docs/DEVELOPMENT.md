# Development

## Prerequisites

Python 3.12, Node 22, git, and a PostgreSQL 16 + Redis 7 you can reach (natively or with
`docker compose up -d postgres redis`, after adding port mappings).

## Backend

```bash
cd backend
python3.12 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
export ARGUS_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5432/argus
export ARGUS_STORAGE_ROOT=./data
alembic upgrade head
uvicorn argus.api.main:app --reload --port 8000
celery -A argus.worker.celery_app worker -Q ingestion -c 2 --loglevel INFO   # second shell
```

### Tests

The suite needs a **real PostgreSQL** database that it may wipe (it drops and recreates the
`public` schema, then applies the Alembic migrations):

```bash
createdb argus_test
export ARGUS_TEST_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5432/argus_test
pytest                       # everything (one test needs github.com)
pytest -m "not network"      # offline
ruff check . && ruff format --check . && mypy argus
```

Ingestion tests use a local git fixture repository. Local sources are allowed **only**
because the test config sets `ARGUS_GIT_ALLOW_LOCAL_SOURCES=true`.

### Changing the schema

Edit models in `argus/models/`, then `alembic revision --autogenerate -m "..."`, review the
generated file, and run the tests (`test_models_match_migrations` catches drift).

## Frontend

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173, proxies /api to ARGUS_API_URL (default :8000)
npm test           # vitest
npm run typecheck && npm run lint && npm run build
```

API types live in `src/api/types.ts` and mirror `backend/argus/schemas/api.py`.

## Conventions

* Type hints everywhere. `mypy --strict` passes on `argus/`.
* Structured JSON logs (`argus.core.logging`). Pass context through `extra={...}`.
* Expected failures raise `IngestionError` subclasses and become a user-readable job error.
  Unexpected ones are logged with a traceback and shown as "Internal error".
* Never execute repository content. Never add placeholder or sample data to dashboard views.
