include .devenv/devenv.mk
-include project.mk

# Keep project flags and command-line overrides for both the built-in targets
# and project recipes using $(COMPOSE) config.
ifeq ($(flavor COMPOSE),recursive)
define devenv_capture_compose
define devenv_compose
$(value COMPOSE)
endef
endef
$(eval $(devenv_capture_compose))
else
devenv_compose := $(COMPOSE)
endif
override COMPOSE = python3 .devenv/prepare.py compose $(devenv_compose) --devenv-args
