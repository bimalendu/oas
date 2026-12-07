# 0005: The outbox relay goes through internal HTTP routes

Status: accepted (phase 2)

## Context
Each module writes events to its own `outbox` table in the same transaction as its change.
Something must deliver them. Every outbox is tenant-owned with forced RLS, and CLAUDE.md
forbids cross-schema queries, so one relay process reading every outbox with a superuser
connection would break both rules and give the workers database credentials.

## Decision
- Each schema has two `SECURITY DEFINER` functions owned by the schema owner,
  `{schema}.outbox_pending(limit)` and `{schema}.outbox_mark_published(ids)`, plus an
  `outbox_relay` policy that applies to the owner only. The app role can call them; it still
  can't read another tenant's rows directly.
- The owning service exposes them as `POST /internal/v1/outbox/{schema}/pending` and `/ack`.
- Celery beat runs `oas.relay_outbox` every 2 s. It reads pending events, dispatches a task per
  subscriber (`session.submitted` → `oas.score_session`), then acknowledges. Events nobody
  consumes yet are acknowledged too. Delivery is at least once; every consumer is idempotent
  (the result PUT is an upsert).
- Internal routes need `X-OAS-Internal-Token` (a shared secret, compared in constant time) and,
  where tenant data is touched, `X-OAS-Tenant-ID`, which the dependency turns into
  `SET app.tenant_id`. With no token configured, internal routes refuse every call. NGINX never
  proxies `/internal`.

## Consequences
Workers hold no database credentials and need only HTTP. Scoring crosses modules over REST:
exam-api gives the answers, core-api (content) gives the answer-key snapshot, and core-api
(results) stores the result. A mesh or mTLS can replace the shared token later without changing
the routes.
