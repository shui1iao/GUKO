.PHONY: init build up down restart logs check

# Follow the layout already on disk (same rule as install.sh). To use your own:
#   make up COMPOSE_YML=docker-compose.yml
COMPOSE_YML ?= $(if $(wildcard data/servers.json),docker-compose.example.yml,$(if $(wildcard servers.json),docker-compose.legacy.example.yml,docker-compose.example.yml))
COMPOSE = docker compose -f $(COMPOSE_YML)
LOCAL_IMAGE = guko:local

init:
	bash install.sh

build:
	docker build -f telegram-bot/Dockerfile -t $(LOCAL_IMAGE) .

# Builds this checkout and runs it. It never pulls or runs the released image.
up: build
	GUKO_IMAGE=$(LOCAL_IMAGE) $(COMPOSE) up -d --pull never

down:
	$(COMPOSE) down

restart:
	$(COMPOSE) restart

logs:
	$(COMPOSE) logs -f --tail=200

check:
	@set -e; for f in *.sh scripts/*.sh; do bash -n "$$f"; done
	python3 -m py_compile $$(cat scripts/runtime_modules.txt) scripts/*.py telegram-bot/*.py telegram-bot/tools/*.py optional/*.py
	@if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then bash scripts/security-scan.sh; else echo 'Not a Git checkout; secret scan of tracked files skipped'; fi
