# MDMA - Manage Digital Media Assets

Media discovery, grouping, deterministic import planning and verified
local imports.

- `src/mdma` - Python 3.11+ package and the `mdma` CLI. `scan` and
  `import --dry-run` plan without writes; `init-target`, `doctor`, `import`,
  `status` and `resume` provide verified imports with durable receipts and
  crash recovery. `docs/mdma-cli.md` documents every command.
- `legacy/mdma.sh` - the historical shell implementation, preserved
  byte-for-byte and never installed or invoked as a fallback.
- `docs/profile-schema.md` - TOML profile schema, precedence and validation.
- `docs/mdma-cli.md` - commands, exit codes, fallback paths, sidecar rules,
  time overrides and the documented sample plan.
- `fixtures/` - synthetic sample plan plus fixture policy documentation.

## Development

```
make init         # create .env from the example (never overwrites)
make bootstrap    # .venv with dev extras
make bootstrap-desktop
make test         # pytest suite (or: make test-plain for stdlib unittest)
make lint         # ruff
make build-package
make check        # lint + tests + compileall
```

Development dependencies (`pytest`, `ruff`, `build`, `jsonschema`) are declared in
`pyproject.toml`; ExifTool is required for metadata-backed runs and is part
of the development container image.

`docker-compose.yml` starts the base container without Docker socket or KVM
access. The VS Code devcontainer explicitly adds `docker-compose.dev.yml`
for Docker access through the socket proxy. To select the same setup from
the host, run:

```sh
make DOCKER_ACCESS=1 up
```

Ordinary `make up` omits the Docker socket override. Use `DOCKER_ACCESS=1`
also when recreating the VS Code container (`make DOCKER_ACCESS=1 recreate`).
Both variants require the [host sandbox setup](infra/security/README.md).

The optional VM controller uses `docker-compose.controller.yml` instead of
the dev override; see `docs/test-environments.md` for its device, group and
persistent-storage configuration.

### Test environments

Integration suites and their environments (strict runner, evidence
reports, disposable SSH/NFS/VM environments, desktop preparation) are
documented in `docs/test-environments.md`. `make test-env SUITE=<suite>`
prints the read-only prerequisite report for a suite; `make test-core`,
`make test-ssh`, `make test-ssh-remote`, `make test-nfs`,
`make test-powerloss`, `make test-dbus` and `make test-desktop` run the
suites with strict, distinct nonzero outcomes for unavailable
environments, missing feature implementations and incomplete checklists.

Planning is read-only: `scan` and `import --dry-run` never write to the
source, the target or any import state.
