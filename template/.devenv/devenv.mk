.DEFAULT_GOAL := tmux
COMPOSE = docker compose -f compose.yaml -f .local/compose.json

.PHONY: tmux shell editor up prepare build rebuild config stop down
# Preserve prerequisites added to prepare in project.mk. Each Compose action
# prepares its own settings again while holding the lock through the action.
editor: START_ACTION = editor
editor: up
up build rebuild config: PREPARE_ACTION = prepare-before-compose
up build rebuild config: prepare

# An explicit prepare goal can run before it inherits PREPARE_ACTION.
# Built-in Compose goals check again after their project prerequisites.
DEVENV_COMPOSE_GOALS := up build rebuild config tmux shell editor openspec-init openspec-update
ifneq ($(filter $(DEVENV_COMPOSE_GOALS),$(MAKECMDGOALS)),)
ifeq ($(filter-out prepare $(DEVENV_COMPOSE_GOALS),$(MAKECMDGOALS)),)
prepare: PREPARE_ACTION = prepare-before-compose
endif
endif

# Read the final COMPOSE value after project.mk has been loaded.
.SECONDEXPANSION:
devenv_compose_inputs = $(shell python3 .devenv/prepare.py compose-inputs '$(subst ','"'"',$(COMPOSE))')
prepare: | $$(devenv_compose_inputs)
	python3 .devenv/prepare.py $(or $(PREPARE_ACTION),prepare) $(COMPOSE)
build rebuild config:
	python3 .devenv/prepare.py $@ $(COMPOSE)
up:
	python3 .devenv/prepare.py $(or $(START_ACTION),$(if $(filter editor,$(MAKECMDGOALS)),editor),up) $(COMPOSE)
tmux shell: up
	python3 .devenv/prepare.py $@ $(COMPOSE)
stop down:
	$(COMPOSE) $@

.PHONY: openspec-init openspec-update
openspec-init: up
	$(COMPOSE) exec -T dev sh -ec 'openspec config set profile custom; openspec config set workflows "[\"propose\",\"explore\",\"apply\",\"verify\",\"sync\",\"archive\"]"; openspec init --scope project --no-animation --tools "$$OPENSPEC_TOOLS"'
openspec-update: up
	$(COMPOSE) exec -T dev openspec update
