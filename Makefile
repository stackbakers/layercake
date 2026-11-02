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
DESKTOP_PYTHON  ?= $(shell if [ -x .venv-desktop/bin/python ]; then echo .venv-desktop/bin/python; else echo python3; fi)
SUITE           ?= core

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

# Core development environment: an isolated .venv with the existing dev extras.
bootstrap:
	python3 -m venv .venv
	.venv/bin/python -m pip install -e '.[dev]'

# Desktop-related checks run in a second interpreter built on the
# distribution Python with system-site-packages so Gio (python3-gi) is
# importable. The core package is installed editable; dev extras and
# runtime desktop dependencies stay out of the core environment.
bootstrap-desktop:
	python3 -m venv --system-site-packages .venv-desktop
	.venv-desktop/bin/python -m pip install -e .

# Non-root localhost SSH authentication smoke test for the rebuilt image.
smoke-ssh:
	./infra/smoke-ssh.sh

# --- test environments (see docs/test-environments.md) ---------------------
# `test-env` is a read-only prerequisite report and never acceptance.
# `test-core` is the general development run (skips reported, allowed).
# The other suites are mandatory acceptance: missing prerequisites,
# missing feature implementations, class-level skips or incomplete
# manual checklists fail with distinct nonzero exit codes.

TESTENV_RUN := PYTHONPATH=scripts$(if $(PYTHONPATH),:$(PYTHONPATH)) $(PYTHON) -m testenv.cli

test-env:
	$(TESTENV_RUN) readiness $(SUITE)

test-core:
	$(TESTENV_RUN) run core

test-ssh:
	$(TESTENV_RUN) run ssh

test-ssh-remote:
	$(TESTENV_RUN) run ssh-remote

test-nfs:
	$(TESTENV_RUN) run nfs

test-powerloss:
	$(TESTENV_RUN) run powerloss

# Explicit external provisioning; never part of ordinary container startup.
vm-provision:
	MDMA_VM_STATE="$(abspath $(MDMA_VM_STATE))" PYTHONPATH=scripts $(PYTHON) -m testenv.vm_provision provision

vm-stop:
	MDMA_VM_STATE="$(abspath $(MDMA_VM_STATE))" PYTHONPATH=scripts $(PYTHON) -m testenv.vm_provision stop

test-vm-nfs:
	MDMA_NFS_ENVIRONMENT="$(abspath $(MDMA_VM_STATE))/nfs-environment.json" $(MAKE) test-nfs

test-vm-powerloss:
	MDMA_VM_STATE="$(abspath $(MDMA_VM_STATE))" MDMA_VM_ENVIRONMENT="$(abspath $(MDMA_VM_STATE))/powerloss-environment.json" $(MAKE) test-powerloss

test-dbus:
	$(TESTENV_RUN) run dbus

test-desktop:
	$(TESTENV_RUN) run desktop

# --- mdma package checks (run inside the container via `make shell`, or on
# any host that has the optional dev dependencies installed) ---

export PYTHONPATH := src$(if $(PYTHONPATH),:$(PYTHONPATH))

test:
	$(PYTHON) -m pytest -q

test-plain:
	$(PYTHON) -m unittest discover -s tests -t . -v

lint:
	$(PYTHON) -m ruff check src tests

build-package:
	$(PYTHON) -m build

check: lint test
	$(PYTHON) -m compileall -q src/mdma

.PHONY: all init build rebuild up recreate stop host-check down config shell tmux bootstrap bootstrap-desktop smoke-ssh test-env test-core test-ssh test-ssh-remote test-nfs test-powerloss test-dbus test-desktop test test-plain lint build-package check vm-provision vm-stop test-vm-nfs test-vm-powerloss
