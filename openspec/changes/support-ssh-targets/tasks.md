# Tasks

Implementation prerequisites: `audit-imported-media`. Read their implemented contracts before starting; planning status does not satisfy this prerequisite. All tasks below are implementation work, not completed by artifact creation.

## 1. Transport and protocol

- [ ] 1.1 Implement SSH profile validation, strict host-key checking, host aliases and noninteractive agent use; verify unknown/changed host keys and unavailable credentials fail explicitly.
- [ ] 1.2 Implement one reviewed POSIX argument encoder and framed remote response parser; verify real bash/zsh tests for quotes, newlines, leading dashes, byte paths and command-substitution text.
- [ ] 1.3 Implement bounded subprocess streaming with concurrent stderr draining, connection liveness and cancellation; verify large transfers cannot deadlock pipes or invent verification progress.
- [ ] 1.4 Document mandatory remote utilities and the absence of a helper installation; verify capability diagnostics identify each missing operation.

## 2. Remote target contract

- [ ] 2.1 Implement remote read-only probes, target initialization and listing/stat/receipt reads; verify all backend contract methods work against an isolated real SSH server.
- [ ] 2.2 Implement exclusive remote writes, server file/directory synchronization and full hashes; verify successful sending alone cannot pass corrupted-server-content tests.
- [ ] 2.3 Implement no-replace remote publication and durable receipts; verify concurrent destination creation and receipt persistence failures preserve data and withhold confirmation.
- [ ] 2.4 Run import, index-target, verify and eligible over SSH; verify each reuses the core group/evidence semantics.

## 3. Disconnect recovery and acceptance

- [ ] 3.1 Implement per-attempt ownership/completion tracking and ambiguous-result reconciliation; verify disconnects after write, publication and receipt creation cause no unsafe reuse.
- [ ] 3.2 Implement conservative cleanup when a remote writer may survive; verify uncertain/live attempts are retained and source access lifetime is tracked separately.
- [ ] 3.3 Add a real OpenSSH test fixture with generated keys/known_hosts and required utilities without mdma/Python/rsync prerequisites; verify the shared backend suite on it.
- [ ] 3.4 Document SSH setup, recovery and trust assumptions; verify a complete fixture import/audit and record authentication/disconnection acceptance results.
