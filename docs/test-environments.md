# Test environments and acceptance evidence

This document describes the reproducible test environments for mdma, the
commands that run each suite and how to read the resulting evidence. It
distinguishes strictly between:

* **Readiness** - prerequisites are available (never a feature result),
* **Synthetic regression** - deterministic tests that stand in for real
  environments (NFS loopback, stubs) and are labelled as such,
* **Acceptance** - required scenarios executed in the required environment
  with recorded evidence.

Existing task checkboxes never substitute for evidence, and infrastructure
readiness never marks another change's features accepted.

## 1. Development container (host-side build, in-container work)

### Host steps

1. Provide the base image (`CORE_IMAGE`, default
   `devenv/core:latest`) with a matching non-root account (`USER_NAME`,
   `USER_HOME`). The image is **supplied by the base repository**; this
   project does not build it. Record the resolved image ID/digest when you
   need reproducible evidence.
2. `make init` - creates `.env` from the secret-free `.env.example` only
   when absent; existing files are never rewritten. Docker Compose
   validates required values and reports invalid ones (`make config`).
3. `make build` - builds the development image
   (`infra/Dockerfile`) with OpenSSH client/server, bash/zsh, GNU
   utilities, D-Bus session tooling, `python3-gi`/`gir1.2-glib-2.0`
   (Gio), GJS, zip/unzip, ExifTool and build tools, plus the
   `/run/sshd` privilege-separation directory for the non-root SSH
   fixture.
4. Complete the [host sandbox setup](../infra/security/README.md), then
   `make up` starts the non-root container with the reviewed AppArmor/Seccomp
   policy and procfs exception. No Docker socket, `/dev/kvm` or host bus
   passthrough is selected by default.

The VS Code development configuration explicitly adds
`docker-compose.dev.yml`, which mounts the supplied Docker socket and
selects the socket-proxy entrypoint. For that configuration from the host,
use `make DOCKER_ACCESS=1 up`; VS Code selects the same opt-in in its
initialization command. Use `make DOCKER_ACCESS=1 recreate` when recreating
that container. The proxy supervisor runs as root and the development
command runs as the configured non-root user. The base container starts
directly as that user and does not require the proxy or a Docker socket.
The controller override below is an alternative to the dev override: it
uses a direct socket mount and numeric supplementary groups for Docker/KVM.

### In-container steps

5. `make bootstrap` - idempotent `.venv` with the editable package and the
   existing `dev` extras (pytest, ruff, build).
6. `make bootstrap-desktop` - idempotent `.venv-desktop` on the
   distribution Python with `--system-site-packages`, so Gio is importable
   there. Core imports stay independent of Gio; desktop dependencies are
   never installed into the core environment.
7. `make smoke-ssh` - non-root localhost SSH authentication smoke test
   against the isolated sshd fixture (no root, no added privileges).

A devcontainer `postCreateCommand` (`make init bootstrap`) performs steps 2
and 5 automatically on creation. Generated paths (`.venv/`,
`.venv-desktop/`, `test-results/`, `.run/`) are git-ignored.

The devcontainer for the opt-in controller variant lives in
`.devcontainer/controller/devcontainer.json` (see section 8).

## 2. Suites, strict runner and evidence

`PYTHONPATH=scripts` plus the venv interpreter drive the runner; every
command below is available as a Make target.

| Command | Purpose | Outcome behavior |
| --- | --- | --- |
| `make test` / `make test-plain` | General development runs (opportunistic) | Skips are reported, never hidden |
| `make test-core` | Deterministic core + synthetic regression selection (includes the synthetic NFS regression suite; optional private-camera runs remain labelled separately) | Success requires executed cases; skips are reported |
| `make test-ssh` | Required real localhost SSH acceptance (target/protocol/quoting) | Missing/hidden sshd fails with exit 2 |
| `make test-ssh-remote` | Required helper-free remote SSH acceptance against the minimal ssh-test service | Missing service/manifest fails with exit 2 |
| `make test-nfs` | Required real NFS acceptance in the disposable VM environment | Missing environment fails with exit 2 |
| `make test-powerloss` | Required abrupt-restart acceptance on persistent test disks | Missing environment fails with exit 2 |
| `make test-dbus` | Private-bus readiness + D-Bus feature contracts | Missing tools exit 2; missing contract tests exit 3 |
| `make test-desktop` | Supported-session readiness + feature-indexed checklist | Unsupported session exits 2; missing feature implementations exit 3; incomplete checklist exits 4 |
| `make test-env SUITE=<suite>` | Read-only prerequisite report | Exit 0; **never** a feature acceptance pass |

Exit codes of the strict runner:

| Code | Meaning |
| --- | --- |
| 0 | success - every required scenario executed and passed |
| 1 | test failure - at least one executed case failed |
| 2 | environment unavailable - missing tool, server, controller capability |
| 3 | feature unavailable - required feature implementation absent |
| 4 | incomplete - mandatory skip, empty selection or incomplete checklist |

### Reports

Every run writes `test-results/<run-id>-<suite>/report.json` and
`summary.txt`. The JSON schema (`mdma.testenv.report`, version 1) records
run id, suite, mode (`acceptance`/`readiness`), outcome kind and code,
revision (commit, dirty state and a SHA-256 identity over the non-ignored
tracked and untracked worktree contents), controller mode, **allowlisted**
environment details (tool versions, kernel; no raw environment dumps),
per-scenario results, counts, cleanup status and timestamps. Acceptance
runs also preserve `scenario-evidence.jsonl`, whose records use the
`mdma.testenv.scenario-evidence` version 1 schema. Real NFS records include
the observed mount identity, replacement and restoration result, blocked
worker wait channel, retained source claim and fresh recovery result; VM
restart records include the boundary, storage stack, guest identity and
installed guest-code SHA-256. The power-loss suite records whether it stopped
its guest and released disk locks, or retained the owned guest because exit
could not be proven; the report's cleanup status reflects that result. These
are structured evidence records rather than pytest output alone. Secrets are
redacted: private-key blocks and
`TOKEN`/`PASSWORD`/... assignments never reach a report (enforced by unit
tests with synthetic credentials).

A **prerequisite-only run** (`test-env`) states so explicitly in the
report and the summary. An incomplete manual checklist can never complete
a suite pass; a labelled optional exclusion never contributes to
acceptance.

## 3. Minimal remote SSH acceptance (optional service)

The ssh-test service (`infra/Dockerfile.ssh-test`, dedicated compose file
`docker-compose.ssh-test.yml`) is a minimal Debian with OpenSSH server,
bash and zsh only - deliberately without mdma, Python or rsync (verified
remotely). Normal `make up`, `make build` and `make config` never see
this file; it is loaded only by the provisioning tooling, which runs the
service in a RUN-SCOPED compose project `<project>-ssh-test-<run>` so
parallel runs never replace each other's service or keys, and teardown
can structurally never reach the developer container or the home volume:

* all host/user keys are generated per run under `.run/ssh-test/<run>/`
  (mode 0700); `known_hosts` is built from the **generated** public host
  key, never from unchecked network discovery;
* accounts `testbash` (`/bin/bash`) and `testzsh` (`/bin/zsh`) cover the
  account-shell matrix; the archive volume is isolated from `/workspace`
  and the developer home;
* password login is disabled; authentication uses the generated keys.

Setup (host controller, inside the repository):

```sh
PYTHONPATH=scripts python -m testenv.ssh_service provision
# prints the run manifest path; point the suite at it:
export MDMA_SSH_TEST_MANIFEST=.run/ssh-test/<run>/manifest.json
make test-ssh-remote
```

The provisioner maps the run directory onto the daemon host explicitly
(container controller requires `MDMA_HOST_WORKSPACE`; a remote daemon
requires `MDMA_HOST_PROBE_CMD`) and refuses unverifiable binds before the
service starts. Teardown is equally explicit:

```sh
PYTHONPATH=scripts python -m testenv.ssh_service teardown .run/ssh-test/<run>/manifest.json
PYTHONPATH=scripts python -m testenv.ssh_service probe .run/ssh-test/<run>/manifest.json
```

`scripts/testenv/ssh_service.py` builds the image, starts the service,
discovers the endpoint (host controller: published daemon-host loopback
port; container controller: owned test network + service DNS name),
waits for the SSH banner, writes the manifest and probes the accounts and
helper absence. Every compose invocation (up, port, rm) receives the same
required run configuration (`MDMA_SSH_TEST_RUN_DIR`), and a failure after
a successful start unwinds the run resources. Teardown removes only the
owned resources by EXACT name - the ssh-test containers
(`compose rm -sf ssh-test`), the controller's own network attachment
(`docker network disconnect`), the named test network and the named
archive volume of the run-scoped project plus the run directory. It never
runs `compose down -v`, never uses `--remove-orphans`, and reports
anything retained instead of claiming success.

The remote suite (`tests/test_ssh_remote_flows.py`) exercises shared
import/index/verify/eligible flows for both account shells, real
mid-write connection loss through a deterministic cutting proxy with a
server-side staging barrier (writer exit stays unproven; confirmation is
withheld; the ambiguous attempt is retained), fresh recovery, and
independent publication- and receipt-acknowledgement loss after the
helper-free server has durably written each result. Fresh SSH connections
reconcile the exact media hash and receipt bytes; unknown and changed host
keys and unavailable credentials are also rejected. The fast localhost
fixture suite is unchanged and remains the daily-driver path.

## 4. Disposable NFS environment (disposable VMs)

### Reproducible controller provisioning

With the optional controller enabled (Docker and usable KVM), run inside
the controller:

```sh
make vm-provision
make test-vm-nfs
make test-vm-powerloss
```

`vm-provision` downloads the pinned Debian 13 genericcloud image from the
official Debian archive and checks its SHA512 before booting. It uses
`genisoimage` (included in the tools image) for NoCloud seeds with generated
test credentials and pinned host keys. It boots `nfs-server`, `nfs-client`
and `powerloss` with mandatory KVM and records owned guest manifests under
`.run/vm/`. A repeated invocation reuses the owned persistent disks and
installs a newly built wheel of the current checkout; existing unowned
disks and image checksum mismatches are rejected.
Set `MDMA_VM_STATE` consistently for all four commands if another
persistent storage directory is needed.
After a server restart, NFSv4 recovery can hold writes for its default
90-second grace period; target initialization allows up to five minutes.
If only the server has stopped, provisioning also restarts the dependent
client on its existing disks to restore the private socket connection.
A pending client restart is recorded before replacing the server and cleared
only after the client is running again, so an interrupted provisioning run
can complete the reconnection on its next attempt.
Live guests are matched against their executable, complete command and
recorded process generation before adoption or interruption; uncertain
ownership preserves the process and storage. Verified legacy manifests
are upgraded with process start time and host boot identity on adoption.

The NFS guests have a private `192.168.76.0/24` network and separate
controller-only SSH forwards on loopback ports 22221/22222. The manifest's
`nfs_host` identifies the archive address inside the client; `host`/`port`
identify management SSH from the controller. mdma runs as `mdmatest`
(UID/GID 4242); privileged mount/export operations use sudo only inside
these disposable guests. The powerloss guest uses port 22223 and separate
ext4 destination/state disks with QEMU cache mode `none`.

The manifests are `.run/vm/nfs-environment.json` and
`.run/vm/powerloss-environment.json`. The two `test-vm-*` targets select
them automatically. Image/wheel hashes, guest package versions and kernel
versions are recorded in `.run/vm/provision-evidence.json`. Generated private
keys and cloud-init seeds have mode 0600; guest directories have mode 0700.
Keys and seeds are never report content. `make vm-stop` stops only the
named owned guests and preserves their disks and evidence; it does not
delete storage. The
powerloss suite stops its own guest after completing its scenario chain;
run `make vm-provision` again to restart it for another acceptance run.

### Manual provisioning

The real NFS acceptance needs a genuine hard mount between two disposable
VMs; mocks and synthetic mounts cannot establish it and are excluded from
real acceptance counts.

* `infra/vm/provision-server.sh` - run **inside the server VM as root**:
  designated-disposable check (`/etc/mdma-test-disposable` marker),
  nfs-kernel-server + OpenSSH, dedicated archive, owned
  `/etc/exports.d/mdma-test-server.exports` entry, test user with a UID/GID
  matching the client.
* `infra/vm/provision-client.sh` - run **inside the client VM as root**:
  nfs-common, hard mount (`vers=4.2,hard`), test user, optional mdma
  installation into `~/venv`. mdma never runs as root.
* `infra/vm/powerloss-harness.sh` - the in-guest boundary harness for the
  abrupt-restart procedure (shipped into the guest by the suite, or copied
  manually; requires `python3` in the client guest). It is started
  ASYNCHRONOUSLY (`nohup ... &`) with the selected boundary and proves a
  **synchronized barrier at that persistence operation**: it starts the
  import with the opt-in test hook `MDMA_PERSISTENCE_BARRIER`
  (`mdma.barriers`), so the import itself announces the DURABLE result of
  the selected operation in `<marker-dir>/<run>/barrier/<boundary>.reached`
  - publication after a destination file of the run is verified, target
  receipt after the receipt is persisted and BEFORE the SQLite
  confirmation transaction, local commit after that transaction. The
  harness then captures the job id durably from the persistent state
  database (so recovery works even when the import is stopped before the
  CLI can print its JSON result), stops the import (`SIGSTOP`) and
  CONFIRMS the stopped state from `/proc`, and VALIDATES the durable state
  of the selected operation before writing any marker. The three states are
  separated by the receipt/commit gap (persisted target receipts of this job
  versus locally committed groups):
  * `publication` requires a new destination file of this run AND
    `persisted receipts = 0` and `committed groups = 0`: a persisted receipt -
    even without a local commit - means the boundary was passed and is
    REJECTED,
  * `target-receipt` requires `persisted receipts == committed groups + 1`:
    exactly the state "receipt durable, local commit missing", so neither a
    missing receipt nor an already committed group is accepted,
  * `local-commit` requires the durable commit, and the import is then
    RELEASED and must finish with rc 0.

  The accepted marker carries the confirmation token (`held`, or `exited`
  after a released local commit); every other case - import exited early,
  another operation announced, or a durable state that belongs to a
  different step - yields an `.unconfirmed` note and no acceptable marker,
  so the controller rejects the run instead of assuming an interruption.
* Run manifest: the operator or controller writes an environment manifest
  (`mdma.vmenv.manifest`) with both guests' SSH endpoints, the matching
  test identity and `designated_disposable: true`; point
  `MDMA_NFS_ENVIRONMENT` at it. Undeclared machines are refused; uid/gid
  mismatches and `root` test users are rejected.

Suites then run real scenarios from the controller (outside the guests):
missing/replaced mounts, wrong route mapping, rejected soft mounts,
same-size server corruption, and a **real mdma-backend SSH interruption**
while the NFS mount remains available. A run-scoped relay runs inside the
client VM; the NFS profile for this scenario sends the backend's actual SSH
commands through that relay to the server's pinned SSH host key. The test
waits until the active import has written staging bytes through NFS, holds and
cuts its next backend SSH operation, and checks the source claim with a second
independent import while the connection is held. The failed attempt publishes
no media; after restoring the normal SSH route, a new import and separate
verification prove recovery. No controller-side dummy connection is used.
The suite also exercises a **real hard-mount outage** (server vCPUs frozen via
QMP while a worker is on the mount). The
**missing-mount** scenario really unmounts the client mount, proves its
absence and requires mdma to reject the target (export-only manipulation
would test stale handles instead); the mount is restored afterwards. The
landed archive file for the corruption check is determined by an actual
before/after diff through the client's mount (the naming scheme adds
timestamps) and then mapped onto the server archive. The hard-mount
outage check requires a real worker that is demonstrably BLOCKED while
the server is frozen (a worker that finishes early never depended on the
mount), then requires its exit after connectivity returns, an acceptable
EXIT CODE and a successful fresh verification; a still-pending worker
retains ownership and fails the recovery check instead of being assumed
to have stopped. The soft-mount scenario creates a real soft mount and
requires mdma to reject it FOR THE SOFT POLICY - a failed mount attempt or
an unrelated rejection fails acceptance. The controller stays responsive,
source claims are retained, and confirmation is withheld until the worker
exit is proven.

Host prerequisites: any Linux virtualization on the operator's host -
default examples use QEMU/KVM, manual setup for libvirt or equivalent
hypervisors is documented in the provisioning scripts. The default
development container requires no `/dev/kvm`; the opt-in controller
variant (section 8) runs QEMU inside the container with the operator's
KVM access.

Manual VM equivalent: create two VMs on a private network, run the two
provisioning scripts inside them, write the manifest. Recovery after an
outage: restore server connectivity (QMP `cont`), wait for the client
worker, then unmount and remove the owned export entry (see the fixture's
retention reporting).

## 5. Abrupt-restart storage acceptance (disposable client VM)

`scripts/testenv/powerloss.py` drives the operator-controlled procedure:

1. Persistent layout on real disks (destination qcow2, state qcow2,
   unchanged source fixture, marker and result directories under
   `MDMA_VM_STATE`) - shared folders and ephemeral storage are rejected.
2. The controller takes over the ACTUALLY STARTED guest (the documented
   QEMU tooling launches it; the suite reattaches via
   `MDMA_POWERLOSS_GUEST`, default `powerloss`), keeps its handle across
   all boundary scenarios (so the restarted guest's disk locks are never
   orphaned) and starts the shipped harness per boundary with a FRESH
   source fixture (an already imported source would produce no new target
   file); existing target files stay untouched as the no-overwrite
   evidence. A boundary is accepted only with the harness's confirmation
   token - an unobserved, unconfirmed or stale marker fails instead of
   being assumed. The harness synchronizes on the persistence operation
   itself (see `mdma.barriers` and the harness notes above), so a persisted
   receipt without a local commit can never be reported as a publication
   interrupt. Hash measurements that fail are rejected instead of
   being read as "no files".
3. The controller abruptly kills the guest QEMU process (no guest
   shutdown), observes its exit and restarts the SAME persistent disks
   from the recorded command line. Every boundary scenario asserts the
   OVERALL outcome and every required recovery step (source preservation,
   no overwrite, fresh verification AND receipt/journal reconciliation) -
   a boundary can never be reported as passed with incomplete recovery.
4. After the restart it verifies independently: unchanged source hashes,
   no overwritten existing files, fresh `mdma verify` and receipt/journal
   reconciliation (`mdma resume`) before confirmation.

`make test-powerloss` requires the VM environment manifest
(`MDMA_VM_ENVIRONMENT`). The report records the storage stack (filesystem,
disk format, hypervisor and cache settings) and the interruption boundary,
and states explicitly that **a VM stop is not physical-device power-loss
proof**. Process-kill tests on the host are not a substitute and are never
reported as this acceptance.

### Recorded acceptance evidence

The `verify-local-imports` task 4.4 acceptance was executed on 2026-10-10 in
the container controller (`TEST_CONTROLLER=container`) against the persistent
disposable power-loss guest. This is an environment-specific record; it is not
a claim about the designated desktop host or any other machine.

* Commands: `MDMA_VM_STATE=<state> make vm-provision`, then
  `MDMA_VM_STATE=<state> make test-vm-powerloss` (both with
  `TEST_CONTROLLER=container`), where `<state>` is the persistent VM state
  directory.
* Revision `d3a76a986e9aecfc499255b49926dc802ee47413`, `dirty=False`,
  worktree content SHA-256
  `02a760c71228a22aa91a30f35bb7762c229d94e9d7419fd7fbdd40d75453702d`.
* Report (git-ignored):
  `test-results/20261010T170913Z-6ec49309-powerloss/report.json`
  (`mdma.testenv.report` v1; report `run_id` `20261010T170948Z-010f1a20`),
  report.json SHA-256
  `7f13625b21cc72ba778c245032806813b4b5c999d66843ba1e21fdc31c1409f1`;
  `summary.txt` SHA-256
  `1430931dd2dca27f5aa512cd4e09b2df8d657b8e86ff75fafa4153f5f40ae4f5`.
* Outcome `success` (exit code 0); scenarios 4 passed, 0 failed, 0 skipped,
  0 not run; cleanup `complete` (guest exit observed, disk locks released).
* Interruption boundaries: `publication` (marker token `held`),
  `target-receipt` (token `held`) and `local-commit` (token `exited`). Each
  boundary proved a synchronized in-guest persistence barrier, an abrupt QEMU
  stop with observed exit, a restart of the SAME persistent disks, and
  independent recovery: source hashes unchanged, every pre-existing target
  file unchanged, fresh `mdma verify` and `mdma resume` reconciliation.
* Storage stack: QEMU with KVM and `cache=none`; disk images `os.qcow2`,
  `destination.qcow2` and `state.qcow2` (all qcow2) attached in that order;
  the guest target `/srv/mdma-target` is `/dev/vdb` (ext4), the guest state
  `~/.local/state` is `/dev/vdc` (ext4) and the guest root is `/dev/vda1`
  (ext4). The controller-side VM state directory is on ZFS.
* Code binding: the installed guest `mdma` package source fingerprint
  (SHA-256 over the sorted package `.py` files) is
  `81f36351eb4509207f4dfb3182554def4a8a96bd0c04699cb343d0e757db19a1`,
  equal to the current `src/mdma`; the installed wheel SHA-512 is
  `dd238076207c0ccd50064e291b58e2a19703b47de22eb5c9104ebeae924e81f1c5e0965e2b0383828f6b4687df987f2b7982f05c4babc5b89d1a73251c998211`.
* Environment: Debian 13 genericcloud guest (kernel
  `6.12.111+deb13-cloud-amd64`), QEMU `10.0.13`, KVM; base image SHA-512
  `f46f0671a6e5bdec5291ab8972bae2f10e5408c2f64a74078f11efc2f06a436a9d0313ed50e0472542eeabf780e9f7c792ac0a314c6c20507fcd9fd81b468c3d`.

This record documents a VM stop, which is not physical-device power-loss
proof.

## 6. Private D-Bus and Ubuntu desktop preparation

* `make test-dbus` launches both an isolated session test bus
  (`dbus-run-session`) and an isolated **system test bus** (a private
  `dbus-daemon` with a generated `<type>system</type>` configuration
  exported through `DBUS_SYSTEM_BUS_ADDRESS`), and proves through the
  designated Gio interpreter (`.venv-desktop`, distribution Python with
  `--system-site-packages`) that a private service and a subprocess can
  connect and that teardown is clean - without host session/system bus
  passthrough. Missing D-Bus feature contract tests
  (`tests/test_dbus_contracts.py`) fail the suite with exit 3 even though
  the readiness evidence is recorded.
* `make test-desktop` checks the designated environment (Ubuntu 26.04.1,
  GNOME Shell 50, Wayland session) and evaluates the feature-indexed
  checklist (`infra/desktop/checklist.json`) for UDisks, user-service and
  extension sections. Feature implementations are probed first
  (`feature_unavailable`); operator results are recorded with
  `python -m testenv.cli checklist <scenario-id> passed|failed|operator_skipped`.
  No service or extension is ever enabled automatically - those remain
  explicit user choices in their feature acceptance procedures.
* Reader passthrough, disposable cards (including required multi-partition
  and multi-slot UDisks scenarios) and the optional read-only private-camera
  fixtures (`MDMA_PRIVATE_FIXTURES`) are **operator setup steps**.
  Simulated-bus and static GJS results remain distinct from actual
  UDisks, user-service and extension acceptance.

Validating desktop readiness inside the designated session requires the
session itself (task left open until that host/hardware is available);
the readiness command to run there is `make test-env SUITE=desktop`.

Desktop readiness records all prerequisites, even when some are missing:
OS/session, Gio through `.venv-desktop`, existing session/system buses,
UDisks2 and Polkit on the system bus, and the systemd user manager and
notification service on the session bus. Bus queries use `gdbus` from
`libglib2.0-bin`, explicit existing endpoints and bounded timeouts. They
query bus identity or `NameHasOwner`; they do not request service activation
or start a bus. A service without a current owner is reported as missing,
even if it could be activated later. Run these checks in the actual desktop
session, without private test-bus address overrides.

Reader and disposable test-media availability are explicit operator
declarations. After connecting and identifying the intended test hardware:

```sh
export MDMA_DESKTOP_READER_READY=1
export MDMA_DESKTOP_MEDIA_READY=1
make test-env SUITE=desktop
```

Unset values (or values other than `1`) remain unavailable. These declarations
do not inspect, mount or modify media and do not count as device acceptance.
Actual device scenarios and missing mdma features remain separately reported.

## 7. Optional developer-container controller

`TEST_CONTROLLER=host` (default) or `TEST_CONTROLLER=container` selects
where suites orchestrate their resources. Docker and KVM are separate
prerequisites: the remote SSH service needs a reachable daemon; VM suites
need working KVM. Readiness checks only require the selected suite's
capabilities, and an unavailable selected mode fails explicitly - there is
no silent switch and no TCG/emulation fallback.

Enable (once, from the host):

1. Provide nested-or-better KVM (`/dev/kvm` usable by the configured
   user), a reachable Docker daemon and a persistent host directory for
   VM state.
2. Build and recreate with the override:

   ```sh
   export KVM_GID=$(getent group kvm | cut -d: -f3)
   export DOCKER_GID=$(stat -c %g /var/run/docker.sock)
   export VM_STATE_DIR=/var/lib/mdma-vm-state
   make build
   docker compose -f docker-compose.yml -f docker-compose.controller.yml up -d --build mdma
   ```

   or open `.devcontainer/controller/devcontainer.json` in VS Code. The
   override adds only: the tools image (Docker CLI/Compose, QEMU), the
   numeric KVM/daemon-socket groups, `/dev/kvm`, the operator-supplied
   daemon socket and the persistent VM-state bind. No `privileged: true`,
   no blanket devices. Daemon access carries the **authority of that
   daemon** - the operator accepts this by enabling the override.
3. Inside the container: `export TEST_CONTROLLER=container` (set by the
   override) and run suite readiness (`make test-env SUITE=...`) before
   acceptance.

Controller behavior implemented in `scripts/testenv/dockerctl.py` and
`qemu.py`: daemon-host path mapping with verified binds (unmappable paths
are refused before any test data is written; named volumes and explicit
transfer are preferred), endpoint discovery via the owned test network
(service DNS for a local daemon, explicit `MDMA_REMOTE_SERVICE_ENDPOINT`
for a remote daemon), labelled run-owned resources only (no global prune),
QEMU lifecycle through QMP with mandatory KVM, distinct loopback
management forwards plus a private socket network for guest-to-guest NFS
traffic, per-disk writer locks, persistent run manifests and
controller-restart reconciliation (live/stale/unknown; unknown ownership
prevents destructive cleanup). The graphical console of the desktop guest
is exposed via a documented loopback forward; physical USB reader
passthrough is a separate operator step and is **not** granted by `/dev/kvm`
or Docker access.

Disable after safe teardown: stop owned guests/services, then recreate the
container without the override. Disks, manifests and evidence under
`VM_STATE_DIR` survive and are reused or cleaned explicitly.

## 8. Verification status and operator actions

Prerequisite availability is environment-specific and is reported per run
by `make test-env SUITE=<suite>`; do not assume any fixed set of missing
tools. Container-level readiness (OpenSSH client/sshd, bash/zsh, ZIP, D-Bus
tooling, Gio via `.venv-desktop`) is provisioned by the image and bootstrap
targets above. The remaining external requirements are:

* a reachable Docker daemon for the helper-free remote SSH service
  (`test-ssh-remote`); the alternative is a manually provisioned service
  manifest;
* a usable KVM accelerator plus the disposable guests for `test-nfs` and
  `test-powerloss` (the controller mode is recorded in every report);
* the designated Ubuntu 26.04.1 GNOME 50 Wayland session for `test-desktop`,
  and a physical reader plus disposable media for its device scenarios.

Those external/hardware requirements remain explicitly open where the host
does not provide them; the tooling reports each missing prerequisite with an
operator action instead of passing a mock result, and an environment
readiness check never counts as feature acceptance.

### Removable-media feature acceptance

The UDisks adapter and private wire contract are implemented. Run
`make test-dbus` for synthetic D-Bus acceptance; use the required
`udisks.*` checklist entries for actual Ubuntu/Polkit/media acceptance.
Fixture requirements, execution steps and the current unavailable real
hardware result are recorded in [removable-media-acceptance.md](removable-media-acceptance.md).
