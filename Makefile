# DawaCheck developer commands. Run `make help` for the list.
# CLAUDE.md's "Commands" section mirrors this file; keep the two in step.

.DEFAULT_GOAL := help
SHELL := /bin/bash
COMPOSE := docker compose
# Next.js sends anonymous usage telemetry unless told not to.
WEB := NEXT_TELEMETRY_DISABLED=1 pnpm --dir apps/web

# The integration suite runs migrations up and down, so it gets its own database.
TEST_DATABASE_URL ?= postgresql://dawacheck:dawacheck@localhost:55432/dawacheck_test

.PHONY: help setup dev check fmt db-up test-int test-all db-reset web-check eval pipeline api-client bench-search down

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  %-10s %s\n", $$1, $$2}'

setup: ## Install Python and web dependencies and the git hooks
	uv sync
	$(WEB) install
	uv run pre-commit install

dev: ## Run the whole stack: database, migrations, API (:8010), web (:3000)
	$(COMPOSE) up --build

down: ## Stop the stack (keeps the database volume)
	$(COMPOSE) down

check: ## Lint, format, strict types, contracts, unit tests, domain coverage >= 90%
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy
	uv run lint-imports
	uv run pytest -m "not integration" --cov --cov-report=term-missing:skip-covered
	@echo "Domain branch coverage (must be at least 90%):"
	uv run coverage report --include='src/dawacheck/domain/*' --fail-under=90

fmt: ## Auto-fix lint findings and format
	uv run ruff check --fix .
	uv run ruff format .

db-up: ## Start the database and wait until it accepts connections
	$(COMPOSE) up -d --wait db
	@$(COMPOSE) exec -T db createdb -U dawacheck dawacheck_test 2>/dev/null || true

test-int: db-up ## Integration tests against a real PostgreSQL
	TEST_DATABASE_URL=$(TEST_DATABASE_URL) uv run pytest -m integration

test-all: db-up ## Every test, with the 80% coverage floor (what CI runs)
	TEST_DATABASE_URL=$(TEST_DATABASE_URL) uv run pytest --cov --cov-report=term-missing:skip-covered --cov-fail-under=80

db-reset: db-up ## Drop and rebuild the local database schema (local only)
	uv run dawacheck db reset --yes

web-check: ## Web lint, type check and production build
	$(WEB) lint
	$(WEB) typecheck
	$(WEB) build

eval: ## Run the OCR evaluation harness (deterministic fixtures in CI; --mode live with key)
	uv run dawacheck eval run

pipeline: ## Run the data pipeline: make pipeline SOURCE=nppa [PIPELINE_FLAGS=--offline]
	@test -n "$(SOURCE)" || { echo "usage: make pipeline SOURCE=<source> [PIPELINE_FLAGS=...]"; exit 64; }
	uv run dawacheck pipeline run --source $(SOURCE) $(PIPELINE_FLAGS)

api-client: ## Export OpenAPI snapshot and regenerate apps/web TypeScript API types
	uv run python -m dawacheck.api.openapi --out tests/golden/openapi.json
	$(WEB) exec openapi-typescript ../../tests/golden/openapi.json -o lib/api/schema.d.ts

bench-search: db-up ## Run the 10x synthetic corpus search benchmark for ADR-002
	TEST_DATABASE_URL=$(TEST_DATABASE_URL) uv run python analysis/bench_search.py
