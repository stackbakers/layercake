DOCKER_CMD      ?= docker
export DOCKER_CMD
CONTAINER_SHELL ?= zsh
TMUX            ?= tmux
export CONTAINER_SHELL TMUX

.DEFAULT_GOAL := build

all: build

init:
	@sh infra/init.sh

ensure-env:
	@sh infra/init.sh --ensure

build: ensure-env
	python3 infra/dev-container.py build

rebuild: ensure-env
	python3 infra/dev-container.py rebuild

up: build
	python3 infra/dev-container.py up

recreate: build
	python3 infra/dev-container.py up --recreate

stop: ensure-env
	python3 infra/dev-container.py stop

host-check:
	python3 infra/dev-container.py check-host

down: ensure-env
	python3 infra/dev-container.py down

config: ensure-env
	python3 infra/dev-container.py config

shell: ensure-env
	python3 infra/dev-container.py shell

tmux: ensure-env
	python3 infra/dev-container.py tmux

.PHONY: all init ensure-env build rebuild up recreate stop host-check down config shell tmux
