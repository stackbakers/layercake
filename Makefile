DOCKER_CMD      ?= docker
COMPOSE_CMD     := $(DOCKER_CMD) compose -f docker-compose.yml
DEV_SERVICE     = $(shell sed -n 's/^  \([a-z0-9][a-z0-9_-]*\):$$/\1/p' docker-compose.yml | head -n 1)
CONTAINER_SHELL ?= zsh
TMUX            ?= tmux

.DEFAULT_GOAL := build

all: build

init:
	@sh infra/init.sh

ensure-env:
	@sh infra/init.sh --ensure

build: ensure-env
	$(COMPOSE_CMD) build $(DEV_SERVICE)

up: build
	$(COMPOSE_CMD) up -d $(DEV_SERVICE)

down: ensure-env
	$(COMPOSE_CMD) down

config: ensure-env
	$(COMPOSE_CMD) config --quiet

shell: ensure-env
	$(COMPOSE_CMD) exec -e TERM="$(TERM)" $(DEV_SERVICE) $(CONTAINER_SHELL)

tmux: ensure-env
	$(COMPOSE_CMD) exec -e TERM="$(TERM)" $(DEV_SERVICE) $(TMUX) new-session -A -s docker

.PHONY: all init ensure-env build up down config shell tmux
