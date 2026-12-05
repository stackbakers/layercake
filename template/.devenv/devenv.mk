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
# Keep external path values literal while allowing project.mk to assign defaults or overrides.
ifeq ($(origin SSH_AUTH_SOCK),environment)
SSH_AUTH_SOCK := $(value SSH_AUTH_SOCK)
else ifneq ($(filter command override,$(origin SSH_AUTH_SOCK)),)
override SSH_AUTH_SOCK := $(value SSH_AUTH_SOCK)
endif
ifeq ($(origin DEVENV_SSH_AGENT_RUNTIME_DIR),environment)
DEVENV_SSH_AGENT_RUNTIME_DIR := $(value DEVENV_SSH_AGENT_RUNTIME_DIR)
else ifneq ($(filter command override,$(origin DEVENV_SSH_AGENT_RUNTIME_DIR)),)
override DEVENV_SSH_AGENT_RUNTIME_DIR := $(value DEVENV_SSH_AGENT_RUNTIME_DIR)
endif
export SCOPE LAYER OUT SSH_AUTH_SOCK DEVENV_SSH_AGENT_RUNTIME_DIR

.PHONY: tmux mux shell editor up prepare build rebuild config stop down update release
editor: up
# Profile-aware actions prepare and use their model under the same runtime lock.
ifeq ($(wildcard workspace.yaml),)
up rebuild config: prepare
# Keep legacy prerequisites of up. Entry handles startup and relay selection under one lock.
tmux mux shell: devenv_defer_up := $(if $(filter up editor,$(MAKECMDGOALS)),,1)
tmux mux shell: up
ifneq ($(SCOPE),team)
build: prepare
endif
endif

prepare:
	python3 .devenv/prepare.py prepare $(COMPOSE)
up:
	$(if $(devenv_defer_up),@:,python3 .devenv/prepare.py $@ $(COMPOSE))
build rebuild config:
	python3 .devenv/prepare.py $@ $(COMPOSE)
tmux mux shell:
	python3 .devenv/prepare.py $@ $(COMPOSE)
stop down update release:
	python3 .devenv/prepare.py $@ $(COMPOSE)
