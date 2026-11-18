.DEFAULT_GOAL := tmux
COMPOSE = docker compose -f compose.yaml -f .local/compose.json

.PHONY: tmux shell up prepare build rebuild config stop down
prepare:
	python3 .devenv/prepare.py
up: prepare
	@image=$$($(COMPOSE) config --images dev) && \
		{ docker image inspect "$$image" >/dev/null 2>&1 || $(COMPOSE) build dev; } && \
		$(COMPOSE) up -d --no-build --pull never dev && \
		python3 .devenv/prepare.py --cleanup-x11 $(COMPOSE)
tmux: up
	$(COMPOSE) exec dev tmux new-session -A -s dev
shell: up
	$(COMPOSE) exec dev sh -c 'exec "$$SHELL" -i'
build: prepare
	$(COMPOSE) build dev
rebuild: prepare
	$(COMPOSE) build --pull --no-cache dev
config: prepare
	$(COMPOSE) config --quiet
stop down:
	$(COMPOSE) $@

.PHONY: openspec-init openspec-update
openspec-init: up
	$(COMPOSE) exec -T dev sh -ec 'openspec config set profile custom; openspec config set workflows "[\"propose\",\"explore\",\"apply\",\"verify\",\"sync\",\"archive\"]"; openspec init --scope project --no-animation --tools "$$OPENSPEC_TOOLS"'
openspec-update: up
	$(COMPOSE) exec -T dev openspec update
