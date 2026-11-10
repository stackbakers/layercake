# Internal container targets: intentionally do not include the root Makefile.
.PHONY: check test test-plain

test: test-plain

test-plain:
	python -m unittest discover -s tests -t . -v

check: test-plain
	sh -n infra/entrypoint.sh infra/docker-session.sh tools/template-toolchain.sh tools/toolchain-entrypoint.sh
