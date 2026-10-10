# Tasks

These are implementation tasks, not completed by planning. Container and runner work can start with the existing core/SSH/NFS implementations. Desktop environment preparation does not depend on unfinished desktop features; their functional acceptance does. Leave blocked external validation tasks unchecked and report the missing host/hardware rather than accepting mock results. Preserve other changes and their task states.

## 1. Container and environment bootstrap

- [x] 1.1 Add explicit OpenSSH, bash/zsh, GNU utilities, private D-Bus, Gio, GJS and ZIP packages and sshd runtime prerequisites to the development image; verify a host-side rebuild and non-root localhost SSH authentication smoke test without added container privileges.
- [x] 1.2 Implement `.venv` core bootstrap and distribution-Python `.venv-desktop` bootstrap with system-site-packages, reusing existing dev extras; verify repeated setup, pytest/ruff availability, ExifTool execution and Gio imports while keeping core imports independent of Gio.
- [x] 1.3 Add a secret-free `.env.example`, a non-overwriting `make init`, explicit `DEV_SERVICE`, bootstrap Make targets and devcontainer post-create integration; verify fresh initialization, unchanged existing configuration, invalid-value diagnostics and `docker compose config --quiet`.
- [x] 1.4 Document host build versus in-container bootstrap/test steps and supplied base-image/account requirements, and ignore generated venv/results paths; verify the documented setup from a clean checkout with the designated base image and run core regression/lint checks through the chosen interpreter.
  - Evidence: isolated no-hardlinks checkout at HEAD `8aae524` with current in-scope sources overlaid and user `opencode.json`, `.run`, venvs and results excluded; built separate project images from `env/base:latest` using `infra/Dockerfile` and `infra/Dockerfile.tools`; repeated `make init`, `make bootstrap`, `make bootstrap-desktop`, Gio import and non-root SSH smoke passed; `make test-core` passed (602 passed, 28 optional skips). Changed-file Ruff passed. Full `make lint` was run and reports six existing issues in untouched files (`src/mdma/config.py`, `src/mdma/nfs_target.py`, `src/mdma/nfs_worker.py`, `tests/test_nfs_integration.py`, `tests/test_nfs_target.py`, `tests/test_nfs_worker.py`); this baseline limitation is recorded in the run result.

## 2. Mandatory suite execution and evidence

- [x] 2.1 Implement the explicit suite registry, read-only `test-env` readiness reporting and strict acceptance runner; verify missing tools/features, class-level skips, zero cases and skipped mandatory scenarios all produce distinct nonzero outcomes, while labelled optional exclusions do not claim acceptance.
- [x] 2.2 Add `test-core` and required localhost `test-ssh` commands while preserving existing general test commands; verify core includes synthetic NFS regressions, SSH runs real server tests, and deliberately hiding sshd fails required SSH acceptance.
- [x] 2.3 Implement versioned JSON/human reports with revision/worktree identity, allowlisted environment details, scenario results and cleanup status; verify schema consistency and redaction using synthetic credential-bearing input without recording actual secrets.
- [x] 2.4 Document suite scopes, report meanings and operator actions in `docs/test-environments.md`; verify prerequisite-only runs and incomplete manual checklists cannot be reported as full feature acceptance.

## 3. Minimal remote SSH acceptance

- [x] 3.1 Add the optional minimal SSH Dockerfile/Compose profile, generated per-run keys, isolated storage/network and bash/zsh test accounts; verify default startup omits it, both accounts authenticate with strict host-key checks and mdma/Python/rsync are unavailable on the server.
- [x] 3.2 Add the external-server fixture interface and adapt assertions that currently access server paths locally; verify shared import/index/verify/eligible flows against the remote service and preserve the fast localhost fixture suite.
- [x] 3.3 Add connection interruption from the selected controller with a deterministic active-writer barrier and remote account-shell matrix; verify real mid-write connection loss, unknown/changed keys, unavailable credentials and publication/receipt acknowledgement loss with retained ambiguous attempts and fresh recovery.
- [x] 3.4 Wire `test-ssh-remote`, owned-resource cleanup and host/controller setup documentation; verify a complete remote suite with no required skips and teardown that preserves unrelated project/home resources and reports live or ambiguous writers.

## 4. Disposable NFS environment and fixture lifecycle

- [x] 4.1 Add designated-disposable-VM checks, server/client guest provisioning scripts and owned run manifests with matching test-user identities; verify NFS kernel/services/client tooling, real hard-mount identity and SSH access to the same archive without running mdma as root.
- [x] 4.2 Replace whole-file export restoration with owned export entries and transactional setup/cleanup in the privileged NFS fixture; verify partial startup failures, unrelated export preservation, missing effective privileges and retained backing directories after busy regular unmount or unproven worker exit.
- [x] 4.3 Add an externally provisioned NFS/SSH fixture alongside the existing loopback baseline and wire strict `test-nfs`; verify genuine mounts and complete import/resume/index/verify/eligible flows, with synthetic tests excluded from real acceptance counts.
- [x] 4.4 Add VM-controller scenarios for missing/replaced mounts, wrong mappings, rejected soft mounts, same-size server corruption, SSH loss and actual hard-mount outage; verify withheld confirmation, responsive control, retained source claims and safe recovery after server connectivity is restored.
- [x] 4.5 Document QEMU/KVM/libvirt host setup, equivalent manual VM setup, private network/export mappings and outage recovery in `docs/test-environments.md`; verify the VM runbook produces actual NFS evidence with no required skips, or leave this verification open with explicit missing host prerequisites.

## 5. Abrupt VM restart acceptance

- [x] 5.1 Provide a persistent test-disk/source/state layout, boundary-observation harness and external abrupt-stop/restart controller with owned-resource checks; verify a disposable VM retains the same test disks and the report records filesystem/hypervisor/cache details rather than relying on shared folders.
- [x] 5.2 Wire `test-powerloss` and exercise publication, target-receipt and local-commit interruption boundaries; verify unchanged source hashes, no overwritten existing files, receipt/journal reconciliation and fresh verification before confirmation after each restart.
- [x] 5.3 Document exact operator steps, sanitized evidence capture and the VM-versus-physical-power-loss limitation; verify the delivered procedure and keep actual VM validation open when the host is unavailable rather than substituting process-kill tests.

## 6. Private D-Bus and Ubuntu desktop preparation

- [x] 6.1 Add isolated session/system-test-bus readiness and teardown checks using the Gio venv without host bus passthrough; verify private services and subprocesses can connect and are cleaned up, and missing feature contract cases fail `test-dbus` explicitly.
- [x] 6.2 Add Ubuntu 26.04.1/GNOME 50/Wayland readiness reporting and a feature-indexed `test-desktop` checklist/runner; verify supported-session checks, unsupported versions, missing implementations and incomplete required scenarios, without enabling any service or extension automatically.
- [x] 6.3 Document desktop VM installation, test-package environment, reader passthrough, disposable cards, multi-partition/multi-slot selection and optional read-only private-camera fixtures; verify instructions distinguish simulated bus/static results from actual UDisks, user-service and extension acceptance.
- [ ] 6.4 Validate readiness in the designated Ubuntu desktop session and record operator prerequisites plus feature availability; verify device/service/GNOME sections remain unaccepted until their implementations and real scenario results exist, and leave external readiness validation open if the session/hardware is unavailable.

## 7. Optional developer-container controller

- [x] 7.1 Add the optional tool-image target, Compose override and devcontainer selection for Docker CLI/Compose, QEMU, `/dev/kvm`, a supplied Docker socket and persistent VM storage; verify default configuration has no added access and opt-in startup works as the normal user with matching numeric groups and no privileged mode.
- [x] 7.2 Add explicit host/container controller selection and suite-specific daemon, endpoint, storage and KVM checks; verify CLI-only Docker, denied socket/device permissions, failed KVM VM creation and unavailable endpoints fail with actionable diagnostics and no controller or TCG fallback.
- [x] 7.3 Implement daemon-host path mapping, run-owned volume/network provisioning and controller-to-service endpoint discovery; verify differing workspace paths, local service connectivity, remote-context diagnostics and cleanup restricted to labelled test resources without disrupting the developer container.
- [x] 7.4 Add direct QEMU lifecycle control with QMP, private guest networking and separate management forwards; verify non-root accelerated server/client boot, actual NFS traffic between guests and guest-only interruption/restart with the same persistent disks while the controller remains responsive.
- [x] 7.5 Add persistent run manifests, per-disk writer locks and controller-restart reconciliation; verify duplicate guest startup is refused, disks/results survive container recreation and unknown ownership prevents destructive cleanup.
  - Evidence: isolated project `mdma-luna2-iso-20261010` was recreated twice without touching the live `mdma` or old SSH containers. Its external VM-state bind retained all five disk inodes and a result marker; reconciliation moved all three owned guests from live to stale, then `make vm-provision` restarted the same guests/disks and returned all manifests to live/owned. A guest marker flushed with `sync -f` survived recreation. Reconciliation classified a PID reused by an unrelated process as unknown without cleanup, and a second `qemu.reattach` failed with `DiskBusy`.
- [x] 7.6 Document host-side opt-in/recreation, device/socket groups, daemon authority, VM resources, graphical-console access and separate USB passthrough in `docs/test-environments.md`; verify the operator can follow setup and disable the override after safe teardown without losing evidence.

## 8. Integration verification

- [ ] 8.1 Run documented container and remote SSH setup/teardown end to end in both controller modes and check the default Compose privilege/mount configuration; verify reports show controller mode, actual environments and successful required execution while a general run still explains optional external skips.
  - Open: container-controller SSH setup, fresh remote acceptance (`8 passed`, no skips) and owned teardown passed; local SSH (`85 passed`) and core (`602 passed`, 28 optional skips) also passed. Host-controller end-to-end execution was unavailable from the active devcontainer, and the host-side workflow has not been independently run.
- [ ] 8.2 Reconcile the delivered NFS, VM-restart and desktop readiness reports with the environment specification for both controller modes; verify every required infrastructure check has evidence, all blocked checks remain explicit/open, and no other feature change is marked accepted solely from infrastructure readiness.
  - Open: real NFS (`9 passed`), SSH-remote (`8 passed`) and powerloss (`4 passed`, with measured ext4/qcow2/KVM/cache evidence) ran in container mode. Host-controller reports and the designated Ubuntu desktop session/device checks are unavailable here and remain open.
