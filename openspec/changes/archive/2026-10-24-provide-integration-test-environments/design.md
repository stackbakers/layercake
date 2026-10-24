# Design

## Context

See proposal.md for motivation and `specs/integration-test-environments/spec.md` for the execution contract. Inspection on 2026-10-09 found:

- `infra/Dockerfile` adds build tools, Python pip/venv and ExifTool to a user-provided `env/base:latest`; it does not declare SSH server, D-Bus, Gio or GJS packages. Compose starts only `mdma`, with workspace/home mounts and no added privileges. The devcontainer invokes `make build` and has no dependency bootstrap hook.
- `Makefile` derives its service from YAML text, declares an empty phony `init`, and invokes Python tooling without installing the dev extras already declared in `pyproject.toml`.
- `tests/ssh_fixture.py` creates temporary keys and starts localhost sshd for the invoking non-root user. Missing/unrunnable sshd skips whole classes. Shell quoting is tested locally with `-c`; reply-loss tests raise an error after a real remote operation completes.
- NFS implementation and synthetic regression suites now exist. `tests/test_nfs_integration.py` combines real loopback NFS with localhost SSH when privileges/tools permit. All `support-nfs-targets` tasks are checked, but this alone is not actual acceptance evidence. The current export fixture appends to `/etc/exports`, restores a whole-file snapshot and ignores unmount failure before temporary-directory cleanup.
- `verify-local-imports` task 4.4 remains open. Device, daemon and GNOME changes still describe future implementation. Their final acceptance requires Ubuntu 26.04.1, GNOME 50/Wayland, real UDisks/Polkit and a graphical user session.

## Goals / Non-Goals

**Goals:** Make environment provisioning reproducible; distinguish fast regression from mandatory acceptance; expose operator steps and retained resources; exercise actual remote/filesystem/session boundaries without changing feature contracts.

**Non-Goals:** Implement missing desktop features, expand supported GNOME versions, prove physical storage power-loss integrity, provision a production archive, run a desktop inside the default container or automatically pass through host buses/devices.

## Decisions

### 1. Three environment tiers with separate readiness and acceptance

| Tier | Location | Purpose |
| --- | --- | --- |
| Development | Existing unprivileged container | Core/synthetic regressions, real localhost SSH, private D-Bus fixtures and GJS/static checks |
| Remote/storage acceptance | Optional SSH Compose service and disposable Linux VMs | Helper-free remote SSH, real NFS outage/mount tests and abrupt guest interruption |
| Desktop acceptance | Ubuntu 26.04.1 Desktop VM or designated test host | Real UDisks/Polkit, user service, notifications and GNOME 50 Wayland |

Readiness is independently runnable before feature implementation. Missing desktop code is reported as `feature_unavailable`, never as a passed empty suite. This change supplies runners and scenario checklists; feature-owned tests are added by their existing changes. An alternative single privileged desktop container would blur mount, session and persistence boundaries and is rejected.

### 2. Explicit packages and two Python environments

Extend the development image with `openssh-client`, `openssh-server`, bash, zsh, coreutils, findutils, D-Bus session tooling, `python3-gi`, `gir1.2-glib-2.0`, GJS and ZIP, retaining ExifTool and build tools. Prepare root-owned sshd runtime prerequisites and retain the normal non-root account. A readiness check proves the fixture can authenticate as that user, rather than assuming installation suffices.

`make bootstrap` creates `.venv` and installs the existing editable package/dev extras with its Python. `make bootstrap-desktop` creates `.venv-desktop` using the distribution Python with `--system-site-packages`, allowing Gio imports. Devcontainer `postCreateCommand` runs the idempotent bootstrap; desktop simulation commands explicitly choose the second interpreter. Add generated paths to ignore rules. Never use global pip or install runtime desktop dependencies into the core package. GJS versions in Debian are recorded and establish static coverage only, not GNOME 50 compatibility.

Keep the supplied base-image override, but document that the host must provide that image and its matching account; record the resolved image ID/digest in evidence. Bundling another project’s base-image build is out of scope. Silent inheritance of test tools from the base image is rejected.

### 3. Host initialization and command contract

Implement `make init` to create `.env` from a secret-free `.env.example` only when absent, using a deterministic valid default project name. Existing files are not rewritten or sourced as arbitrary shell code; Docker Compose validates required values. Set `DEV_SERVICE ?= mdma` explicitly so optional services cannot change the selected development service.

By default, host-side commands manage Compose. An explicitly selected developer-container controller can instead manage test services through a supplied Docker daemon and run QEMU using `/dev/kvm` as described below. The default container needs neither access; no nested Docker daemon is installed. Test code runs in the selected container or guest. Preserve the existing opportunistic `make test`/`test-plain` workflow, with explicit skip reporting. Add:

- `make test-core`: deterministic core and synthetic regression selection; optional private-camera runs remain labelled separately.
- `make test-ssh`: required real localhost SSH tests plus quoting/protocol coverage.
- `make test-ssh-remote`: required minimal-server matrix and real disconnection coverage, after service provisioning by the selected controller.
- `make test-dbus`: private-bus readiness and available feature contract suites; absent required feature cases fail explicitly.
- `make test-nfs`, `make test-powerloss`, `make test-desktop`: external acceptance entrypoints using the selected owned VM/session resources.
- `make test-env SUITE=<suite>`: read-only prerequisite report, never a feature acceptance pass.

Use an explicit suite registry and shared runner to select expected cases, track class-level skips, reject zero executed required cases and emit evidence. The runner has success, test-failure, environment-unavailable and feature-unavailable outcomes with nonzero exit for every unsuccessful acceptance. Optional exclusions are named; mandatory scenarios cannot be downgraded to optional to obtain a pass. For interactive procedures, unexecuted or operator-skipped checklist items also prevent a complete pass.

### 4. Minimal real SSH service and fixture adaptation

Add `infra/Dockerfile.ssh-test` and a dedicated `docker-compose.ssh-test.yml` (loaded only by the provisioning tooling, in the isolated `<project>-ssh-test` compose project) with a minimal distribution image, OpenSSH server, bash/zsh and the required GNU utilities. It must have no mdma, Python or rsync; verify their absence. Generate all host/user keys per test run and construct known_hosts from the generated public host key, never from unchecked network discovery. Disable password login and use dedicated test accounts for each shell.

The service is not started by normal devcontainer startup. Use a private test network and, where a host port is needed, bind only localhost. Isolate archive storage from `/workspace` and the developer home. Store transient keys/run metadata outside tracked files with restrictive permissions and a run-owned resource manifest.

Keep the existing localhost fixture as the fast compatibility path. Add an external-server fixture interface with remote root operations over SSH; existing tests directly inspecting server paths cannot blindly use a sidecar path as a local path. Adapt assertions through fixture helpers. Control service/connection interruption from the selected host or developer-container controller, or a dedicated test TCP relay. Docker access in the developer container is opt-in. A test-only stream barrier establishes an active writer before cutting the connection. Check the real bash/zsh account-shell matrix, unknown/changed keys, unavailable credentials, lost replies at publication/receipt boundaries, writer survival and conservative recovery. Keep current deterministic reply-loss tests and label their mechanism accurately.

### 5. Disposable VM setup for NFS and persistence

Provide guest provisioning scripts and host runbooks for a server VM and a client VM on a private network. Use ordinary supported Linux virtualization on the operator’s host; default examples use QEMU/KVM with libvirt, with manual setup instructions for equivalent hypervisors. The default development container does not require `/dev/kvm`. The optional controller variant runs QEMU directly inside the developer container using operator-provided KVM access; it does not install or manage host virtualization services. Guest identity, network endpoints, disks and ownership are supplied in a run manifest.

The server VM supplies `nfs-kernel-server`, OpenSSH and a dedicated archive on persistent local storage. The client uses `nfs-common`, the test package and an actual supported hard mount. Privileged provisioning requires a disposable-environment opt-in and mount/export capability checks, including kernel and service readiness. Perform administrative operations separately; execute mdma tests as the normal test user so authentication and permissions remain meaningful. Match UID/GID and export access for that account; do not require root mdma execution.

Reuse the existing loopback NFS suite as a baseline inside a disposable VM, but add an externally provisioned fixture for separate client/server tests. The full matrix adds mount disappearance/replacement, rejected soft mounts, mismatched route roots, same-size corruption, SSH loss, real hard-mount outage and complete import/resume/index/verify/eligible flows. Drive outage/recovery from the selected controller outside the affected guest. Observe blocked workers from responsive control processes; restore server connectivity before normal cleanup. A timeout records pending work and retained ownership; it does not assert that a kernel-blocked worker stopped.

Fix privileged fixture lifecycle within this infrastructure change: use a uniquely named owned `/etc/exports.d/` entry, keep a manifest of created resources, unwind partial startup, and never restore or replace unrelated `/etc/exports`. Require successful regular unmount and observed worker exit before deleting backing directories. Cleanup failure keeps artifacts and gives a recovery action. This necessary fixture change is limited to test infrastructure.

For local abrupt-restart acceptance, use a disposable client VM with explicit persistent test disks for destination and state plus an unchanged source fixture. Reject shared-folder or ephemeral target storage for this procedure. The selected controller, running outside the guest, records a persistence-boundary marker, abruptly stops the guest without graceful shutdown, restarts the same disks, then records independent source/target hashes, no-overwrite checks, receipts and SQLite reconciliation. Exercise publication, receipt and local-commit boundaries. Synchronize each interrupt at the selected persistence operation with an opt-in, test-only barrier in the package (like the existing worker stall hook) that makes the import announce the operation's durable result before the harness confirms the stop, instead of inferring the state from timing. Validate the durable artifacts of that operation: publication requires a published destination file and no persisted receipt of the run, the receipt boundary requires exactly one persisted receipt without a local commit, and the local commit requires the durable journal commit followed by a successful exit. A VM stop is not evidence that physical device caches lost power; record filesystem, disk format and hypervisor cache settings.

### 6. Ubuntu desktop readiness and operator work

Supply a readiness script and runbook for Ubuntu 26.04.1 Desktop/GNOME 50/Wayland. Validate the actual OS, shell version, session type, user/system buses, UDisks, Polkit, user systemd, Gio environment and notification service. Install the package into a user venv with system-site-packages. Never automatically enable the planned service or extension; those actions remain explicit user choices in their feature acceptance procedures.

The operator provides either a virtualization host or the optional container KVM access, downloads/installs the desktop image, creates disposable disks and passes through a USB reader with disposable media (including multi-partition and multi-slot cases when selected). Physical card swaps and visual/accessibility checks are interactive, with results recorded per scenario. Ordinary block-image tests remain useful but do not establish physical reader acceptance. Private-camera fixtures are optional, mounted read-only and accessed through `MDMA_PRIVATE_FIXTURES`; missing material does not invalidate unrelated suites or imply camera acceptance.

Track scenarios from `manage-removable-media`, `automate-media-imports` and `show-gnome-import-status` in a feature-indexed checklist. Evaluate implementation presence before running the relevant section, and require all selected implemented target routes. Local-only daemon acceptance does not require NFS; report its route scope explicitly.

### 7. Optional developer-container controller

Select `TEST_CONTROLLER=host` by default or explicitly choose `TEST_CONTROLLER=container`. Docker and KVM are separate prerequisites: remote SSH service orchestration requires a reachable Docker daemon; VM suites require working KVM. Readiness checks only require capabilities used by the selected suite. A selected unavailable controller fails explicitly rather than silently switching execution location.

Add an opt-in Compose override and corresponding devcontainer configuration that extends the existing service with `/dev/kvm`, a persistent VM disk/run-manifest directory and, for local Docker access, the operator-supplied Unix socket. A Compose service profile alone cannot conditionally add devices to the existing `mdma` service, so use an explicit override. Package Docker CLI/Compose and QEMU tools in an optional image target. The operator performs the initial host-side rebuild/recreation and supplies numeric supplementary groups matching the KVM device and Docker socket. Use the existing non-root account; no `privileged: true`, blanket device mounts or world-writable socket/device permissions.

Docker mode uses an existing daemon, with the local host Unix socket as the documented default. An already configured authenticated Docker context is also acceptable if endpoint/path/network probes succeed. Docker daemon access carries the authority of that daemon; document this in the opt-in setup. Do not install Docker-in-Docker or mount a host libvirt or desktop D-Bus socket. Restrict controller operations to labelled run-owned services, networks and volumes; never use global prune or tear down the development container itself.

Keep controller paths and daemon-host paths explicit. Bind sources are resolved on the daemon host, so `/workspace` inside the controller is not assumed to be a valid daemon-host directory. Require verified host-path mapping for necessary binds; prefer named test volumes and explicit file transfer for generated fixture data. For a local daemon, join the controller and SSH service to the owned test network and use the service endpoint, not controller `localhost`. For a remote daemon, require an explicitly reachable endpoint. Missing mapping, unreachable service or wrong daemon identity fails preflight before archive writes. See [Docker bind-mount documentation](https://docs.docker.com/engine/storage/bind-mounts/).

Run architecture-matched QEMU processes as the developer user with KVM explicitly selected. Readiness includes device access and KVM API/VM creation, not just device existence; the launch smoke test must confirm hardware acceleration with no implicit TCG fallback. Use QMP sockets and a private guest-to-guest socket network for NFS traffic, plus user-mode networking with distinct loopback SSH forwards for guest management. This avoids requiring host bridge administration or `NET_ADMIN` in the controller. Keep mount/export administration inside disposable guests. Record chosen accelerator, QEMU version, endpoints and cache settings. See [QEMU invocation documentation](https://www.qemu.org/docs/master/system/invocation.html).

Persist VM images, backing chains, ownership manifests and evidence outside the container writable layer. Record each QEMU process identity and hold a disk lock for its lifetime; refuse a second writer to the same disks. Reconcile live processes, locks and manifests after controller restart and preserve uncertain resources. Abrupt-restart tests stop only the selected guest QEMU process without a guest shutdown, observe its exit and restart the same disks. Restarting the developer container or killing the entire test environment does not substitute for this procedure.

Ubuntu Desktop still runs in a guest. Expose its graphical console through a documented loopback-bound forwarded connection. Physical USB reader passthrough remains a separate operator setup step and is not granted by `/dev/kvm` or Docker access. If device passthrough is unavailable, physical-media acceptance remains unavailable; an external desktop test host remains supported.

Operator checklist: provide Linux KVM support (including nested virtualization if the host itself is a VM), the correct device/socket group access, a reachable Docker daemon, sufficient persistent storage/RAM, architecture-compatible guest images and the explicit override. Recreate the container from the host once, run suite-specific readiness, then start tests from the container. Document how to disable the override after owned guests/services are stopped while retaining disks and results. The same scenarios, fail-on-skip rules and evidence requirements apply to both controller modes.

### 8. Evidence and delivery boundaries

Write a versioned JSON report and concise human summary under an ignored `test-results/<run-id>/` directory. Record revision and dirty-worktree state, suite/scenario IDs, selected controller mode, timestamps, environment versions/image IDs, kernel/filesystem/mount/transport observations, counts, failures/unavailability, interruption markers and cleanup status. Store only explicit allowlisted values; exclude keys, tokens, private fixture contents and raw environment dumps. Operator evidence can attach sanitized logs and observed scenario results.

Infrastructure validation covers provisioning, readiness, strict-runner behavior, safe lifecycle and operator documentation. Unavailable external infrastructure checks remain open and are explicitly reported; they cannot be counted as completed verification. Feature acceptance remains incomplete until its actual cases pass in the required environment; the infrastructure change cannot silently mark other changes accepted. No CI provider or unattended hardware lab is introduced.

## Risks / Trade-offs

- External host/hardware may be unavailable -> report blocked validation and operator steps; never replace required acceptance with mocks.
- Distribution sshd account and runtime requirements differ -> run a real fixture readiness smoke check under the configured non-root user.
- Hard NFS outages can leave workers stuck -> use disposable VMs, an external recovery controller and retained-resource reporting.
- Privileged fixture cleanup can damage unrelated state -> require disposable-environment opt-in, owned export entries and transactional lifecycle checks.
- Future desktop feature tests do not yet exist -> supply readiness/checklist now and reject missing required implementations/cases.
- Multiple environments cost setup time -> keep core regression fast and select external acceptance explicitly.

## Migration Plan

Deliver container/bootstrap and strict localhost SSH execution first, then private-bus support and remote SSH acceptance, followed by VM tooling and desktop runbooks. Rebuild from the host, bootstrap inside the container and run prerequisite checks before each acceptance. Document external-host and opt-in container-controller prerequisites. The operator enables KVM/Docker access and recreates the developer container from the host before container-controlled runs.

Rollback removes only new optional test services/tools and run-owned artifacts after safe cleanup; preserve existing `.env`, home volumes, user state and archives. Desktop services/extensions remain unchanged. Do not delete a test disk or mount whose worker exit/unmount is unproven.
