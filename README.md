# MDMA - Manage Digital Media Assets

Read-only media discovery, grouping and deterministic import planning.

- `src/mdma` - Python 3.11+ package with the `mdma` CLI (`scan`,
  `import --dry-run`). Real imports are provided by a later change and fail
  explicitly until then.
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

Development dependencies (`pytest`, `ruff`, `build`) are declared in
`pyproject.toml`; ExifTool is required for metadata-backed runs and is part
of the development container image.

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
