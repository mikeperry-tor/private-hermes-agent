.DEFAULT_GOAL := help
# The Compose command of the engine that CONTAINER_ENGINE selects (.env or the
# environment). An invalid selection prints its error and runs `false`.
COMPOSE = $(shell python3 scripts/deployment.py compose-command || echo false)

.PHONY: help \
	init build up down chat gateway backup restore \
	webapp-credentials webapp-rotate onion-address \
	x402_treazury-init x402_treazury-prepare x402_treazury-status x402_treazury-config \
	x402_treazury-config-diff x402_treazury-config-merge x402_treazury-config-reset \
	check-updates plugins skills skills-diff skills-reset \
	check check-pins test-build test webapp-test webapp-live-test onion-test onion-live-test \
	computer-use-test browser-use-test storage-test backup-test x402_treazury-test \
	plugins-test images-test hermes-ui-test library-curator-test podman-paths-test

# User-facing operator command index. Keep advanced build, development, and
# qualification targets in docs/development.md instead.
help:
	@echo "Stack lifecycle:"
	@echo "  make init                       # Create missing .env, webapp credentials, and local config"
	@echo "  make up                         # Initialize missing config, build enabled images, and start the stack"
	@echo "  make down                       # Stop and remove stack containers while preserving persistent data"
	@echo "  make chat                       # Open the Hermes terminal client against the running stack"
	@echo "  make backup                     # Back up stopped stack config, executor data, and named volumes"
	@echo "  make restore                    # Restore a stopped stack from backups/ (or BACKUP_FILE=...)"
	@echo ""
	@echo "WebApp and optional Tor onion ingress:"
	@echo "  make webapp-credentials         # Show webapp username and password path (creates missing credentials)"
	@echo "  make webapp-rotate              # Generate a new webapp password and revoke all sessions (apply with make up)"
	@echo "  make onion-address              # Create an offline onion identity or print its saved .onion URL"
	@echo ""
	@echo "Optional paid research APIs (x402_treazury):"
	@echo "  make x402_treazury-init         # Create the Zcash treasury wallet and print its shielded receive address"
	@echo "  make x402_treazury-prepare      # Fund the initial bootstrap wallet, warm catalogs, and connect MCP tools"
	@echo "  make x402_treazury-status       # Show treasury funding status and shielded receive address"
	@echo "  make x402_treazury-config       # Create an editable local copy of research_desk.toml (opt in)"
	@echo "  make x402_treazury-config-diff  # Compare local research_desk.toml against the packaged image default"
	@echo "  make x402_treazury-config-merge # Merge image default updates into local research_desk.toml and validate"
	@echo "  make x402_treazury-config-reset # Return to packaged image defaults (backs up edited local copy)"
	@echo ""
	@echo "Updates, plugins, and skills:"
	@echo "  make check-updates              # Check installed plugins and hub skills for updates (optional PROFILE=...)"
	@echo "  make plugins                    # Manage persistent Hermes plugins (running stack; optional PROFILE=...)"
	@echo "  make skills                     # Toggle Hermes skills interactively (running stack; optional PROFILE=...)"
	@echo "  make skills-diff                # Diff bundled skills against defaults (optional SKILL=..., PROFILE=...)"
	@echo "  make skills-reset               # Restore bundled skills to defaults (optional SKILL=..., PROFILE=...)"
	@echo ""
	@echo "Configuration:"
	@echo "  Engine override: CONTAINER_ENGINE=podman make <target> (or set CONTAINER_ENGINE in .env)"
	@echo "  Settings file:   edit .env (created from .env.example by make init), then run make down && make up"
	@echo "  Docs:            README.md (operator guide), docs/configuration.md, and docs/development.md"

# Stack lifecycle

init:
	python3 scripts/init-config.py

build:
	python3 scripts/stack.py build

up:
	python3 scripts/init-config.py --host-only
	python3 scripts/stack.py up

down:
	python3 scripts/stack.py down

chat: export PRIVATE_HERMES_CHAT_ARGS := $(value CHAT_ARGS)
chat:
	python3 scripts/stack.py chat

gateway: up

backup: export PRIVATE_HERMES_BACKUP_FILE := $(value BACKUP_FILE)
backup:
	python3 scripts/backup.py backup

restore: export PRIVATE_HERMES_BACKUP_FILE := $(value BACKUP_FILE)
restore:
	python3 scripts/backup.py restore

# WebApp and optional Tor onion ingress

webapp-credentials:
	python3 scripts/webapp-credentials.py

webapp-rotate:
	python3 scripts/webapp-credentials.py --rotate

onion-address:
	python3 scripts/onion_address.py

# Optional paid research APIs (x402_treazury)

x402_treazury-init:
	python3 scripts/x402_treazury.py init

x402_treazury-prepare:
	python3 scripts/x402_treazury.py prepare

x402_treazury-status:
	python3 scripts/x402_treazury.py status

x402_treazury-config:
	python3 scripts/x402_treazury.py config

x402_treazury-config-diff:
	python3 scripts/x402_treazury.py config-diff

x402_treazury-config-merge:
	python3 scripts/x402_treazury.py config-merge

x402_treazury-config-reset:
	python3 scripts/x402_treazury.py config-reset

# Updates, plugins, and skills

check-updates: export PRIVATE_HERMES_PROFILE := $(value PROFILE)
check-updates:
	python3 scripts/check-updates.py

plugins: export PRIVATE_HERMES_PROFILE := $(value PROFILE)
plugins:
	python3 scripts/plugins.py

skills: export PRIVATE_HERMES_PROFILE := $(value PROFILE)
skills:
	python3 scripts/skills.py config

skills-diff: export PRIVATE_HERMES_SKILL := $(value SKILL)
skills-diff: export PRIVATE_HERMES_PROFILE := $(value PROFILE)
skills-diff:
	python3 scripts/bundled_skills.py diff

skills-reset: export PRIVATE_HERMES_SKILL := $(value SKILL)
skills-reset: export PRIVATE_HERMES_PROFILE := $(value PROFILE)
skills-reset: export PRIVATE_HERMES_YES := $(value YES)
skills-reset:
	python3 scripts/bundled_skills.py reset

# Development and qualification

TEST_CHECK := $(if $(filter 1,$(SKIP_CHECK)),,check)
TEST_IMAGE_PREFIX ?= private-hermes-test
TEST_NETWORK_PREFIX := $(or $(NETWORK_PREFIX),10.203)

check:
	python3 -m unittest discover -s tests -p 'test_*.py'
	python3 scripts/stack.py config
	$(COMPOSE) -f compose.yaml -f compose.funnel.yaml config --quiet
	$(COMPOSE) -f compose.yaml -f compose.podman.yaml config --quiet
	$(COMPOSE) -f compose.yaml -f sidecars/library-curator/compose.yaml -f compose.podman.yaml config --quiet
	$(COMPOSE) -f compose.yaml -f compose.funnel.yaml -f compose.podman.yaml -f compose.podman.funnel.yaml config --quiet
	python3 -m compileall -q components scripts tests

check-pins:
	python3 scripts/check-pins.py

test-build:
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-test NETWORK_PREFIX=10.203 COMPUTER_USE_ENABLED=false $(COMPOSE) -f compose.yaml build tor teep hermes executor webapp-proxy x402_treazury
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-test NETWORK_PREFIX=10.203 COMPUTER_USE_ENABLED=true $(COMPOSE) -f compose.yaml build executor

TEST_SIDECAR_ENV = SIDECAR_INTEGRATIONS_ALLOWED_HOST_PORTS=none SIDECAR_INTEGRATIONS_LAN_ENDPOINTS=none ENABLED_SIDECARS=

test: $(TEST_CHECK)
	@if [ "$(SKIP_BUILD)" != "1" ]; then IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-test NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) $(COMPOSE) -f compose.yaml build tor teep hermes executor x402_treazury; fi
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-test NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) $(TEST_SIDECAR_ENV) python3 scripts/preflight.py private-hermes-test --skip-ports
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) python3 -u tests/smoke.py

webapp-test: $(TEST_CHECK)
	@if [ "$(SKIP_BUILD)" != "1" ]; then IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-webapp-test NETWORK_PREFIX=10.203 $(COMPOSE) -f compose.yaml build tor hermes executor webapp-proxy x402_treazury; fi
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-webapp-test NETWORK_PREFIX=10.203 $(TEST_SIDECAR_ENV) python3 scripts/preflight.py private-hermes-webapp-test --funnel --skip-ports
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) NETWORK_PREFIX=10.203 python3 -u tests/webapp_smoke.py

# Explicit public-network Tor image, outage, and recovery qualification.
webapp-live-test: $(TEST_CHECK)
	@if [ "$(SKIP_BUILD)" != "1" ]; then IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-webapp-test NETWORK_PREFIX=10.203 $(COMPOSE) -f compose.yaml build tor hermes executor webapp-proxy x402_treazury; fi
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-webapp-test NETWORK_PREFIX=10.203 $(TEST_SIDECAR_ENV) python3 scripts/preflight.py private-hermes-webapp-test --funnel --skip-ports
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) NETWORK_PREFIX=10.203 python3 -u tests/webapp_smoke.py --live-egress

onion-test: $(TEST_CHECK)
	@if [ "$(SKIP_BUILD)" != "1" ]; then IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-onion-test NETWORK_PREFIX=10.203 $(COMPOSE) -f compose.yaml build tor hermes executor webapp-proxy x402_treazury; fi
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-onion-test NETWORK_PREFIX=10.203 $(TEST_SIDECAR_ENV) python3 scripts/preflight.py private-hermes-onion-test --funnel --skip-ports
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) NETWORK_PREFIX=10.203 python3 -u tests/onion_smoke.py

# Explicitly publishes a temporary authenticated onion service for qualification.
onion-live-test: $(TEST_CHECK)
	@if [ "$(SKIP_BUILD)" != "1" ]; then IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-onion-test NETWORK_PREFIX=10.203 $(COMPOSE) -f compose.yaml build tor hermes executor webapp-proxy x402_treazury; fi
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-onion-test NETWORK_PREFIX=10.203 $(TEST_SIDECAR_ENV) python3 scripts/preflight.py private-hermes-onion-test --funnel --skip-ports
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) NETWORK_PREFIX=10.203 python3 -u tests/onion_smoke.py --live

computer-use-test: $(TEST_CHECK)
	@if [ "$(SKIP_BUILD)" != "1" ]; then IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-computer-use-test COMPUTER_USE_ENABLED=true NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) $(COMPOSE) -f compose.yaml build tor teep hermes executor x402_treazury; fi
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-computer-use-test COMPUTER_USE_ENABLED=true NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) $(TEST_SIDECAR_ENV) python3 scripts/preflight.py private-hermes-computer-use-test --skip-ports
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) COMPUTER_USE_ENABLED=true python3 -u tests/computer_use_smoke.py

browser-use-test: $(TEST_CHECK)
	@if [ "$(SKIP_BUILD)" != "1" ]; then IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-browser-use-test COMPUTER_USE_ENABLED=true NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) $(COMPOSE) -f compose.yaml build tor teep hermes executor x402_treazury; fi
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-browser-use-test COMPUTER_USE_ENABLED=true NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) $(TEST_SIDECAR_ENV) python3 scripts/preflight.py private-hermes-browser-use-test --skip-ports
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) COMPUTER_USE_ENABLED=true python3 -u tests/browser_use_smoke.py

storage-test: $(TEST_CHECK)
	@if [ "$(SKIP_BUILD)" != "1" ]; then IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-storage-test NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) $(COMPOSE) -f compose.yaml build tor hermes x402_treazury; fi
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) python3 -u tests/storage_smoke.py

backup-test: $(TEST_CHECK)
	@if [ "$(SKIP_BUILD)" != "1" ]; then IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-backup-test NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) $(COMPOSE) -f compose.yaml build hermes; fi
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) python3 -u tests/backup_smoke.py

x402_treazury-test: $(TEST_CHECK)
	@if [ "$(SKIP_BUILD)" != "1" ]; then IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-x402-treazury-test NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) $(COMPOSE) -f compose.yaml build tor teep hermes executor x402_treazury; fi
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-x402-treazury-test NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) $(TEST_SIDECAR_ENV) python3 scripts/preflight.py private-hermes-x402-treazury-test --skip-ports
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) python3 -u tests/x402_treazury_smoke.py

plugins-test: $(TEST_CHECK)
	@if [ "$(SKIP_BUILD)" != "1" ]; then IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-plugins-test NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) $(COMPOSE) -f compose.yaml build tor hermes x402_treazury; fi
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-plugins-test NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) $(TEST_SIDECAR_ENV) python3 scripts/preflight.py private-hermes-plugins-test --skip-ports
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) python3 -u tests/plugins_smoke.py

images-test: $(TEST_CHECK)
	@if [ "$(SKIP_BUILD)" != "1" ]; then IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-images-test NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) $(COMPOSE) -f compose.yaml build hermes; fi
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) python3 -u tests/images_smoke.py

hermes-ui-test: $(TEST_CHECK)
	python3 -u tests/hermes_ui.py

library-curator-test: $(TEST_CHECK)
	@if [ "$(SKIP_BUILD)" != "1" ]; then IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-curator-test NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) $(COMPOSE) -f compose.yaml build tor teep hermes executor; fi
	@if [ "$(SKIP_BUILD)" != "1" ]; then IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-curator-test NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) $(COMPOSE) -f compose.yaml -f sidecars/bibliotheque/compose.yaml -f sidecars/library-curator/compose.yaml build --build-arg BIBLIOTHEQUE_REMOTE_EMBEDDINGS=1 bibliotheque library-curator; fi
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) COMPOSE_PROJECT_NAME=private-hermes-curator-test NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) $(TEST_SIDECAR_ENV) python3 scripts/preflight.py private-hermes-curator-test --skip-ports
	IMAGE_PREFIX=$(TEST_IMAGE_PREFIX) NETWORK_PREFIX=$(TEST_NETWORK_PREFIX) python3 -u tests/library_curator_smoke.py

# Forbidden-path test of a running stack on Podman (make up first).
podman-paths-test:
	bash tests/podman_paths_smoke.sh
