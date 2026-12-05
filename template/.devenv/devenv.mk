.DEFAULT_GOAL := mux

# project.mk may append extra Compose files and prerequisites.
ifneq ($(wildcard workspace.yaml),)
COMPOSE = docker compose --project-directory . -f .local/compose.json
else
COMPOSE = docker compose -f compose.yaml -f .local/compose.json
endif
override SCOPE := $(value SCOPE)
override LAYER := $(value LAYER)
override OUT := $(value OUT)
override SSH_AUTH_SOCK := $(value SSH_AUTH_SOCK)
override DEVENV_SSH_AGENT_RUNTIME_DIR := $(value DEVENV_SSH_AGENT_RUNTIME_DIR)
export SCOPE LAYER OUT SSH_AUTH_SOCK DEVENV_SSH_AGENT_RUNTIME_DIR

.PHONY: tmux mux shell editor up prepare build rebuild config stop down update release
editor: up
# Profile-aware actions prepare and use their model under the same runtime lock.
ifeq ($(wildcard workspace.yaml),)
up rebuild config: prepare
ifneq ($(SCOPE),team)
build: prepare
endif
endif

prepare:
	python3 .devenv/prepare.py prepare $(COMPOSE)
up build rebuild config:
	python3 .devenv/prepare.py $@ $(COMPOSE)
tmux mux shell:
	python3 .devenv/prepare.py $@ $(COMPOSE)
stop down update release:
	python3 .devenv/prepare.py $@ $(COMPOSE)
