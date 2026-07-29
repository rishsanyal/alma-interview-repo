.DEFAULT_GOAL := help
COMPOSE := docker compose -f infra/docker-compose.yml --env-file .env
API     := $(COMPOSE) run --rm --no-deps -T api
SHELL   := /bin/bash

.PHONY: help env up down logs ps build shell test test-unit test-integration test-e2e lint fmt clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

.env:
	@cp .env.example .env && echo "Created .env from .env.example"

env: .env ## Create .env from .env.example if missing

up: env ## Start the whole stack
	$(COMPOSE) up -d --build
	$(MAKE) migrate
	$(MAKE) seed
	@echo ""
	@echo "  web    http://localhost:$${WEB_PORT:-3000}"
	@echo "  api    http://localhost:$${API_PORT:-8000}/docs"
	@echo "  mail   ./var/mail  (emails are written here, never sent)"
	@echo "  admin@alma.example / admin-password"
	@echo "  attorney@alma.example / attorney-password"

migrate: env ## Apply pending migrations to the running Postgres
	$(COMPOSE) run --rm --no-deps -T api python -m alma_api.infra.migrate_cli

seed: env ## Create the two demo accounts (idempotent)
	$(COMPOSE) run --rm --no-deps -T api python -m alma_api.infra.seed_cli

down: env ## Stop the stack (keeps volumes)
	$(COMPOSE) down

logs: env ## Tail logs from all services
	$(COMPOSE) logs -f

ps: env ## Show service status
	$(COMPOSE) ps

build: env ## Rebuild images
	$(COMPOSE) build

shell: env ## Shell into the api container
	$(COMPOSE) run --rm api bash

# ---------------------------------------------------------------------------
# Tests. Three levels, three commands (decision 0002).
# ---------------------------------------------------------------------------

test: test-unit test-integration ## Run unit + integration

WEB := $(COMPOSE) run --rm --no-deps -T web

test-unit: env ## Fast: pure logic, no I/O (target < 2s)
	$(API) pytest -m unit
	$(WEB) npm test

test-integration: env ## Real Postgres + Redis (compose starts them via depends_on)
	$(COMPOSE) run --rm -T api pytest -m integration

test-e2e: env ## Full stack through a real browser
	$(COMPOSE) up -d --build
	$(COMPOSE) run --rm -T e2e npx playwright test

lint: env ## Ruff + mypy + tsc
	$(API) ruff check .
	$(API) ruff format --check .
	$(API) mypy src
	$(WEB) npm run typecheck

fmt: env ## Autoformat
	$(API) ruff format .
	$(API) ruff check --fix .

clean: ## Remove containers, volumes, and runtime artifacts
	$(COMPOSE) down -v
	rm -rf var/
