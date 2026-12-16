# Project Argus

A locally hosted, AI-assisted research platform for finding and responsibly disclosing
security vulnerabilities in **public** PHP software (WordPress plugins/themes, Composer
packages, Laravel/Symfony/Drupal/Magento code).

> Research scope: public source code, intentionally vulnerable test apps, or environments
> you are explicitly authorised to test. Argus never attacks production systems and never
> publishes anything without human approval. See [SECURITY.md](SECURITY.md).

**Current state: Milestone 2 (PHP intelligence).** You can register a public PHP repository,
ingest it at an exact commit/tag/branch, and Argus parses it with nikic/PHP-Parser into a
searchable index: files, classes, functions and methods, a call graph with resolution
confidence, includes, superglobal reads, framework entry points (WordPress hooks/AJAX/REST/
shortcodes/admin pages, Laravel routes, Symfony routes, Drupal hooks), framework detection
and Composer dependencies. Browse it in the **Repository Explorer**. Static analysis, local
AI, sandboxed validation, vulnerability intelligence and disclosure come in Milestones 3–7.
See [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md).

## Quick start (Docker Compose)

```bash
cp .env.example .env          # then set POSTGRES_PASSWORD
docker compose up -d --build
open http://localhost:8080     # dashboard
open http://localhost:8000/docs  # API docs (OpenAPI)
```

Then open **Projects → New project**, register for example
`https://github.com/WordPress/wordpress-importer`, type a tag such as `0.9.7` (or a full
40-character commit SHA) and click **Ingest**. You'll land on the live job page. When
ingestion succeeds an indexing job starts automatically; when it finishes, **Explore code**
on the repository page (or **Repository Explorer** in the menu) opens the index.

Same thing through the API:

```bash
A=http://localhost:8000/api/v1
P=$(curl -s -XPOST $A/projects -H 'content-type: application/json' -d '{"name":"WP plugins"}' | jq -r .id)
R=$(curl -s -XPOST $A/projects/$P/repositories -H 'content-type: application/json' \
      -d '{"url":"https://github.com/WordPress/wordpress-importer"}' | jq -r .id)
J=$(curl -s -XPOST $A/repositories/$R/ingest -H 'content-type: application/json' -d '{"ref":"0.9.7"}' | jq -r .id)
curl -s $A/jobs/$J | jq '{status, progress, stages: [.stages[] | {name, status, message}]}'
V=$(curl -s $A/jobs/$J | jq -r .repository_version_id)
curl -s $A/repository-versions/$V/index | jq '{status, primary_framework, stats}'
curl -s "$A/repository-versions/$V/search?q=WP_Import" | jq '.classes[].fqn'
curl -s "$A/repository-versions/$V/calls?callee=unserialize" | jq '.items[] | {caller_fqn, file_path, line}'
curl -s "$A/repository-versions/$V/entry-points?framework=wordpress" | jq '.items[] | {kind, name, callback}'
```

## Repository layout

```
backend/      FastAPI API, Celery worker, SQLAlchemy models, Alembic migrations, tests
backend/php-indexer/  PHP extractor (nikic/php-parser) run by the worker; parse-only
frontend/     React + TypeScript + Mantine dashboard (Vite), nginx image
scripts/      env_check.py (host/GPU assessment), backup.sh
docs/         architecture & plan, database, deployment, development, AI models, environment
```

## Documentation

* [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): design, decisions, milestone plan
* [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md): local dev, tests, linting
* [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md): running on the GPU server
* [docs/DATABASE.md](docs/DATABASE.md): schema and migrations
* [docs/AI_MODELS.md](docs/AI_MODELS.md): GPU/model plan (Milestone 4)
* [docs/ENVIRONMENT_ASSESSMENT.md](docs/ENVIRONMENT_ASSESSMENT.md)
* [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) · [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md)
