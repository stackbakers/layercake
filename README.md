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
make test        # pytest suite (or: make test-plain for stdlib unittest)
make lint        # ruff
make build-package
make check       # lint + tests + compileall
```

Development dependencies (`pytest`, `ruff`, `build`) are declared in
`pyproject.toml`; ExifTool is required for metadata-backed runs and is part
of the development container image.

Planning is read-only: `scan` and `import --dry-run` never write to the
source, the target or any import state.
