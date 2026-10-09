# Tasks

Implementation prerequisites: `audit-imported-media`. Read their implemented contracts before starting; planning status does not satisfy this prerequisite. All tasks below are implementation work, not completed by artifact creation.

## 1. Transport and protocol

- [x] 1.1 Implement SSH profile validation, strict host-key checking, host aliases and noninteractive agent use; verify unknown/changed host keys and unavailable credentials fail explicitly.
- [x] 1.2 Implement one reviewed POSIX argument encoder and framed remote response parser; verify real bash/zsh tests for quotes, newlines, leading dashes, byte paths and command-substitution text.
- [x] 1.3 Implement bounded subprocess streaming with concurrent stderr draining, connection liveness and cancellation; verify large transfers cannot deadlock pipes or invent verification progress.
- [x] 1.4 Document mandatory remote utilities and the absence of a helper installation; verify capability diagnostics identify each missing operation.

## 2. Remote target contract

- [x] 2.1 Implement remote read-only probes, target initialization and listing/stat/receipt reads; verify all backend contract methods work against an isolated real SSH server.
- [x] 2.2 Implement exclusive remote writes, server file/directory synchronization and full hashes; verify successful sending alone cannot pass corrupted-server-content tests.
- [x] 2.3 Implement no-replace remote publication and durable receipts; verify concurrent destination creation and receipt persistence failures preserve data and withhold confirmation.
- [x] 2.4 Run import, index-target, verify and eligible over SSH; verify each reuses the core group/evidence semantics.

## 3. Disconnect recovery and acceptance

- [x] 3.1 Implement per-attempt ownership/completion tracking and ambiguous-result reconciliation; verify disconnects after write, publication and receipt creation cause no unsafe reuse.
- [x] 3.2 Implement conservative cleanup when a remote writer may survive; verify uncertain/live attempts are retained and source access lifetime is tracked separately.
- [x] 3.3 Add a real OpenSSH test fixture with generated keys/known_hosts and required utilities without mdma/Python/rsync prerequisites; verify the shared backend suite on it.
- [x] 3.4 Document SSH setup, recovery and trust assumptions; verify a complete fixture import/audit and record authentication/disconnection acceptance results.

## Acceptance results (2026-10-09)

Recorded from the fixture suite (`tests/test_ssh_target.py`, `tests/test_ssh_quoting.py`, `tests/test_ssh_protocol.py`) run against a real OpenSSH 10.0 server started by `tests/ssh_fixture.py` on an unprivileged localhost port with generated host/user keys and an isolated `known_hosts`:

* Authentication: unknown host key refused before any source byte is sent; changed host key refused; unavailable credentials fail with the SSH message and no prompt; the profile rejects option-like host/user values.
* Complete fixture flow: `import`, `index-target`, `verify` and `eligible` succeed over SSH with intact bytes on the server, and `resume`/`doctor`/`init-target` rebuild the remote backend from the saved configuration.
* Disconnection: a lost acknowledgement after write, publication and receipt creation produces an indeterminate result (never success); the affected attempt is retained and cannot be reused, while a published file or durable receipt is reconciled by a fresh read.
* Cleanup: only owned attempts with a proven writer exit are removed; foreign, unreleased or ambiguous attempts are reported and left untouched.
* Capability diagnostics: a server whose PATH exposes only a shell reports every missing mandatory utility by name and never installs a helper.

