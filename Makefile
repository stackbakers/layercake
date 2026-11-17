override NAME := $(value NAME)
override REF := $(value REF)
override OUT := $(value OUT)
override SOURCE := $(value SOURCE)
override VARIANT := $(value VARIANT)
override COMPONENTS := $(value COMPONENTS)
override CUSTOM_IMAGE := $(value CUSTOM_IMAGE)
override SSH_AUTH_SOCK := $(value SSH_AUTH_SOCK)
override COMPONENT_ROOT := $(value COMPONENT_ROOT)
export NAME REF OUT SOURCE VARIANT COMPONENTS CUSTOM_IMAGE SSH_AUTH_SOCK COMPONENT_ROOT
.PHONY: bootstrap generate release check test test-plain
bootstrap generate release check test test-plain:
	@sh tools/template-toolchain.sh $@
