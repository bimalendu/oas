# OAS: Online Assessment System

Multi-tenant online MCQ exams for up to 7,000 concurrent candidates, delivered as an
offline-capable PWA. The build spec is [docs/PLAN.md](docs/PLAN.md), the rules for contributors
(human or AI) are in [CLAUDE.md](CLAUDE.md), and the decisions are in [docs/adr](docs/adr).

**Status:** phase 2 (MVP exam) built; its gate is a pilot at one institution with up to 500
candidates and zero lost answers. Authors write questions (formulas, chemistry, images, Odia),
reviewers approve them, papers are published as encrypted sets, candidates sit exams that keep
working offline, and results are scored in the background.

## Prerequisites
- Docker with Compose v2
- Python 3.13 (`brew install python@3.13` on macOS), for `make test` / `make lint`
- Node.js 24 LTS, for the frontend and Playwright

## Everyday commands
| Command | What it does |
| --- | --- |
| `make up` | Builds and starts Postgres 18, Valkey, SeaweedFS, migrations, core-api, exam-api, the Celery worker and beat, and the frontend, then waits until all are healthy. The app is at http://localhost:8080 |
| `make seed` | Creates the demo tenant `demo` with `admin@demo.test` / `demo-admin-password` (idempotent) |
| `make test` | Backend unit and integration tests against real Postgres and Valkey (testcontainers) |
| `make lint` | black --check, flake8, mypy (strict), eslint, tsc, prettier --check |
| `make e2e` | Playwright on desktop and mobile Chromium against the running stack, including going offline mid-exam and killing exam-api mid-exam |
| `make migrate` | Alembic upgrade for every module schema |
| `make down` / `make clean` | Stop the stack / stop it and delete its volumes |
| `make lock` | Re-resolve the hashed Python lock files |

## Layout
```
libs/oas_common/      settings, logging (PII redaction), DB + RLS, JWT/JWKS auth, outbox + relay routes,
                      internal-call auth, object storage (boto3), bundle crypto, audit, errors, rate limiting
services/core_api/    FastAPI modules identity, content and results (one schema each); alembic/<module>/
services/exam_api/    FastAPI: exams, enrolment, sessions, autosave, integrity events, deadline sweeper
services/workers/     Celery (Valkey broker): outbox relay, scoring, closing expired sessions
frontend/             React 19.2 PWA (Vite, React Router, TanStack Query, Zustand, React Aria, Tailwind 4,
                      TipTap 3, KaTeX + mhchem, Dexie, i18n en/or) and a hand-written service worker (sw/)
e2e/                  Playwright
deploy/compose/       Docker Compose stack (dev and small self-hosted installs)
docs/                 PLAN.md and ADRs
```

## Identity API (core-api, `/api/identity/v1`)
`POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /me`, `GET /tenant`,
`GET /roles`, `POST|GET /users`, `GET /users/{id}`, `PUT /users/{id}/roles`,
`GET|POST /me/consents`, `POST /me/consents/{purpose}/withdraw`, and `GET /.well-known/jwks.json`.
In dev, the OpenAPI docs are at http://localhost:8000/docs.

## Trying a whole exam locally
1. `make up && make seed`, then sign in at http://localhost:8080 as `demo` / `admin@demo.test` /
   `demo-admin-password`. The admin can also author and review.
2. **Questions → New question**: write it, mark the correct option, save, send for review.
   **Review**: approve it. **Papers**: create a paper, add a section and the question, save,
   publish (two sets).
3. **Users**: paste a CSV (`roll_number,full_name`) and import; keep the credential sheet.
4. **Exams → New exam**: pick the paper, set the window, then enrol the candidates.
5. In another browser profile, sign in with a roll number and the printed password and sit the
   exam. Try switching the network off in devtools mid-exam, answering, and reloading.
6. The score appears on the candidate's screen and in the admin's exam view once the worker has
   marked it (a few seconds).

## Content, exam and results APIs
- content (core-api, `/api/content/v1`): subjects, questions (+ submit, review), media, papers
  (+ publish). Staff only; candidates never reach it.
- exam (exam-api, `/api/exam/v1`): `POST|GET /exams`, enrolments, approve-device (admins);
  `GET /me/exams`, `POST /sessions/start`, `PUT /sessions/{id}/responses`, heartbeat, state,
  events, submit (candidates).
- results (core-api, `/api/results/v1`): `GET /me/results[/{exam_id}]`, `GET /results` (admins).
- `/internal/v1/*` routes are for workers and services only (shared token; never proxied).

To create a tenant on a real install:
```
docker compose -f deploy/compose/compose.yaml exec core-api \
  python -m app.cli create-tenant --slug acme --name "Acme School" \
  --admin-email head@acme.example --admin-name "Head Teacher"
```
