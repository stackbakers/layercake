include template/infra/devenv.mk

# Freeze raw Make inputs before exporting them: dollar signs stay literal.
override NAME := $(value NAME)
override REF := $(value REF)
override OUT := $(value OUT)
override SOURCE := $(value SOURCE)
override SSH_AUTH_SOCK := $(value SSH_AUTH_SOCK)
export NAME REF OUT SOURCE SSH_AUTH_SOCK

bootstrap generate release check test test-plain:
	@sh tools/template-toolchain.sh $@

.PHONY: bootstrap generate release test test-plain check
