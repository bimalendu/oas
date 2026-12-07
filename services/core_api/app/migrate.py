"""Upgrade every module schema to head: `python -m app.migrate`."""

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config

# Order matters only if a later module's migration needs an earlier one's schema to exist.
MODULES = ("identity", "content", "results")
ALEMBIC_INI = Path(__file__).resolve().parent.parent / "alembic.ini"


def alembic_config(module: str, database_url: str | None = None) -> Config:
    config = Config(str(ALEMBIC_INI), ini_section=module)
    if database_url:
        config.attributes["database_url"] = database_url
    return config


def upgrade_all(revision: str = "head", *, database_url: str | None = None) -> None:
    """database_url overrides OAS_MIGRATION_DATABASE_URL (used by tests)."""
    for module in MODULES:
        command.upgrade(alembic_config(module, database_url), revision)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    upgrade_all()
