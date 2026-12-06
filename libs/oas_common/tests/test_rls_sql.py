import pytest

from oas_common.rls import CURRENT_TENANT_SQL, disable_tenant_rls, enable_tenant_rls


def test_enable_builds_force_and_policy() -> None:
    stmts = enable_tenant_rls("identity", "users")
    assert stmts[0] == "ALTER TABLE identity.users ENABLE ROW LEVEL SECURITY"
    assert stmts[1] == "ALTER TABLE identity.users FORCE ROW LEVEL SECURITY"
    assert f"USING (tenant_id = {CURRENT_TENANT_SQL})" in stmts[2]
    assert f"WITH CHECK (tenant_id = {CURRENT_TENANT_SQL})" in stmts[2]


def test_enable_without_force() -> None:
    assert not any("FORCE" in s for s in enable_tenant_rls("identity", "tenants", force=False))


@pytest.mark.parametrize("bad", ["users; DROP TABLE x", "Users", "1abc", "a-b", ""])
def test_rejects_unsafe_identifiers(bad: str) -> None:
    with pytest.raises(ValueError):
        enable_tenant_rls("identity", bad)
    with pytest.raises(ValueError):
        disable_tenant_rls(bad, "users")
