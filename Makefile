# Default: show help when just running `make`
.DEFAULT_GOAL := help

# Extract arguments for the catch-all targets (create-user, etc.)
ARGS := $(wordlist 2,$(words $(MAKECMDGOALS)),$(MAKECMDGOALS))

.PHONY: help
help: ## Show this help
	@echo "Usage: make \033[36m<target>\033[0m [options]"
	@awk ' \
		/^##@ / { printf "\n\033[1m%s:\033[0m\n", substr($$0, 5) } \
		/^[a-zA-Z0-9._-]+:.*## / { \
			target = $$0; sub(/:.*/, "", target); \
			desc = substr($$0, index($$0, "## ") + 3); \
			printf "  \033[36m%-25s\033[0m %s\n", target, desc \
		} \
	' $(MAKEFILE_LIST)
	@echo

##@ Project Setup
.PHONY: uv
uv: ## Install uv if missing
	@command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh

##@ Backing Services (Docker)
# In development the backend and frontend run natively; Docker only provides the
# Postgres, Redis, and Mailpit services they connect to (see docker-compose.yml).
.PHONY: services.up
services.up: ## Start backing services (Postgres, Redis, Mailpit) in the background
	docker compose up -d

.PHONY: services.down
services.down: ## Stop and remove service containers
	docker compose down

.PHONY: services.clean
services.clean: ## Stop services and wipe data volumes (fresh start)
	docker compose down -v

.PHONY: services.restart
services.restart: ## Restart backing services
	docker compose restart

.PHONY: services.logs
services.logs: ## Tail logs (make services.logs [service] — omit service to tail all)
	docker compose logs -f $(ARGS)

.PHONY: db-shell
db-shell: ## Open Postgres shell inside DB container
	docker compose exec db psql -U $${POSTGRES_USER:-sparkth} -d $${POSTGRES_DB:-sparkth}

.PHONY: db-shell-analytics
db-shell-analytics: ## Open Postgres shell on the analytics database
	docker compose exec db psql -U $${POSTGRES_USER:-sparkth} -d sparkth_analytics

.PHONY: migrations
migrations: ## Apply migrations for both databases and backfill continuous aggregates (native)
	uv run python -m sparkth.cli.main migrate

.PHONY: analytics-backfill
analytics-backfill: ## Backfill continuous aggregates full history (run once after migrating on Postgres; no-op on SQLite)
	uv run python -m sparkth.cli.main analytics backfill-aggregates $(ARGS)

.PHONY: rag-cleanup
rag-cleanup: ## Run the RAG cleanup task (native)
	uv run python -m sparkth.rag.cleanup

##@ User Management
.PHONY: create-user
create-user: ## Create user (make create-user -- --username john)
	uv run python -m sparkth.cli.main users create-user $(ARGS)

.PHONY: reset-password
reset-password: ## Reset password (make reset-password -- username)
	uv run python -m sparkth.cli.main users reset-password $(ARGS)

##@ Frontend
.PHONY: frontend.build
frontend.build: frontend.build.api ## Build frontend (static export to frontend/out)
	cd frontend && bun run build

.PHONY: frontend.build.api
frontend.build.api: ## Regenerate frontend API types and permission and scope names from the backend
	uv run python scripts/dump_openapi.py > openapi.json
	cd frontend && bunx openapi-typescript ../openapi.json -o ./lib/api/generated.ts
	uv run python scripts/dump_permissions_and_scopes.py frontend

.PHONY: frontend.install.dev
frontend.install.dev: ## Install exact frontend dependencies from lockfile
	cd frontend && bun install --frozen-lockfile

.PHONY: frontend.up.dev
frontend.up.dev: ## Run frontend dev server (hot reload)
	cd frontend && bun run dev

##@ Backend
.PHONY: backend.build
backend.build: ## Build Python package (sdist + wheel)
	uv build

.PHONY: backend.install
backend.install: uv ## Install exact backend dependencies from lockfile
	uv sync --frozen

.PHONY: backend.install.dev
backend.install.dev: uv backend.install.dev.requirements backend.install.dev.githooks ## Install dev requirements and githooks

.PHONY: backend.install.dev.requirements
backend.install.dev.requirements: ## Install exact backend dev dependencies from lockfile
	uv sync --frozen --dev

.PHONY: backend.install.dev.githooks
backend.install.dev.githooks: ## Install git hooks
	uv run lefthook install


.PHONY: backend.up.dev
backend.up.dev: ## Run FastAPI server locally
	uv run fastapi dev sparkth/main.py --host 0.0.0.0 --port 7727

.PHONY: lock
lock: ## Update uv lockfile
	uv lock

.PHONY: cli
cli: ## Run CLI tool (make cli -- users --help)
	uv run python -m sparkth.cli.main $(ARGS)

.PHONY: mypy
mypy: ## Run mypy type checking
	uv run mypy --strict sparkth/ tests/ scripts/

.PHONY: pxc.activities.build
pxc.activities.build: ## Build the bundled mcq activity's WASM sandbox
	$(MAKE) -C sparkth/plugins/pxc/activities/mcq build

##@ Internationalization
# Static-translation workflow for the backend (see docs/guides/translations.md).
# `.po` catalogs are committed; the `.pot` template and compiled `.mo` files are
# build artifacts (git-ignored).
# Core strings live in sparkth/locale; a plugin owns the catalogs under its own
# locale/ directory (core extraction ignores plugins/, see babel.cfg). Every
# target below loops over the core catalog and each sparkth/plugins/*/locale
# that exists, so a plugin opts in by creating that directory.
# Version comes from the installed package so the catalog headers never go stale
# against pyproject.toml.
SPARKTH_VERSION := $(shell uv run python -c "import importlib.metadata; print(importlib.metadata.version('sparkth'))")
I18N_CATALOG_DIRS := sparkth/locale $(wildcard sparkth/plugins/*/locale)

# The -k keywords stay literal in this recipe: the extraction guard in
# sparkth/plugins/compose/tests/test_refusal_language.py reads them off the
# target's own recipe lines, so hoisting them into a variable blinds it.
.PHONY: i18n.extract
i18n.extract: ## Extract translatable strings into core and per-plugin messages.pot templates
	for dir in $(I18N_CATALOG_DIRS); do \
		uv run pybabel extract -F babel.cfg -k lazy_gettext -k gettext_noop \
			--project=sparkth --version=$(SPARKTH_VERSION) \
			--copyright-holder="Edly" --msgid-bugs-address=https://github.com/edly-io/sparkth/issues \
			-o $$dir/messages.pot $${dir%/locale} || exit 1; \
	done

.PHONY: i18n.init
i18n.init: i18n.extract ## Create the core and per-plugin catalogs for a new language (make i18n.init -- es)
	for dir in $(I18N_CATALOG_DIRS); do \
		uv run pybabel init -i $$dir/messages.pot -d $$dir -l $(ARGS) || exit 1; \
	done

.PHONY: i18n.update
i18n.update: i18n.extract ## Re-extract and merge new/changed strings into every language catalog
	for dir in $(I18N_CATALOG_DIRS); do \
		uv run pybabel update -i $$dir/messages.pot -d $$dir || exit 1; \
	done

.PHONY: i18n.compile
i18n.compile: ## Compile .po catalogs to the .mo files loaded at runtime
	for dir in $(I18N_CATALOG_DIRS); do \
		uv run pybabel compile -d $$dir || exit 1; \
	done

##@ Documentation
# Docs deps live in the isolated `docs` dependency group, kept out of the default dev install.
.PHONY: docs
docs: ## Build the documentation site (guides + generated Python API reference → site/)
	uv run --group docs mkdocs build --strict

.PHONY: docs.serve
docs.serve: ## Serve the documentation site with live reload (http://127.0.0.1:8000)
	uv run --group docs mkdocs serve

##@ Docker
.PHONY: docker.build
docker.build: ## Build the Docker image
	docker build -t ghcr.io/edly-io/sparkth:latest .

##@ Testing
.PHONY: test
test: ## Run tests (with-coverage=1 to include coverage)
	$(MAKE) test.frontend $(if $(with-coverage),with-coverage=1)
	$(MAKE) test.backend $(if $(with-coverage),with-coverage=1)

.PHONY: test.backend
test.backend: lint.backend mypy test.backend.pytest test.backend.format ## Run backend tests

.PHONY: test.backend.pytest
test.backend.pytest: ## Run backend unit tests on every core (make test.backend.pytest [path] [with-coverage=1]; ARGS=-n0 for one process)
	uv run pytest -n auto $(ARGS) $(if $(with-coverage),--cov --cov-report=term-missing)

.PHONY: test.backend.format
test.backend.format: ## Run backend formatting tests
	$(MAKE) lint.format.backend check=1

.PHONY: test.backend.analytics
test.backend.analytics: services.up ## Run the TimescaleDB test lane (starts backing services; see tests/analytics/pg/). Override ANALYTICS_TEST_PG_URL to target another instance.
	ANALYTICS_TEST_PG_URL="$${ANALYTICS_TEST_PG_URL:-postgresql://sparkth:sparkth_password@localhost:5432/sparkth_analytics_test}" \
		uv run pytest -m pg $(ARGS)

.PHONY: test.backend.wasm
test.backend.wasm: pxc.activities.build ## Run the tests that need the built PXC sample activity (the `wasm` marker)
	uv run pytest -m wasm $(ARGS)

# The compose Postgres service and the scratch databases the schema drift check builds on it.
SCHEMA_CHECK_PG_URL := postgresql://sparkth:sparkth_password@localhost:5432
SCHEMA_CHECK_APP_DB := sparkth_schema_check
SCHEMA_CHECK_ANALYTICS_DB := sparkth_analytics_schema_check

.PHONY: test.backend.schema-drift
test.backend.schema-drift: ## Check the models match the migrations on fresh Postgres databases (needs `make services.up`)
	docker compose exec -T db psql -U $${POSTGRES_USER:-sparkth} -d postgres -v ON_ERROR_STOP=1 \
		-c "DROP DATABASE IF EXISTS $(SCHEMA_CHECK_APP_DB) WITH (FORCE)" \
		-c "CREATE DATABASE $(SCHEMA_CHECK_APP_DB)" \
		-c "DROP DATABASE IF EXISTS $(SCHEMA_CHECK_ANALYTICS_DB) WITH (FORCE)" \
		-c "CREATE DATABASE $(SCHEMA_CHECK_ANALYTICS_DB)"
	DATABASE_URL=$(SCHEMA_CHECK_PG_URL)/$(SCHEMA_CHECK_APP_DB) uv run alembic upgrade head
	DATABASE_URL=$(SCHEMA_CHECK_PG_URL)/$(SCHEMA_CHECK_APP_DB) uv run alembic check
	ANALYTICS_DATABASE_URL=$(SCHEMA_CHECK_PG_URL)/$(SCHEMA_CHECK_ANALYTICS_DB) \
		uv run alembic -c alembic_analytics.ini upgrade head
	ANALYTICS_DATABASE_URL=$(SCHEMA_CHECK_PG_URL)/$(SCHEMA_CHECK_ANALYTICS_DB) \
		uv run alembic -c alembic_analytics.ini check

# `sparkth-pxc-xblock` is a separate Python distribution (see conftest.py's collect_ignore) with
# its own pyproject.toml, so it is not covered by `make test.backend` — everything it needs
# (pytest, mypy, ruff) is run explicitly here instead, on the same footing as the main package.
# Only the test tools come from `--with`; `--directory` installs the package's own declared
# dependencies from its pyproject.toml, so naming them again here would resolve them twice.
XBLOCK_DIR := third_party_plugins/openedx/xblock
.PHONY: test.pxc.xblock
test.pxc.xblock: ## Run the sparkth-pxc-xblock distribution's tests, mypy and ruff
	uv run --with pytest --directory $(XBLOCK_DIR) pytest -q
	uv run --with mypy --directory $(XBLOCK_DIR) mypy sparkth_pxc
	uv run ruff check $(XBLOCK_DIR)
	uv run ruff format --check $(XBLOCK_DIR)

.PHONY: test.frontend
test.frontend: lint.frontend lint.frontend.react-doctor test.frontend.api test.frontend.typecheck test.frontend.vitest test.frontend.format test.frontend.i18n ## Run frontend linting, react-doctor, api drift, typecheck, unit, formatting and i18n catalog tests

.PHONY: test.frontend.api
test.frontend.api: ## Fail when generated.ts or the permission and scope name files are stale vs the backend
	uv run python scripts/dump_openapi.py > openapi.json
	cd frontend && bunx openapi-typescript ../openapi.json -o ./lib/api/generated.ts --check
	uv run python scripts/dump_permissions_and_scopes.py frontend --check

.PHONY: test.frontend.typecheck
test.frontend.typecheck: ## Type-check the frontend (tsc --noEmit)
	cd frontend && bun run typecheck

.PHONY: test.frontend.vitest
test.frontend.vitest: ## Run frontend unit tests (make test.frontend.vitest [path] [with-coverage=1])
	cd frontend && bun run vitest run $(if $(with-coverage),--coverage) $(ARGS)

.PHONY: test.frontend.format
test.frontend.format: ## Run frontend formatting tests
	$(MAKE) lint.format.frontend check=1

.PHONY: test.frontend.i18n
test.frontend.i18n: ## Fail when message catalogs drift from source (missing, invalid, unused or undefined keys)
	cd frontend && bun run i18n:check

.PHONY: test.e2e
test.e2e: ## Run Playwright E2E tests against an ephemeral SQLite backend (needs `make services.up`; see README.md)
	cd frontend && bun run test:e2e $(ARGS)

.PHONY: test.e2e.ui
test.e2e.ui: ## Run Playwright E2E tests in interactive UI mode
	cd frontend && bun run test:e2e:ui

.PHONY: test.e2e.install
test.e2e.install: ## Install Playwright browsers (one-time setup)
	cd frontend && bun run test:e2e:install

##@ Linting
.PHONY: lint
lint: ## Check lint errors (frontend + backend)
	$(MAKE) lint.frontend
	$(MAKE) lint.backend

.PHONY: lint.fix
lint.fix: ## Auto-fix lint errors (frontend + backend)
	$(MAKE) lint.fix.frontend
	$(MAKE) lint.fix.backend

.PHONY: lint.format
lint.format: ## Format code (frontend + backend, check=1 to check only)
	$(MAKE) lint.format.frontend $(if $(check),check=1)
	$(MAKE) lint.format.backend $(if $(check),check=1)

.PHONY: lint.frontend
lint.frontend: ## Check frontend lint errors (oxlint)
	cd frontend && bun run lint

.PHONY: lint.backend
lint.backend: ## Check backend lint errors (ruff)
	uv run ruff check

# Base branch react-doctor diffs against; override in CI (e.g. origin/main).
REACT_DOCTOR_BASE ?= main
.PHONY: lint.frontend.react-doctor
lint.frontend.react-doctor: ## Run react-doctor on files changed vs REACT_DOCTOR_BASE (default main)
	cd frontend && bunx react-doctor@0.2.16 . --diff $(REACT_DOCTOR_BASE) --annotations --yes

.PHONY: lint.fix.frontend
lint.fix.frontend: ## Auto-fix frontend lint errors (oxlint)
	cd frontend && bun run lint:fix

.PHONY: lint.fix.backend
lint.fix.backend: ## Auto-fix backend lint errors (ruff)
	uv run ruff check --fix

.PHONY: lint.format.frontend
lint.format.frontend: ## Format frontend code (oxfmt, check=1 to check only)
	cd frontend && bun run $(if $(check),format:check,format)

.PHONY: lint.format.backend
lint.format.backend: ## Format backend code (ruff, check=1 to check only)
	uv run ruff format $(if $(check),--check)

# Catch-all for argument forwarding
%:
	@:
