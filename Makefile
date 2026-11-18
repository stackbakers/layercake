override NAME := $(value NAME)
override REF := $(value REF)
override OUT := $(value OUT)
override SOURCE := $(value SOURCE)
override VARIANT := $(value VARIANT)
override SSH_AUTH_SOCK := $(value SSH_AUTH_SOCK)
export NAME REF OUT SOURCE VARIANT SSH_AUTH_SOCK
.PHONY: bootstrap generate release check test test-plain
bootstrap generate release check test test-plain:
	@sh tools/template-toolchain.sh $@
