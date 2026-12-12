# Developer tasks. `make` lists them.

.DEFAULT_GOAL := help
.PHONY: help install fetch test audit web worker heartbeat up down

SELFHOST := docker compose -f docker-compose.selfhost.yml

help: ## List the targets
	@grep -hE '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

install: ## Install the locked dependencies into .venv (uv)
	uv sync --frozen

fetch: ## Put the country and ASN databases in ./geoip (GEOIP_DIR = "geoip") and, with the private assets, the catalogue in ./catalog (downloads.lock)
	sh scripts/fetch.sh

test: ## Run the test suite (no network needed)
	uv run --no-sync pytest test

audit: ## Check the locked dependencies for known vulnerabilities, as CI does
	uv export --frozen --no-dev --no-emit-project --no-hashes | grep -v "git+" > /tmp/requirements.audit.txt
	uvx pip-audit -r /tmp/requirements.audit.txt --no-deps --disable-pip

web: ## Run the API on port 5001 (needs MongoDB, Redis and src/.settings.toml)
	PYTHONPATH=src uv run --no-sync uvicorn application.web.start:application --port 5001

worker: ## Run the background worker (arq)
	PYTHONPATH=src uv run --no-sync arq application.background.bootstrap.WorkerSettings

heartbeat: ## Run the periodic jobs
	PYTHONPATH=src uv run --no-sync python -m application.heartbeat.start

up: ## Start the self-hosted stack: the three processes, MongoDB and Redis (docs/SELF_HOSTING.md)
	$(SELFHOST) up --build

down: ## Stop the self-hosted stack
	$(SELFHOST) down
