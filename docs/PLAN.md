# OAS Plan v2: Revised for 2026 and Minimum Cost

Dec 4, 2026 · @Bimal

This is the build spec for Claude Code: what to build, in what order, and with which software. The decisions here are final; for anything this spec doesn't cover, ask before choosing. Export it as Markdown to `docs/PLAN.md`, and copy section 2 to `CLAUDE.md` in the repo root.

## 1. Scope

**Build:**

- Online MCQ exams with four question types: single correct, multiple correct (with partial marking), true/false, and match-the-following. Negative marking is configurable per exam.
- Question sets (Set A/B/C), each with its own matching answer key. Each candidate gets a set deterministically, and option order is shuffled with a seed.
- Question content with LaTeX maths, mhchem chemistry, images and Odia (Unicode).
- 7,000 concurrent candidates. Exams resume after going offline, a reload or a crash.
- Phones, tablets and desktops, through a responsive PWA.
- Multi-tenant organisations with Admin, Author, Reviewer and Candidate roles. A self-hosted install is one tenant.
- Results stored and/or emailed only with consent. User records can be erased or exported on request.
- Two release modes built from the same images: Forkics SaaS (subscription) and customer self-hosted (signed licence file).

**Not now:** camera and microphone proctoring (phase 5, which needs its own go decision), non-MCQ answers, SSO, live streaming.

## 2. CLAUDE.md (copy to the repo root)

```markdown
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
```

## 3. Architecture

The system is three deployables over three data stores. exam-api is the only one that scales out for exam windows.

```text
 OAS v2 ARCHITECTURE                     SaaS = Forkics on AWS | Self = customer servers
 ════════════════════════════════════════════════════════════════════════════════════════

 ┌─ CLIENT TIER: browser PWA (phone / tablet / desktop) ────────────────────────────────┐
 │  UI        React 19.2 + TypeScript, React Router, React Aria, Tailwind 4             │
 │  Data      TanStack Query (server calls), Zustand (UI state)                         │
 │  Content   KaTeX + mhchem (maths/chem), react-i18next (en / or), Noto Sans Oriya     │
 │  Author    TipTap 3 editor (on ProseMirror)                                          │
 │  Offline   Hand-written service worker (Cache Storage) + Dexie (IndexedDB queue)     │
 │  Later     proctoring (camera, mic, MediaPipe) - not in launch                       │
 │  Build     Vite on Node.js 24 LTS                                                    │
 └──────┬───────────────────────────┬──────────────────────────────────┬────────────────┘
        │ static files,             │ API calls (HTTPS, JWT)           │ media upload
        │ encrypted papers          │                                  │ (later phase:  
        ▼                           ▼                                  │  presigned PUT)
 ┌───────────────────┐  ┌────────────────────────────────────────┐     │
 │ CDN               │  │ ENTRY POINT                            │     │
 │ SaaS: CloudFront  │  │ SaaS: AWS Application Load Balancer    │     │
 │ Self: NGINX       │  │ Self: NGINX (compose) | Traefik (K8s)  │     │
 └───────────────────┘  └───────┬──────────────────┬─────────────┘     │
                                │                  │                   │
 ┌─ APPLICATION TIER: Python 3.13, FastAPI, Pydantic v2 ───────────────┼────────────────┐
 │                              ▼                  ▼                   │                │
 │  ┌──────────────────────────────┐  ┌──────────────────────────────┐ │                │
 │  │ core-api   (2 tasks, always) │  │ exam-api  (scales for exams) │ │                │
 │  │  identity  users, roles,     │  │  sessions, autosave upsert,  │ │                │
 │  │            consent, licence  │  │  server timer, start keys    │ │                │
 │  │  content   question bank,    │  │                              │ │                │
 │  │            paper sets, keys  │  │  ◄── the 7,000-user hot path │ │                │
 │  │  results   scores, reports   │  └──────────────────────────────┘ │                │
 │  │  notify    email templates   │                                   │                │
 │  └──────────────────────────────┘  ┌──────────────────────────────┐ │                │
 │                                    │ workers   (Celery, Spot)     │ │                │
 │  Shared lib: oas_common            │  scoring · reports · email   │ │                │
 │  (JWKS auth, RLS, outbox,          │  erasure, retention, outbox  │ │                │
 │   settings, structlog, OTel)       │  relay (Celery beat)         │ │                │
 │                                    └──────────────────────────────┘ │                │
 │  SaaS: ECS on Fargate (ARM64)  |  Self: docker compose or Helm 4 on Kubernetes       │
 └──────┬──────────────────────┬──────────────────────┬────────────────┼────────────────┘
        │                      │                      │                │
        ▼                      ▼                      ▼                ▼
 ┌─ DATA TIER ──────────────────────────────────────────────────────────────────────────┐
 │  ┌────────────────────────┐  ┌───────────────────────┐  ┌──────────────────────────┐ │
 │  │ PostgreSQL 18          │  │ Valkey 8+             │  │ Object storage (S3 API)  │ │
 │  │ one schema per service │  │ cache, session state, │  │ paper bundles, exports,  │ │
 │  │ + Row-Level Security   │  │ Celery broker         │  │ (proctor media: later)   │ │
 │  │ migrations: Alembic    │  │                       │  │                          │ │
 │  │ SaaS: RDS Multi-AZ     │  │ SaaS: ElastiCache     │  │ SaaS: Amazon S3          │ │
 │  │ Self: PG 16+ / Patroni │  │ Self: Valkey container│  │ Self: SeaweedFS          │ │
 │  └────────────────────────┘  └───────────────────────┘  └──────────────────────────┘ │
 │  Email out:  SaaS: Amazon SES   |   Self: customer SMTP                              │
 └──────────────────────────────────────────────────────────────────────────────────┘

 ┌─ OPERATIONS ─────────────────────────────┐ ┌─ DEV & TEST ─────────────────────────────┐
 │ Infra as code   OpenTofu                 │ │ Unit/integration  pytest, testcontainers │
 │ CI/CD           GitHub Actions           │ │ AWS stand-in      moto (+ SeaweedFS)     │
 │ Packaging       Docker Compose, Helm 4   │ │ End-to-end        Playwright             │
 │ Observability   OpenTelemetry,           │ │ Load (7,000)      k6                     │
 │                 Prometheus, Grafana      │ │ Staging           real AWS account       │
 │ Region          ap-south-1 (Mumbai)      │ │                                          │
 └──────────────────────────────────────────┘ └──────────────────────────────────────────┘
```

| Deployable | Modules | Runs on |
| --- | --- | --- |
| core-api | identity, content, results, notify | SaaS: ECS Fargate (ARM64), 2 tasks, always on. Self-hosted: compose or Helm 4. |
| exam-api | sessions, autosave, timer, start keys | Scheduled scale-out 30 min before each exam window, back to 2 tasks after the grace period |
| workers | Celery: scoring, email, erasure, retention, outbox relay (beat) | Fargate Spot |

## 4. Repository layout

```text
oas/
  CLAUDE.md
  Makefile
  docs/PLAN.md            this spec, exported as Markdown
  docs/adr/               one file per architecture decision
  frontend/               React PWA: src/{app,candidate,author,reviewer,admin,shared}
  services/
    core_api/app/modules/{identity,content,results,notify}/{api,models,schemas,services}.py
    exam_api/app/{api,models,schemas,services}/
    workers/app/tasks/
    */alembic/            migrations, one schema per module
  libs/oas_common/        JWKS auth, DB session + RLS, tenancy, outbox, settings, logging, errors
  deploy/compose/         dev and small self-hosted installs
  deploy/helm/oas/        Helm 4 chart
  deploy/tofu/aws/        VPC, ECS, RDS, ElastiCache, S3, CloudFront, SES
  loadtest/               k6 scenarios
  e2e/                    Playwright
```

## 5. Data model

| Schema | Tables |
| --- | --- |
| identity | tenants (fiduciary\_role), users, roles, user\_roles, consents (purpose, version, granted\_at, revoked\_at), licences, erasure\_requests, audit\_log |
| content | subjects, questions (type, body\_json, locale, difficulty, tags), options (option\_key, body\_json), papers, paper\_sets, paper\_set\_items, answer\_keys |
| exam | exams (window, duration, rules, offline\_grace, proctoring\_level default 'off'), enrolments, sessions (status, started\_at, server\_deadline, offline\_ms), responses (session\_id, question\_id, selected\[\], client\_seq, client\_ts; unique on session + question), session\_events |
| results | results (score, section\_scores, status, stored\_with\_consent), result\_items |
| notify | email\_jobs, templates (per locale) |

Every schema also has an `outbox` table.

## 6. Behaviour specs

**Exam start and delivery**

- On publish, render each paper set to an AES-GCM-encrypted JSON bundle in object storage behind the CDN. The PWA prefetches it in the lobby.
- `POST /sessions/start` returns only the decryption key and server\_deadline, read from Valkey. Target: p95 under 500 ms with 7,000 simultaneous starts.
- `PUT /sessions/{id}/responses` takes a batch of {question\_id, selected, client\_seq, client\_ts}. The client sends one every 5 s or on question change. Target: p95 under 300 ms.
- The client sends a heartbeat only after 60 s without an autosave. The response carries server time for clock-skew correction.
- Final submit sets status=submitted and emits `session.submitted`. A worker scores the session.

**Offline and resume**

- The service worker precaches the app shell, Noto Sans Oriya, KaTeX and the paper bundle.
- Every answer goes to Dexie first, with a monotonic client\_seq, then syncs. Sync retries with backoff on `online`, on `visibilitychange` and after any successful request.
- After a reload or crash, call `GET /sessions/{id}/state` and merge with Dexie, keeping the higher seq per question.
- Time spent offline is recorded in session\_events. Exam rules set the grace period and whether offline time counts.
- An offline submit shows "Submitted, pending sync". The server accepts it if the client timestamps fall within the deadline plus grace; otherwise it is flagged for review.
- Switching devices requires a fresh login plus admin approval (configurable).

**Integrity (no proctoring)**

- Log visibilitychange, window blur and fullscreen exit to session\_events. This is on or off per exam.
- Block copy, paste and right-click in the exam view.

**Results, consent and privacy** (DPDP Rules 2025; must be live before 13 May 2027)

- Store results only with consent. Otherwise show them once and keep only anonymised aggregates.
- Email results only to candidates who opt in. Templates exist in en and or.
- Consent is versioned per purpose. Candidates withdraw it from settings, as easily as they gave it, and withdrawal triggers erasure.
- Erasure: identity creates an erasure\_request and emits `user.erasure_requested`. Every module deletes or pseudonymises its data, including stored objects, and acknowledges. identity keeps only a minimal, non-identifying audit record. A legal hold blocks erasure and logs the reason. Export follows the same flow.
- Each tenant has a fiduciary\_role: `institution` (Forkics is the processor) or `forkics`. In `forkics` tenants, a candidate under 18 needs a recorded parental consent before enrolment.
- A retention job deletes results once the exam has closed and the appeal window and tenant retention setting have both passed.

**Auth and security**

- identity issues RS256 JWTs: a short-lived access token plus a rotating refresh token in an httpOnly cookie. Other services verify tokens through JWKS.
- Passwords use argon2id. Staff can turn on MFA. Cookie endpoints have CSRF protection, and there are rate limits per tenant and per IP.
- Changes to content, answer keys and results go to the audit log. TLS everywhere; KMS encryption at rest on AWS.

## 7. Phases and gates

Build the phases in order. A phase is done only when its gate passes.

- [ ] **Phase 1: Foundation.** Monorepo, CLAUDE.md, Makefile, oas\_common, the identity module (tenants, users, roles, JWT/JWKS, consents), the compose stack, and CI (lint, test, image build).
  - Gate: RLS tests prove tenant A can never read tenant B, and `make up` and `make test` pass in CI.
- [ ] **Phase 2: MVP exam.** The content module and author UI (TipTap, KaTeX, mhchem, Odia), paper sets with answer keys, encrypted bundles, exam-api, the candidate UI with offline resume, the integrity log, scoring and on-screen results.
  - Gate: a pilot at one institution with up to 500 candidates and zero lost answers.
- [ ] **Phase 3: Results and compliance.** Consent screens, opt-in email, erasure and export, retention jobs, the fiduciary role, the parental-consent path and a breach runbook.
  - Gate: the erasure test finds no personal data in any schema or bucket. Done before any paid exam and before 13 May 2027.
- [ ] **Phase 4: Scale and package (launch).** k6 at 7,000 candidates, scheduled scaling, OpenTofu for AWS, the Helm 4 chart and compose bundle for self-hosting, the licence file and AWS Budgets alerts.
  - Gate: p95 autosave under 300 ms, p95 start under 500 ms, and zero lost answers at 7,000 candidates with 5% reconnect churn.
- [ ] **Phase 5: Proctoring (later; needs its own go decision).** Don't start it without approval. See section 10.

## 8. Required tests

- Unit and integration tests: pytest + testcontainers (Postgres 18, Valkey, SeaweedFS), with moto for SES and other AWS calls.
- RLS isolation on every tenant-owned table.
- Autosave: idempotency, out-of-order seq and duplicate batches.
- Playwright: an author creates a paper and a candidate sits it on desktop and mobile viewports. The candidate goes offline mid-exam, answers, reloads and reconnects; every answer must be saved and the timer correct. Killing exam-api mid-exam must not stop the client from resuming.
- Visual snapshots of Odia, LaTeX and chemistry on Android Chrome, iOS Safari and desktop browsers.
- k6: 7,000 users with prefetched bundles, autosaving every 20–40 s for 60 min, with 5% reconnect churn.
- Erasure: after a request, queries across every schema and bucket find none of the user's data.
- The release gate is staging on a real AWS account. An emulator never is.

## 9. Deployment and cost rules

|  | SaaS (ap-south-1) | Self-hosted |
| --- | --- | --- |
| Compute | ECS Fargate (ARM64); workers on Fargate Spot | compose on one VM, or Helm 4 + Traefik |
| Entry | ALB + CloudFront | NGINX (compose) or Traefik |
| Postgres | RDS 18, Multi-AZ in production only | PostgreSQL 16+, Patroni for HA |
| Valkey | ElastiCache for Valkey | Official container |
| Objects | S3 | SeaweedFS |
| Email | SES | Customer SMTP |
| Licence | Subscription in identity | Ed25519-signed licence file, checked at startup |

- exam-api scales out 30 min before each exam window and back to 2 tasks after the grace period ends.
- No RDS Proxy or read replica until metrics call for them. Non-production databases run Single-AZ and stop at night and at weekends.
- Services reach S3 through a VPC gateway endpoint. Browsers upload directly to S3.
- AWS Budgets alerts fire at 80% and 100% of the monthly target. Resources are tagged by tenant and deployable.
- Buy reserved instances or a Savings Plan only after 3 months of baseline data.

## 10. Later: proctoring (phase 5)

These hooks are already in place: `exams.proctoring_level` (default off), consent purposes for camera and microphone, and object storage. When phase 5 is approved:

- Levels: Off; Lite (a snapshot every 20 s plus on-device face and voice flags, about 19 GB per exam-hour at 7,000 candidates); Standard (Lite plus 20 s clips around flags, about 32 GB); Continuous (a paid add-on, about 472 GB).
- In the browser: MediaRecorder, the @mediapipe/tasks-vision FaceDetector, and a Web Audio voice-activity check. Media uploads by presigned PUT and never passes through the API.
- Server checks run only on flagged snapshots plus a 5% random sample, on CPU Spot workers. A flag prompts human review and never fails a candidate automatically.
- Media is kept 30 days by default, enforced by an S3 lifecycle rule or SeaweedFS TTL.
- For candidates under 18 in `forkics` tenants, proctoring stays off unless counsel approves it.

## Open decisions

- [ ] Lead market: institution-run exams (recommended) or direct-to-public exams.
- [ ] Pilot institution and date for the phase 2 gate.
- [ ] Before phase 5: Lite as the default, and 30-day media retention.
