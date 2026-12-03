## 1. Implementation

- [x] 1.1 Ship the tested security profiles, provenance and host installer.
- [x] 1.2 Integrate selection, Compose startup, targeted Engine path masks and startup diagnostics.
- [x] 1.3 Document host prerequisites, portable startup and sandbox verification commands.
- [x] 1.4 Provide live acceptance using a generated workspace and a pinned Codex fixture.

## 2. Verification

- [x] 2.1 Check mode selection, security options, path masks and concurrent Engine requests locally.
- [x] 2.2 Ran `make check` with 123 tests and four optional Docker tests skipped. Strict OpenSpec validation passed.
- [x] 2.3 `make acceptance-sandbox` tests Bubblewrap, Codex filesystem protection, service isolation and normal workspace entry points live.
- [x] 2.4 Check Docker variables for Compose, an explicit probe user and editor hooks on external container recreation. Live acceptance confirms hook failure when procfs exceptions are missing and successful recovery.
