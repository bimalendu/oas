#!/bin/sh
# Runs once, on an empty data directory. Creates:
#   oas_owner  owns the database and every schema; used only by migrations
#   oas_app    the runtime role: not an owner, NOBYPASSRLS, so Row-Level Security always applies
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v owner_pw="$OAS_OWNER_DB_PASSWORD" -v app_pw="$OAS_APP_DB_PASSWORD" <<'SQL'
CREATE ROLE oas_owner LOGIN PASSWORD :'owner_pw';
CREATE ROLE oas_app LOGIN PASSWORD :'app_pw' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
CREATE DATABASE oas OWNER oas_owner;
REVOKE ALL ON DATABASE oas FROM PUBLIC;
GRANT CONNECT ON DATABASE oas TO oas_app;
SQL
