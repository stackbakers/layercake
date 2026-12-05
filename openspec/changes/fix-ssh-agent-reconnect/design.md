# Design

## Context

Host preparation currently resolves SSH_AUTH_SOCK and bind-mounts that socket file. Interactive startup reuses running services. Existing shells already inherited their environment when a later attach runs. The acceptance runner and the Docker daemon can see different filesystems.

## Goals / Non-Goals

Provide a stable endpoint across local and SSH entry for both base variants. Scope forwarding to runtime use by the dev service. Generator SSH authentication, team builds and BuildKit forwarding have separate lifecycles.

## Decisions

1. Derive a short private directory name from host UID and a hash of the canonical checkout path under /tmp. Allow an absolute DEVENV_SSH_AGENT_RUNTIME_DIR on a daemon-visible filesystem outside the checkout. Use the same root for all commands in that checkout. Validate ownership, safe parent permissions (including sticky /tmp), directory types and modes before use. Reject symlinks in managed paths. Bind only the socket subdirectory read-only and always set SSH_AUTH_SOCK to /run/devenv-ssh-agent/agent.sock. Keep the directory inode through relay restarts. A host symlink alone cannot resolve an arbitrary host socket from inside the container.
2. Run an unprivileged detached Python standard-library stream relay. Keep directories at 0700, socket and host-only target state at 0600. Forward binary streams in both directions with bounded buffers and half-close handling. Each accepted connection snapshots its upstream. Resolve the incoming host path and check a bounded connect before atomically publishing it. Reject the relay's own socket by file identity. An agent with zero identities is valid.
3. Refresh on successful runtime entry under the existing checkout lock, including the already-running fast path, before handing control to the terminal. Cover make, mux, tmux, shell, up and editor through their shared entry points. Keep model generation independent of target selection. Prepare, config and builds can compute mount settings without activating or retargeting a relay. Keep team outputs free of runtime state.
4. Serialize helper startup and shutdown against target changes. Hold a lifetime lock in the helper. Report listener readiness to the launcher through a bounded handshake, with inherited terminal descriptors and checkout lock closed. Reuse a healthy helper or recover its stale socket while owning the lifetime lock. Preserve the last reachable target when entry supplies none. After successful stop/down, clear the target. An idle relay with a missing target exits. For an unreachable target, require two failed bounded checks ten seconds apart while idle. Recheck target generation and active connections under the update lock before retirement so an old cleanup cannot undo a new attach. Never hold a lock while waiting for a helper that needs that lock.
5. For the live runner, place the relay root inside its existing daemon-visible test volume outside the generated checkouts. Use a short relative Unix socket address from the private socket directory when binding the listener to accommodate long host mount paths.

## Risks / Trade-offs

- A checkout shares its selected agent across panes. Document that the latest reachable agent wins and an agentless attach preserves it.
- Relay startup or unsafe runtime paths can prevent forwarding. Report the failing operation, preserve existing valid state, and keep ordinary headless entry usable.
- The current headless acceptance assertion expects an empty environment variable. Check observable agent availability in a fresh checkout, separately from retention in a checkout with a live agent.

## Migration Plan

Document that existing containers require one manually scheduled recreation to adopt the mount. On rollback, stop the updated workspace before restoring the previous template and recreating the container.
