DOCKER_CMD      ?= docker
export DOCKER_CMD
CONTAINER_SHELL ?= zsh
TMUX            ?= tmux
export CONTAINER_SHELL TMUX
PYTHON          ?= python3

.DEFAULT_GOAL := build

all: build

build:
	python3 infra/dev-container.py build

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

.PHONY: all build up recreate stop host-check down config shell tmux test test-plain lint build-package check
