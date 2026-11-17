PYTHON ?= python3
.DEFAULT_GOAL := build
.PHONY: init build rebuild up stop recreate down config shell tmux exec host-check
init build rebuild up stop recreate down config shell tmux host-check:
	@$(PYTHON) infra/dev-container.py $@
# Use the Python entry with -- COMMAND for exact argument boundaries.
exec:
	@$(PYTHON) infra/dev-container.py exec -- $(CMD)
