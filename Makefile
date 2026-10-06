DOCKER_CMD      ?= docker
COMPOSE_CMD     := $(DOCKER_CMD) compose -f docker-compose.yml
DEV_SERVICE     := dev-project
CONTAINER_SHELL ?= zsh
TMUX            ?= tmux

.DEFAULT_GOAL := build

all: build

init: .env

.env:
	cp .env.example .env

build: init
	$(COMPOSE_CMD) build $(DEV_SERVICE)

up: build
	$(COMPOSE_CMD) up -d $(DEV_SERVICE)

down: init
	$(COMPOSE_CMD) down

config: init
	$(COMPOSE_CMD) config --quiet

shell: init
	$(COMPOSE_CMD) exec -e TERM="$(TERM)" $(DEV_SERVICE) $(CONTAINER_SHELL)

tmux: init
	$(COMPOSE_CMD) exec -e TERM="$(TERM)" $(DEV_SERVICE) $(TMUX) new-session -A -s dev-project

.PHONY: all init build up down config shell tmux
