SHELL := /bin/bash
.DEFAULT_GOAL := help

# Python 3.13 is required (see CLAUDE.md). Override with e.g. `make test PYTHON=/path/to/python3.13`.
PYTHON ?= python3.13
VENV ?= .venv
BIN := $(abspath $(VENV))/bin
COMPOSE := docker compose -f deploy/compose/compose.yaml
LIB := libs/oas_common
CORE := services/core_api
EXAM := services/exam_api
WORKERS := services/workers
PY_SRC := libs services
PIP_COMPILE := $(BIN)/pip-compile --quiet --generate-hashes --allow-unsafe --strip-extras --no-emit-index-url
# CI passes --with-deps to also install the browsers' system libraries.
PLAYWRIGHT_INSTALL_FLAGS ?=

DEMO_TENANT ?= demo
DEMO_ADMIN_EMAIL ?= admin@demo.test
DEMO_ADMIN_PASSWORD ?= demo-admin-password

.PHONY: help venv up down clean logs ps migrate seed test lint lint-python lint-frontend fmt e2e build lock

help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "} {printf "  %-14s %s\n", $$1, $$2}'

# --- toolchains -----------------------------------------------------------------------------

$(BIN)/.installed: requirements/dev.txt $(LIB)/pyproject.toml
	$(PYTHON) -c 'import sys; sys.exit(sys.version_info[:2] != (3, 13) and "Python 3.13 is required")'
	$(PYTHON) -m venv $(VENV)
	$(BIN)/pip install --quiet --require-hashes -r requirements/dev.txt
	$(BIN)/pip install --quiet --no-deps --no-build-isolation -e $(LIB)
	touch $@

venv: $(BIN)/.installed ## Create the Python 3.13 virtualenv from the lock files

frontend/node_modules/.package-lock.json: frontend/package-lock.json
	cd frontend && npm ci

e2e/node_modules/.package-lock.json: e2e/package-lock.json
	cd e2e && npm ci

# --- stack ----------------------------------------------------------------------------------

up: ## Full stack in Docker Compose (Postgres, Valkey, SeaweedFS, APIs, workers, frontend); waits until healthy
	$(COMPOSE) up --build --detach --wait

down: ## Stop the stack (data volumes are kept)
	$(COMPOSE) down

clean: ## Stop the stack and delete its data volumes
	$(COMPOSE) down --volumes --remove-orphans

logs: ## Follow the stack's logs
	$(COMPOSE) logs --follow

ps: ## Show the stack's containers
	$(COMPOSE) ps

build: ## Build the service images
	$(COMPOSE) build

migrate: ## Alembic upgrade for every module schema
	$(COMPOSE) up --detach --wait postgres
	$(COMPOSE) run --rm --build migrate
	$(COMPOSE) run --rm --build migrate-exam

seed: ## Create the demo tenant and its admin (idempotent; needs `make up`)
	$(COMPOSE) exec -T -e OAS_BOOTSTRAP_ADMIN_PASSWORD='$(DEMO_ADMIN_PASSWORD)' core-api \
		python -m app.cli create-tenant --slug '$(DEMO_TENANT)' --name 'Demo School' \
		--admin-email '$(DEMO_ADMIN_EMAIL)' --admin-name 'Demo Admin'

# --- quality --------------------------------------------------------------------------------

test: venv ## Backend unit and integration tests (testcontainers; needs Docker)
	cd $(LIB) && $(BIN)/pytest
	cd $(CORE) && $(BIN)/pytest
	cd $(EXAM) && $(BIN)/pytest
	cd $(WORKERS) && $(BIN)/pytest

lint: lint-python lint-frontend ## black --check, flake8, mypy, eslint, tsc, prettier --check

lint-python: venv
	$(BIN)/black --check $(PY_SRC)
	$(BIN)/flake8 $(PY_SRC)
	cd $(LIB) && $(BIN)/mypy --config-file $(CURDIR)/pyproject.toml src tests
	cd $(CORE) && $(BIN)/mypy --config-file $(CURDIR)/pyproject.toml app tests
	cd $(EXAM) && $(BIN)/mypy --config-file $(CURDIR)/pyproject.toml app tests
	cd $(WORKERS) && $(BIN)/mypy --config-file $(CURDIR)/pyproject.toml app tests

lint-frontend: frontend/node_modules/.package-lock.json e2e/node_modules/.package-lock.json
	cd frontend && npm run lint && npm run typecheck && npm run format:check
	cd e2e && npm run typecheck && npm run format:check

fmt: venv frontend/node_modules/.package-lock.json e2e/node_modules/.package-lock.json ## Format Python and TypeScript
	$(BIN)/black $(PY_SRC)
	cd frontend && npm run format
	cd e2e && npm run format

e2e: e2e/node_modules/.package-lock.json seed ## Playwright against the running stack (run `make up` first)
	cd e2e && npx playwright install $(PLAYWRIGHT_INSTALL_FLAGS) chromium
	cd e2e && E2E_ADMIN_EMAIL='$(DEMO_ADMIN_EMAIL)' E2E_ADMIN_PASSWORD='$(DEMO_ADMIN_PASSWORD)' \
		E2E_TENANT='$(DEMO_TENANT)' E2E_COMPOSE_FILE='$(CURDIR)/deploy/compose/compose.yaml' npx playwright test

lock: venv ## Re-resolve requirements/*.txt from requirements/*.in (pip-compile, hashed)
	cd requirements && $(PIP_COMPILE) -o base.txt base.in && $(PIP_COMPILE) -o dev.txt dev.in
