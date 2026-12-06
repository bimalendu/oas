from app.modules.identity.models import SCHEMA, metadata
from oas_common.migrations import run_env

run_env(metadata, SCHEMA)
