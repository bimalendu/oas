"""Operator commands, e.g. creating the first tenant of an install:

    python -m app.cli create-tenant --slug demo --name "Demo School" \
        --admin-email admin@demo.test --admin-name "Demo Admin"

The admin password comes from OAS_BOOTSTRAP_ADMIN_PASSWORD or an interactive prompt.
Runs as the application role, under RLS, like any request.
"""

import argparse
import asyncio
import getpass
import os
import sys

from pydantic import TypeAdapter, ValidationError

from app.config import Settings
from app.modules.identity import services
from app.modules.identity.schemas import Email, FullName, NewPassword, TenantSlug
from app.modules.identity.security import PasswordHasher
from oas_common.db import create_engine, create_sessionmaker


async def create_tenant(args: argparse.Namespace, settings: Settings) -> int:
    try:
        slug = TypeAdapter(TenantSlug).validate_python(args.slug)
        email = TypeAdapter(Email).validate_python(args.admin_email)
        name = TypeAdapter(FullName).validate_python(args.admin_name)
        password = os.environ.get("OAS_BOOTSTRAP_ADMIN_PASSWORD") or getpass.getpass(
            "Admin password: "
        )
        password = TypeAdapter(NewPassword).validate_python(password)
    except ValidationError as exc:
        print(f"Invalid input: {exc.errors()[0]['loc']} {exc.errors()[0]['msg']}", file=sys.stderr)
        return 2

    engine = create_engine(settings.database_url.get_secret_value(), application_name="core-cli")
    hasher = PasswordHasher(
        memory_kib=settings.password_hash_memory_kib,
        iterations=settings.password_hash_iterations,
    )
    try:
        async with create_sessionmaker(engine)() as session, session.begin():
            if await services.resolve_tenant_id(session, slug) is not None:
                print(f"Tenant '{slug}' already exists; nothing to do.")
                return 0
            tenant, _admin = await services.create_tenant(
                session,
                hasher,
                slug=slug,
                name=args.name,
                fiduciary_role=args.fiduciary_role,
                admin_email=email,
                admin_full_name=name,
                admin_password=password,
            )
        print(f"Created tenant '{slug}' ({tenant.id}) with one admin user.")
        return 0
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    ct = sub.add_parser("create-tenant", help="Create a tenant and its first admin")
    ct.add_argument("--slug", required=True)
    ct.add_argument("--name", required=True)
    ct.add_argument("--fiduciary-role", choices=["institution", "forkics"], default="institution")
    ct.add_argument("--admin-email", required=True)
    ct.add_argument("--admin-name", required=True)
    args = parser.parse_args(argv)

    settings = Settings()  # values come from OAS_* env vars
    if args.command == "create-tenant":
        return asyncio.run(create_tenant(args, settings))
    return 1


if __name__ == "__main__":
    sys.exit(main())
