include template/infra/devenv.mk

# Dependencies for the template's own tests; applications define their own setup.
bootstrap:
	python3 -m venv .venv
	.venv/bin/python -m pip install -r requirements-dev.txt

test: test-plain

test-plain:
	$(PYTHON) -m unittest discover -s tests -t . -v

check: test-plain
	sh -n infra/entrypoint.sh infra/docker-session.sh

.PHONY: all init build rebuild up recreate stop host-check down config shell tmux bootstrap test test-plain check
