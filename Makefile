include template/infra/devenv.mk

# Freeze raw Make inputs before exporting them: dollar signs stay literal.
override NAME := $(value NAME)
override REF := $(value REF)
override OUT := $(value OUT)
override SOURCE := $(value SOURCE)
export NAME REF OUT SOURCE

bootstrap generate release check test test-plain:
	@sh tools/template-toolchain.sh $@

.PHONY: bootstrap generate release test test-plain check
