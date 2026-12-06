"""SQL for Row-Level Security policies, used by every module's Alembic migrations."""

import re

# NULL when the setting is missing or empty, so a request without a tenant sees no rows.
CURRENT_TENANT_SQL = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
POLICY_NAME = "tenant_isolation"

_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def _ident(name: str) -> str:
    if not _IDENT.match(name):
        raise ValueError(f"unsafe SQL identifier: {name!r}")
    return name


def enable_tenant_rls(
    schema: str, table: str, *, column: str = "tenant_id", force: bool = True
) -> list[str]:
    """Statements that restrict every read and write on the table to the current tenant."""
    qualified = f"{_ident(schema)}.{_ident(table)}"
    col = _ident(column)
    statements = [f"ALTER TABLE {qualified} ENABLE ROW LEVEL SECURITY"]
    if force:
        statements.append(f"ALTER TABLE {qualified} FORCE ROW LEVEL SECURITY")
    statements.append(
        f"CREATE POLICY {POLICY_NAME} ON {qualified} "
        f"USING ({col} = {CURRENT_TENANT_SQL}) "
        f"WITH CHECK ({col} = {CURRENT_TENANT_SQL})"
    )
    return statements


def disable_tenant_rls(schema: str, table: str) -> list[str]:
    qualified = f"{_ident(schema)}.{_ident(table)}"
    return [
        f"DROP POLICY IF EXISTS {POLICY_NAME} ON {qualified}",
        f"ALTER TABLE {qualified} NO FORCE ROW LEVEL SECURITY",
        f"ALTER TABLE {qualified} DISABLE ROW LEVEL SECURITY",
    ]
