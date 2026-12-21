.PHONY: install help dev dev-backend dev-frontend run serve serve-bg serve-off migrate migrate-new test test-e2e lint fmt build-frontend clean export import

BACKEND_DIR := backend
FRONTEND_DIR := frontend
UVICORN := uv run python -m uvicorn
LABO_BACKEND_PORT ?= 8000
TAILSCALE_HTTPS_PORT ?= 443
# Long-lived SSE connections otherwise block shutdown until a second Ctrl-C.
GRACEFUL := --timeout-graceful-shutdown 2

# Read LABO_DATA_DIR from backend/.env if it exists, default to backend/data
-include $(BACKEND_DIR)/.env
LABO_DATA_DIR ?= $(BACKEND_DIR)/data

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-15s\033[0m %s\n", $$1, $$2}'

# Homebrew's JDK is not registered with macOS by default.
export JAVA_HOME ?= $(firstword $(wildcard /opt/homebrew/opt/openjdk/libexec/openjdk.jdk/Contents/Home /usr/local/opt/openjdk/libexec/openjdk.jdk/Contents/Home))

install: ## Build Molsketch and install frontend dependencies
	test -f molsketch-cljs/package.json || git submodule update --init molsketch-cljs
	cd molsketch-cljs && npm ci && npm run build:react
	cd $(FRONTEND_DIR) && bun install --frozen-lockfile

dev: ## Run backend + frontend dev servers
	@set -e; \
	trap 'kill 0' INT TERM EXIT; \
	$(MAKE) dev-backend & \
	$(MAKE) dev-frontend & \
	wait

dev-backend: ## Run backend dev server with reload
	cd $(BACKEND_DIR) && $(UVICORN) app.main:app --reload --timeout-graceful-shutdown 1 --host 127.0.0.1 --port 8000

dev-frontend: ## Run frontend dev server
	cd $(FRONTEND_DIR) && MOLSKETCH_DIR="$(abspath $(MOLSKETCH_DIR))" bun run --bun dev -- --host 127.0.0.1 --port 5173

run: ## Run backend server (production)
	cd $(BACKEND_DIR) && $(UVICORN) app.main:app --host 127.0.0.1 --port 8000 $(GRACEFUL)

build-frontend: install ## Build frontend static bundle
	cd $(FRONTEND_DIR) && bun run --bun build

serve: ## Run server and expose over HTTPS via Tailscale
	@tailscale serve --bg --https=$(TAILSCALE_HTTPS_PORT) http://127.0.0.1:$(LABO_BACKEND_PORT)
	@trap 'tailscale serve --bg --https=$(TAILSCALE_HTTPS_PORT) off' EXIT; \
	trap 'exit 130' INT; trap 'exit 143' TERM; \
	cd $(BACKEND_DIR) && $(UVICORN) app.main:app --host 127.0.0.1 --port $(LABO_BACKEND_PORT) $(GRACEFUL)

serve-dev: ## Serve dev servers over Tailscale with auto-reload
	@tailscale serve --bg --https=443 http://127.0.0.1:5173
	@trap 'tailscale serve --bg off' INT TERM EXIT; \
	$(MAKE) dev; \
	wait

migrate: ## Run database migrations
	cd $(BACKEND_DIR) && uv run alembic upgrade head

migrate-new: ## Create a new migration (usage: make migrate-new msg="description")
	cd $(BACKEND_DIR) && uv run alembic revision --autogenerate -m "$(msg)"

test: ## Run backend tests
	cd $(BACKEND_DIR) && uv run --extra dev pytest -v

test-e2e: build-frontend ## Run browser end-to-end tests (isolated server + temp data dir)
	cd $(BACKEND_DIR) && uv run --extra dev --extra e2e pytest e2e -v

lint: ## Lint backend code
	cd $(BACKEND_DIR) && uvx ruff check .

fmt: ## Format backend code
	cd $(BACKEND_DIR) && uvx ruff format .

export: ## Export data to archive (usage: make export file=backup.tar.gz)
	@tar -caf $(file) -C $(LABO_DATA_DIR) .
	@echo "Exported $(LABO_DATA_DIR) → $(file)"

clean: ## Remove generated files (build artifacts, venv, node_modules; data is preserved)
	rm -rf $(BACKEND_DIR)/.venv $(FRONTEND_DIR)/dist $(FRONTEND_DIR)/node_modules molsketch-cljs/target/react molsketch-cljs/node_modules

import: ## Import data from archive (usage: make import file=backup.tar.gz)
	@if [ -f "$(LABO_DATA_DIR)/labo.db" ] || [ -d "$(LABO_DATA_DIR)/storage" ]; then \
		printf "Data already exists in $(LABO_DATA_DIR). Overwrite? [y/N] "; \
		read ans; \
		[ "$$ans" = "y" ] || [ "$$ans" = "Y" ] || { echo "Aborted."; exit 1; }; \
	fi
	@mkdir -p $(LABO_DATA_DIR)
	@tar -xaf $(file) -C $(LABO_DATA_DIR)
	@echo "Imported $(file) → $(LABO_DATA_DIR)"
