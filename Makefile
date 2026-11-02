DOCKER_CMD      ?= docker
export DOCKER_CMD
# Explicit opt-in for the host Docker socket (also selected by VS Code).
DOCKER_ACCESS   ?= 0
export DOCKER_ACCESS
CONTAINER_SHELL ?= zsh
TMUX            ?= tmux
export CONTAINER_SHELL TMUX
export TZ TERM VTE_VERSION DISPLAY

PYTHON          ?= $(shell if [ -x .venv/bin/python ]; then echo .venv/bin/python; else echo python3; fi)

.DEFAULT_GOAL := build

all: build

build:
	python3 infra/dev-container.py build

rebuild:
	python3 infra/dev-container.py rebuild

up: build
	python3 infra/dev-container.py up

recreate: build
	python3 infra/dev-container.py up --recreate

stop:
	python3 infra/dev-container.py stop

host-check:
	python3 infra/dev-container.py check-host

down:
	python3 infra/dev-container.py down

config:
	python3 infra/dev-container.py config

shell:
	python3 infra/dev-container.py shell

tmux:
	python3 infra/dev-container.py tmux

# --- initialization and Python environments -------------------------------

# Create .env from the secret-free example without ever overwriting an
# existing configuration, then validate the required values through Docker
# Compose (which reports invalid values with actionable diagnostics).
init:
	@if [ -e .env ]; then \
		echo "init: .env already exists; leaving it unchanged."; \
	else \
		cp .env.example .env; \
		echo "init: created .env from .env.example"; \
	fi
	@if command -v $(DOCKER_CMD) >/dev/null 2>&1; then \
		$(MAKE) --no-print-directory config \
		&& echo "init: compose configuration is valid" \
		|| (echo "init: compose configuration is invalid; fix the reported value in .env" >&2; exit 1); \
	else \
		echo "init: $(DOCKER_CMD) not found; skipped compose validation (run 'make config' where docker is available)"; \
	fi

# Dependencies for the template's own tests; applications define their own setup.
bootstrap:
	python3 -m venv .venv
	.venv/bin/python -m pip install -r requirements-dev.txt

test: test-plain

test-plain:
	$(PYTHON) -m unittest discover -s tests -t . -v

check: test-plain
	sh -n infra/entrypoint.sh infra/docker-session.sh

.PHONY: all init build rebuild up recreate stop host-check down config shell tmux bootstrap test test-plain check
