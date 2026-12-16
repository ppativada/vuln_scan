# Development

## Prerequisites

Python 3.12, Node 22, git, PHP ≥ 8.1 CLI with the `tokenizer` extension, Composer 2, and a
PostgreSQL 16 + Redis 7 you can reach (natively or with `docker compose up -d postgres redis`,
after adding port mappings).

## Backend

```bash
cd backend
python3.12 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
(cd php-indexer && composer install --no-dev)   # nikic/php-parser, pinned by composer.lock
export ARGUS_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5432/argus
export ARGUS_STORAGE_ROOT=./data
alembic upgrade head
uvicorn argus.api.main:app --reload --port 8000
celery -A argus.worker.celery_app worker -Q ingestion,indexing -c 2 --loglevel INFO   # second shell
```

### Tests

The suite needs a **real PostgreSQL** database that it may wipe (it drops and recreates the
`public` schema, then applies the Alembic migrations):

```bash
createdb argus_test
export ARGUS_TEST_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5432/argus_test
pytest                       # everything (two tests need github.com)
pytest -m "not network"      # offline
ruff check . && ruff format --check . && mypy argus
```

Ingestion tests use a local git fixture repository. Indexing tests use the PHP corpus in
`tests/fixtures/php_corpus` (WordPress plugin, Laravel routes, Symfony controller, class
hierarchy with a trait, a file with a syntax error, vendored code, Composer files) and run the
real PHP extractor. They assert negative cases too: dynamic calls, ambiguous method names and
unknown receivers must not be linked. Local sources are allowed **only**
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

API types live in `src/api/types.ts` and mirror `backend/argus/schemas/api.py` and
`backend/argus/schemas/source.py`.

## PHP extractor

`backend/php-indexer/bin/argus-extract.php` reads `{"path","rel"}` JSON lines on stdin and
prints one JSON document per file (namespaces, imports, classes, functions, calls with
summarised literal arguments, includes, superglobal/global uses, attributes). Run it by hand:

```bash
echo '{"path":"/abs/file.php","rel":"file.php"}' | php backend/php-indexer/bin/argus-extract.php | jq .
php backend/php-indexer/bin/argus-extract.php --info | jq 'del(.internal_functions)'
```

Bump `EXTRACTOR_VERSION` whenever its output changes: the content cache is keyed by it, so
old cached results are not reused.

## Conventions

* Type hints everywhere. `mypy --strict` passes on `argus/`.
* Structured JSON logs (`argus.core.logging`). Pass context through `extra={...}`.
* Expected failures raise `JobError` subclasses (`IngestionError`, `ExtractorUnavailable`, …)
  and become a user-readable job error.
  Unexpected ones are logged with a traceback and shown as "Internal error".
* Never execute repository content. Never add placeholder or sample data to dashboard views.
