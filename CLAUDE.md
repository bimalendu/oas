# OAS — rules for Claude Code

## Non-negotiables
- Use only the approved stack below. A new dependency needs ≥5 years of public releases, a release in the last 6 months and an OSI-approved licence. Otherwise stop and ask.
- Never use: MinIO, LocalStack, AWS Emulator, Bitnami images/charts, arq, Terraform, ingress-nginx, Radix UI, shadcn/ui, Base UI, Workbox, vite-plugin-pwa, React Compiler, Helm 3, Node.js 20, RustFS, Garage, CloudNativePG, uv, ruff.
- No AWS-only APIs in application code. Config comes from env vars (pydantic-settings). Reach object storage with boto3 and an endpoint override, so S3, SeaweedFS and moto all work.
- Each module owns one Postgres schema. No cross-schema queries. Modules talk over REST or through outbox events.
- Every tenant-owned table has tenant_id and a Row-Level Security policy. The DB dependency runs SET app.tenant_id on every request.
- Answer keys never leave the server. Never log PII or answers.
- Autosave is idempotent: an upsert applies only when the incoming client_seq is greater than the stored client_seq.
- The server owns the exam deadline.
- Question content is ProseMirror JSON. Odia is Unicode text, never legacy fonts.

## Stack
- Backend: Python 3.13, FastAPI, Pydantic v2, SQLAlchemy 2 (async) + asyncpg, Alembic, Celery (broker: Valkey via a redis:// URL), structlog, OpenTelemetry.
- Frontend: React 19.2 + TypeScript, Vite on Node.js 24 LTS, React Router, TanStack Query, Zustand, React Aria, Tailwind 4, KaTeX + mhchem, TipTap 3, react-i18next (en, or), Dexie, and a hand-written service worker (Cache Storage API).
- Data: PostgreSQL 18 (16+ when self-hosted), Valkey 8+, S3 or SeaweedFS.
- Tests: pytest + testcontainers, moto, Playwright, k6.
- Tooling: pip-tools, black, flake8, mypy; npm, ESLint, Prettier, tsc.
- Infra: Docker Compose, Helm 4, OpenTofu, GitHub Actions.

## Commands (created in phase 1)
- make up: full stack in docker compose (Postgres, Valkey, SeaweedFS, services, frontend)
- make test: backend unit and integration tests (testcontainers)
- make e2e: Playwright, including the offline tests
- make lint: black --check, flake8, mypy, eslint, tsc
- make migrate: Alembic upgrade for every schema

## Workflow
- Build one phase at a time, following docs/PLAN.md. Don't start the next phase until the current gate passes.
- Every endpoint gets Pydantic schemas, a tenant-scoped query and a test.
- Every migration is reversible and touches one module's schema.
