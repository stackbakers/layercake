# Internal container targets: intentionally do not include the root Makefile.
.PHONY: check test test-plain

test: test-plain

test-plain:
	python -m unittest discover -s tests -t . -v

check: test-plain
	@for script in template/.devenv/entrypoint.sh template/.devenv/sandbox/install-host.sh tools/template-toolchain.sh tools/toolchain-entrypoint.sh; do 		sh -n "$$script" || exit; 	done
