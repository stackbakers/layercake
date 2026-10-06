DOCKER_CMD      ?= docker
export DOCKER_CMD
CONTAINER_SHELL ?= zsh
TMUX            ?= tmux
export CONTAINER_SHELL TMUX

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

.PHONY: all build up recreate stop host-check down config shell tmux
