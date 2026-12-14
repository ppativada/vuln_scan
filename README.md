# Project Argus

A locally hosted, AI-assisted research platform for finding and responsibly disclosing
security vulnerabilities in **public** PHP software (WordPress plugins/themes, Composer
packages, Laravel/Symfony/Drupal/Magento code).

> Research scope: public source code, intentionally vulnerable test apps, or environments
> you are explicitly authorised to test. Argus never attacks production systems and never
> publishes anything without human approval. See [SECURITY.md](SECURITY.md).

**Current state: Milestone 1 (Foundation).** You can register a public PHP repository, ingest
it at an exact commit/tag/branch, and watch the ingestion job live. Parsing, static analysis,
local AI, sandboxed validation, vulnerability intelligence and disclosure come in Milestones
2–7. See [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md).

## Quick start (Docker Compose)

```bash
cp .env.example .env          # then set POSTGRES_PASSWORD
docker compose up -d --build
open http://localhost:8080     # dashboard
open http://localhost:8000/docs  # API docs (OpenAPI)
```

Then open **Projects → New project**, register for example
`https://github.com/WordPress/wordpress-importer`, type a tag such as `0.9.7` (or a full
40-character commit SHA) and click **Ingest**. You'll land on the live job page.

Same thing through the API:

```bash
A=http://localhost:8000/api/v1
P=$(curl -s -XPOST $A/projects -H 'content-type: application/json' -d '{"name":"WP plugins"}' | jq -r .id)
R=$(curl -s -XPOST $A/projects/$P/repositories -H 'content-type: application/json' \
      -d '{"url":"https://github.com/WordPress/wordpress-importer"}' | jq -r .id)
J=$(curl -s -XPOST $A/repositories/$R/ingest -H 'content-type: application/json' -d '{"ref":"0.9.7"}' | jq -r .id)
curl -s $A/jobs/$J | jq '{status, progress, stages: [.stages[] | {name, status, message}]}'
```

## Repository layout

```
backend/      FastAPI API, Celery worker, SQLAlchemy models, Alembic migrations, tests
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
