# 0001: Tenant isolation with Postgres Row-Level Security

Status: accepted (phase 1)

## Context
Every tenant-owned row must be invisible to other tenants, even if application code forgets a
`WHERE tenant_id = ...`.

## Decision
- Two database roles. `oas_owner` owns the schemas and runs migrations. `oas_app` is the runtime
  role: it owns nothing and is `NOSUPERUSER NOBYPASSRLS`, so RLS always applies to it.
- Every tenant-owned table has `tenant_id` and one policy, `tenant_isolation`, for both
  `USING` and `WITH CHECK`:
  `tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid`.
  Tables are also `FORCE ROW LEVEL SECURITY` (`oas_common.rls.enable_tenant_rls`).
- Each request runs in one transaction that starts with
  `SELECT set_config('app.tenant_id', <tid from the verified JWT>, true)`, the parameterised
  form of `SET LOCAL`. Because the setting is transaction-scoped, a pooled connection never
  carries one request's tenant into the next. With no tenant set, every query returns no rows.
- `identity.tenants` is keyed by `id`. It has RLS but not FORCE, so the SECURITY DEFINER
  function `identity.tenant_id_for_slug()` can resolve a login's organisation code before any
  tenant context exists. The function returns only the id of an active tenant.
- Composite foreign keys `(tenant_id, user_id) -> users(tenant_id, id)` stop a child row from
  pointing at another tenant's user.

## Consequences
- `tests/test_rls.py` discovers tables from the catalog. It fails if a new table lacks
  `tenant_id`, RLS, FORCE or a policy, or if tenant A can read, update, delete or write into
  tenant B's rows.
- The outbox relay (phase 2) reads every tenant's events. It will need its own narrowly
  granted role, not `oas_app`.
