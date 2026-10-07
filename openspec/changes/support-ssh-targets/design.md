# Design

## Context

Requires implemented audit-imported-media, including verified-imports and archive-audit. The user provides a trusted Linux server with regular bash or zsh login access and prefers no own software installed there. Local OpenSSH is present; a test sshd is not yet available.

## Goals / Non-Goals

**Goals:** Implement the existing target contract remotely without changing its safety semantics or requiring Python, rsync or mdma on the server.

**Non-Goals:** A resident helper, general shell automation, arbitrary SFTP-only servers, a network-filesystem backend, proving physical-device integrity or hostile-server resistance.

## Decisions

### OpenSSH and fixed remote operations

Use the local ssh executable through subprocess argument arrays to preserve user host aliases, known_hosts, ProxyJump and agent behavior. Pass explicit StrictHostKeyChecking=yes and, for background jobs, BatchMode=yes. Profiles identify a host alias and absolute server root; do not accept arbitrary shell fragments or unsafe extra SSH options. Unknown host keys must be provisioned through normal user SSH setup, never accepted by mdma silently.

The target supplies /bin/sh and GNU coreutils capabilities for cat, stat, sha256sum, sync with file operands, mkdir, ln -T, rm, test and printf; directory enumeration uses a find implementation supporting NUL-separated output. Query exact capabilities rather than trust a version label. Commands are constant reviewed POSIX-shell scripts sent in an exec request, with all dynamic path arguments individually POSIX-quoted through a single tested encoder. No eval, path interpolation inside script bodies or remote executable installation. The outer login shell can be bash or zsh; the fixed operation invokes sh explicitly.

stdin is the media/receipt byte stream for write operations. stdout uses a versioned NUL-framed response with operation ID, result and typed fields; data containing arbitrary path bytes are separately encoded in the protocol. stderr remains diagnostics and is bounded/redacted. Parse every field and exit status strictly; unexpected startup text invalidates the response. Hash through standard input to sha256sum to avoid filename-escaping ambiguity in its output.

Use bounded pipe streaming, backpressure and concurrent stderr draining. Keep stdin EOF, SSH process exit and response parsing as separate observations. Connection keepalives and configurable timeouts must not time out a healthy long video hash solely because it emits no byte progress. Report remote verification as indeterminate when no progress is available.

### Persistence and publication

Server stat/hash responses include byte size and before/after identity/attributes. Close writer, invoke sync -- for the staged file and affected directories, then hash by independent read. Publish with ln -T -- without force; verify final bytes and synchronize newly created parent entries before a receipt is confirmed. An existing final path is rechecked or collision-resolved, never replaced.

Use private per-job/per-attempt staging and the core receipt protocol. Directory creation and path validation reject target-root escapes and symlink components; trust the remote account and directory owners not to maliciously replace ancestors concurrently. Atomic hardlinks address ordinary competing file creators, not adversarial namespace changes. Staging and final files must share a filesystem.

No plain global sync fallback, size-only fallback or success inferred from a local send-stream hash. Unsupported mandatory operations fail target initialization. Read-only doctor reports available capabilities and existing initialization evidence; only init-target performs write probes.

### Ambiguous connections and cancellation

Each remote attempt has a unique path and token. On lost acknowledgement, query final file, staging state and receipts and independently verify bytes before confirming. Never reuse an old attempt file; partial retries allocate a new attempt. A still-running or unproven-terminated writer makes its staging ineligible for cleanup. Record completion markers only after writer exit; connection loss alone is not such a marker.

Transient connection errors receive the shared retry policy. Integrity mismatches remain failures pending an explicit retry. Ending the local SSH process releases local source handles only after the process/stream producer has actually exited; this is separate from whether an old server-side operation still exists. Late remote writes are confined to unique attempt staging.

### Shared API and tests

Implement every backend method, including archive listing and receipt retrieval, so existing import/audit commands work without SSH-specific safety paths. Paths in receipts remain root-relative and target UUIDs allow aliases to identify the same archive.

Add an integration fixture using a real OpenSSH server on an unprivileged test port with generated temporary keys and isolated known_hosts. The server fixture must have required utilities but no mdma/Python/rsync requirement. Run shared backend tests through SSH, shell-quoting tests under bash and zsh login shells, and deliberate disconnection at write, publication and receipt boundaries. Add sshd only to the test environment, not the production runtime target requirements.

## Risks / Trade-offs

- Repeated SSH operations add latency -> correctness first; connection reuse is optional later and cannot change protocol semantics.
- Server commands can finish after disconnect -> unique attempts, fresh reconciliation and conservative cleanup.
- GNU utility assumptions exclude some appliances -> fail with named missing capability rather than deploy a helper automatically.
- Shell quoting is security-sensitive -> one encoder, byte-preserving cases and real-shell injection regression tests.

## Migration Plan

Add the ssh target profile variant and require init-target before imports. Existing local target UUIDs/receipts remain valid and can be reached over SSH when the server root matches. Rollback disables remote use while leaving archives, private staging and receipts intact. A future mdma remote subcommand is a separate change only if it demonstrates substantial benefits.
