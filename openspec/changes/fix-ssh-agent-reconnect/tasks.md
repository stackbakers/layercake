# Tasks

## 1. Stable endpoint and host relay

- [x] 1.1 Add checkout- and UID-scoped runtime directories, socket mount and environment to local host preparation. Test stable model output with missing and changing agents, private permissions, unsafe paths, long checkout paths, and host-free team models.
- [x] 1.2 Implement the detached relay and target selection. Test binary forwarding, half-close, simultaneous clients, empty agents, rejection of self-forwarding and replacement of the upstream during an existing connection.
- [x] 1.3 Implement readiness, locking, stale listener recovery and idle retirement. Exercise concurrent startup, helper failure, a target change during retirement and successful restart using the same socket directory.

## 2. Workspace lifecycle

- [x] 2.1 Update runtime startup and entry, including profile-aware and legacy paths. Test mux aliases, shell, editor/up, headless startup and agentless reattachment. Assert prepare/config/build/rebuild leave active forwarding untouched.
- [x] 2.2 Clear relay selection after successful stop/down. Test failed shutdown, repeated cleanup and immediate re-entry with a different agent. Assert a second checkout retains its own relay and selection.
- [x] 2.3 Update the generated workspace guide with reconnect behavior, shared selection, the runtime-root override and the one-time manual recreation notice. Check the examples against the supported Make entry points.

## 3. Live regression and verification

- [x] 3.1 Configure the acceptance runner with a daemon-visible relay root. Replace the empty-variable assertion with a fresh headless case and a separate agent-retention case. Verify existing X11, editor and Screen checks still pass.
- [x] 3.2 Extend the PTY fixture to enter tmux with test agent A, detach, terminate A and reattach with agent B using a distinct socket and key. In the original pane, verify B's fingerprint, absence of A's key and signing with B using ssh-add -T. Compare container ID, start time, tmux session ID, pane ID and shell PID across both entries.
- [x] 3.3 Run make check and make acceptance. Verify fixture cleanup removes its relays and record the results.

## Verification

- `make check` passed from a daemon-visible checkout snapshot with Git history and tags. The suite ran 187 tests with four opt-in toolchain Docker tests skipped. Coverage includes double-slash runtime paths inside the checkout, same-path socket replacement, legacy `up` prerequisites and target-specific Compose and environment settings, and project defaults for unset SSH path variables.
- `make acceptance` passed. The reconnect fixture signed with the replacement agent in the original tmux pane and matched the container ID, container start time, session ID, pane ID, shell PID and socket environment. The fresh headless check reported OpenSSH status 2. Agent retention, X11, editor and Screen checks passed. Fixture teardown verified that the relay sockets retired, and Docker removed the acceptance volume.
