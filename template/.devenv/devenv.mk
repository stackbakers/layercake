.DEFAULT_GOAL := tmux
COMPOSE = docker compose -f compose.yaml -f .local/compose.json

.PHONY: tmux shell up prepare build rebuild config stop down
# Preserve prerequisites added to prepare in project.mk. Each Compose action
# prepares its own settings again while holding the lock through the action.
up build rebuild config: prepare
prepare up build rebuild config:
	python3 .devenv/prepare.py $@ $(COMPOSE)
tmux: up
	$(COMPOSE) exec dev tmux new-session -A -s dev
shell: up
	$(COMPOSE) exec dev sh -c 'exec "$$SHELL" -i'
stop down:
	$(COMPOSE) $@

.PHONY: openspec-init openspec-update
openspec-init: up
	$(COMPOSE) exec -T dev sh -ec 'openspec config set profile custom; openspec config set workflows "[\"propose\",\"explore\",\"apply\",\"verify\",\"sync\",\"archive\"]"; openspec init --scope project --no-animation --tools "$$OPENSPEC_TOOLS"'
openspec-update: up
	$(COMPOSE) exec -T dev openspec update
