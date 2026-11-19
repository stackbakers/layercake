.DEFAULT_GOAL := tmux
COMPOSE = docker compose -f compose.yaml -f .local/compose.json
devenv_compose = $(COMPOSE)

.PHONY: tmux shell editor up prepare build rebuild config stop down
# Preserve prerequisites added to prepare in project.mk. Each Compose action
# prepares its own settings again while holding the lock through the action.
editor: START_ACTION = editor
editor: up
up build rebuild config: prepare

ifeq ($(strip $(MAKECMDGOALS)),prepare)
devenv_prepare_action := prepare
else
devenv_prepare_action := prepare-before-compose
endif

prepare:
	python3 .devenv/prepare.py $(devenv_prepare_action) $(devenv_compose)
build rebuild config:
	python3 .devenv/prepare.py $@ $(devenv_compose)
up:
	python3 .devenv/prepare.py $(or $(START_ACTION),$(if $(filter editor,$(MAKECMDGOALS)),editor),up) $(devenv_compose)
tmux shell: up
	python3 .devenv/prepare.py $@ $(devenv_compose)
stop down:
	$(devenv_compose) $@

.PHONY: openspec-init openspec-update
openspec-init: up
	$(devenv_compose) exec -T dev sh -ec 'openspec config set profile custom; openspec config set workflows "[\"propose\",\"explore\",\"apply\",\"verify\",\"sync\",\"archive\"]"; openspec init --scope project --no-animation --tools "$$OPENSPEC_TOOLS"'
openspec-update: up
	$(devenv_compose) exec -T dev openspec update
