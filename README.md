# OAS: Online Assessment System

Multi-tenant online MCQ exams for up to 7,000 concurrent candidates, delivered as an
offline-capable PWA. The build spec is [docs/PLAN.md](docs/PLAN.md), the rules for contributors
(human or AI) are in [CLAUDE.md](CLAUDE.md), and the decisions are in [docs/adr](docs/adr).

**Status:** phase 1 (foundation). The identity module is complete: tenants, users, roles,
JWT/JWKS and consents. exam-api, workers and the content module arrive in phase 2.

## Prerequisites
- Docker with Compose v2
- Python 3.13 (`brew install python@3.13` on macOS), for `make test` / `make lint`
- Node.js 24 LTS, for the frontend and Playwright

## Everyday commands
| Command | What it does |
| --- | --- |
| `make up` | Builds and starts Postgres 18, Valkey, SeaweedFS, migrations, core-api and the frontend, then waits until all are healthy. The app is at http://localhost:8080 |
| `make seed` | Creates the demo tenant `demo` with `admin@demo.test` / `demo-admin-password` (idempotent) |
| `make test` | Backend unit and integration tests against real Postgres and Valkey (testcontainers) |
| `make lint` | black --check, flake8, mypy (strict), eslint, tsc, prettier --check |
| `make e2e` | Playwright on desktop and mobile Chromium against the running stack |
| `make migrate` | Alembic upgrade for every module schema |
| `make down` / `make clean` | Stop the stack / stop it and delete its volumes |
| `make lock` | Re-resolve the hashed Python lock files |

## Layout
```
libs/oas_common/      settings, logging (PII redaction), DB + RLS, JWT/JWKS auth, outbox, errors, rate limiting
services/core_api/    FastAPI app; app/modules/identity/{api,models,schemas,services}.py; alembic/<module>/
frontend/             React 19.2 PWA (Vite, React Router, TanStack Query, Zustand, React Aria, Tailwind 4, i18n en/or)
e2e/                  Playwright
deploy/compose/       Docker Compose stack (dev and small self-hosted installs)
docs/                 PLAN.md and ADRs
```

## Identity API (core-api, `/api/identity/v1`)
`POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /me`, `GET /tenant`,
`GET /roles`, `POST|GET /users`, `GET /users/{id}`, `PUT /users/{id}/roles`,
`GET|POST /me/consents`, `POST /me/consents/{purpose}/withdraw`, and `GET /.well-known/jwks.json`.
In dev, the OpenAPI docs are at http://localhost:8000/docs.

To create a tenant on a real install:
```
docker compose -f deploy/compose/compose.yaml exec core-api \
  python -m app.cli create-tenant --slug acme --name "Acme School" \
  --admin-email head@acme.example --admin-name "Head Teacher"
```
