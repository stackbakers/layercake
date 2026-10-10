"""Direct QEMU lifecycle control for VM acceptance suites.

The controller (host operator or the opt-in developer-container variant)
runs architecture-matched QEMU processes as the normal user with KVM
explicitly selected. There is no software-emulation fallback: if usable
KVM is missing, the launch fails with the operator action instead.

Responsibilities implemented here:

* QMP client for lifecycle queries and management,
* per-disk writer locks held for the lifetime of a guest,
* persistent run manifests outside the container writable layer,
* controller-restart reconciliation (live/stale/unknown),
* abrupt guest stop without guest shutdown (SIGKILL, exit observed).

Privileged mount/export administration stays inside the guests; nothing
here touches the host's exports or the developer container itself.
"""

from __future__ import annotations

import errno
import fcntl
import json
import os
import shutil
import signal
import socket
import subprocess
import time
from dataclasses import dataclass, field

from . import checks

MANIFEST_SCHEMA = "mdma.vm.manifest"
MANIFEST_VERSION = 1

#: Persistent VM state root. MUST be a persistent bind/volume so disks,
#: manifests and results survive container recreation.
STATE_ROOT = os.environ.get("MDMA_VM_STATE", os.path.join(".run", "vm"))
QEMU_BINARY = os.environ.get("MDMA_QEMU", "qemu-system-x86_64")

#: Tag used to recognize our own QEMU processes during reconciliation.
PROCESS_TAG = "mdma-test-vm"


class VmError(RuntimeError):
    """A guest lifecycle operation failed."""


class DiskBusy(VmError):
    """Another live writer owns the disk."""


# --- QMP --------------------------------------------------------------------


class QmpClient:
    """Minimal QEMU machine-protocol client over a Unix socket."""

    def __init__(self, path: str, timeout: float = 10.0):
        self.path = path
        self.timeout = timeout
        self._sock: socket.socket | None = None
        self._buffer = b""

    def __enter__(self) -> QmpClient:
        self.connect()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def connect(self) -> dict:
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.settimeout(self.timeout)
        self._sock.connect(self.path)
        greeting = json.loads(self._read_message())
        if greeting.get("event") == "GUEST_PANICKED":  # pragma: no cover - defensive
            raise VmError("guest panicked before the QMP greeting")
        response = self.execute("qmp_capabilities")
        if "return" not in response:
            raise VmError(f"qmp_capabilities failed: {response}")
        return greeting

    def execute(self, command: str, **arguments) -> dict:
        payload = {"execute": command}
        if arguments:
            payload["arguments"] = arguments
        self._send(payload)
        while True:
            message = json.loads(self._read_message())
            if "event" in message:  # asynchronous events are skipped
                continue
            return message

    def query_status(self) -> dict:
        return self.execute("query-status")

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:  # pragma: no cover - defensive
                pass
            self._sock = None

    def _send(self, payload: dict) -> None:
        assert self._sock is not None
        self._sock.sendall(json.dumps(payload).encode("ascii") + b"\n")

    def _read_message(self) -> str:
        assert self._sock is not None
        while b"\n" not in self._buffer:
            chunk = self._sock.recv(65536)
            if not chunk:
                raise VmError("QMP connection closed before a complete message")
            self._buffer += chunk
        line, _, self._buffer = self._buffer.partition(b"\n")
        return line.decode("utf-8")


# --- disk locks ---------------------------------------------------------------


class DiskLock:
    """Advisory whole-file lock preventing concurrent disk writers.

    The lock file lives next to the disk image and is held on an open
    file descriptor for the guest's lifetime; a crashed controller
    releases it automatically while the persistent manifest records the
    owner for reconciliation.
    """

    def __init__(self, disk_path: str):
        self.disk_path = disk_path
        self.lock_path = disk_path + ".lock"
        self._fd: int | None = None

    def acquire(self) -> None:
        directory = os.path.dirname(self.lock_path)
        os.makedirs(directory, exist_ok=True)
        fd = os.open(self.lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            os.close(fd)
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                raise DiskBusy(
                    f"disk {self.disk_path} is already locked by another writer"
                ) from exc
            raise
        os.truncate(fd, 0)
        os.write(fd, f"{os.getpid()}\n{PROCESS_TAG}\n".encode("ascii"))
        self._fd = fd

    def release(self) -> None:
        if self._fd is not None:
            fcntl.flock(self._fd, fcntl.LOCK_UN)
            os.close(self._fd)
            self._fd = None

    def __enter__(self) -> DiskLock:
        self.acquire()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.release()


# --- run manifests --------------------------------------------------------------


@dataclass
class GuestRecord:
    name: str
    pid: int | None = None
    qmp_socket: str = ""
    disks: list[str] = field(default_factory=list)
    management_forward: tuple[str, int] | None = None  # (host, port) for guest SSH
    private_endpoint: str = ""  # guest-to-guest socket netdev endpoint
    accelerator: str = "kvm"
    cache_mode: str = "none"
    #: Exact QEMU command line used at launch, so an abrupt-restart
    #: procedure can restart the SAME guest with the SAME persistent disks.
    argv: list[str] = field(default_factory=list)
    process_start_ticks: int | None = None
    boot_id: str = ""


def state_path(name: str, state_root: str = STATE_ROOT) -> str:
    return os.path.join(state_root, f"{name}.manifest.json")


def write_manifest(guest: GuestRecord, state_root: str = STATE_ROOT) -> str:
    os.makedirs(state_root, exist_ok=True)
    path = state_path(guest.name, state_root)
    payload = {
        "schema": MANIFEST_SCHEMA,
        "schema_version": MANIFEST_VERSION,
        "guest": guest.name,
        "pid": guest.pid,
        "qmp_socket": guest.qmp_socket,
        "disks": guest.disks,
        "management_forward": list(guest.management_forward or ()),
        "private_endpoint": guest.private_endpoint,
        "accelerator": guest.accelerator,
        "cache_mode": guest.cache_mode,
        "argv": guest.argv,
        "owner_tag": PROCESS_TAG,
        "process_start_ticks": guest.process_start_ticks,
        "boot_id": guest.boot_id,
    }
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2, sort_keys=True)
        stream.write("\n")
    return path


def load_manifest(name: str, state_root: str = STATE_ROOT) -> GuestRecord | None:
    path = state_path(name, state_root)
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as stream:
        payload = json.load(stream)
    if payload.get("schema") != MANIFEST_SCHEMA:
        raise VmError(f"{path} is not a VM run manifest")
    if payload.get("owner_tag") != PROCESS_TAG or payload.get("guest") != name:
        raise VmError(f"{path} has unknown guest ownership")
    return GuestRecord(
        name=payload["guest"],
        pid=payload.get("pid"),
        qmp_socket=payload.get("qmp_socket", ""),
        disks=list(payload.get("disks", [])),
        management_forward=tuple(payload.get("management_forward") or ()) or None,
        private_endpoint=payload.get("private_endpoint", ""),
        accelerator=payload.get("accelerator", "kvm"),
        cache_mode=payload.get("cache_mode", "none"),
        argv=list(payload.get("argv", [])),
        process_start_ticks=payload.get("process_start_ticks"),
        boot_id=payload.get("boot_id", ""),
    )


# --- process reconciliation -----------------------------------------------------


def _process_identity(pid: int) -> dict:
    with open(f"/proc/{pid}/stat", "rb") as stream:
        start_ticks = int(stream.read().rpartition(b")")[2].split()[19])
    with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as stream:
        boot_id = stream.read().strip()
    with open(f"/proc/{pid}/cmdline", "rb") as stream:
        argv = [os.fsdecode(value) for value in stream.read().split(b"\0") if value]
    return {
        "process_start_ticks": start_ticks,
        "boot_id": boot_id,
        "argv": argv,
        "executable": os.readlink(f"/proc/{pid}/exe"),
    }


def _process_is_ours(guest: GuestRecord) -> bool:
    """Match the concrete process and resources, including legacy manifests.

    Legacy manifests can be adopted only with an exact command/executable
    match. Reattach then persists the generation before returning a handle.
    """
    if not guest.pid or not guest.argv:
        return False
    try:
        identity = _process_identity(guest.pid)
        executable = os.path.realpath(shutil.which(guest.argv[0]) or guest.argv[0])
        if identity["argv"] != guest.argv or identity["executable"] != executable:
            return False
        if guest.process_start_ticks is not None and (
            identity["process_start_ticks"] != guest.process_start_ticks
            or identity["boot_id"] != guest.boot_id
        ):
            return False
        if os.path.basename(executable).startswith("qemu-system-"):
            argv = guest.argv
            if argv[argv.index("-name") + 1] != f"{PROCESS_TAG}-{guest.name}":
                return False
            if argv[argv.index("-qmp") + 1] != f"unix:{guest.qmp_socket},server,nowait":
                return False
            drives = [argv[i + 1] for i, value in enumerate(argv) if value == "-drive"]
            expected = [
                f"file={disk},format=qcow2,if=virtio,cache={guest.cache_mode}"
                for disk in guest.disks
            ]
            if drives != expected:
                return False
        return True
    except (OSError, ValueError, IndexError):
        return False


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError as exc:
        return exc.errno == errno.EPERM
    # A zombie group leader may still have I/O threads exiting. Those
    # threads can retain disk/PID-file locks, so inspect the whole group.
    try:
        with open(f"/proc/{pid}/stat", "rb") as stream:
            stat = stream.read()
        state = stat.rpartition(b")")[2].split()[0]
        if state != b"Z":
            return True
        for tid in os.listdir(f"/proc/{pid}/task"):
            try:
                with open(f"/proc/{pid}/task/{tid}/stat", "rb") as stream:
                    thread_state = stream.read().rpartition(b")")[2].split()[0]
                if thread_state not in (b"Z", b"X"):
                    return True
            except FileNotFoundError:
                continue
            except (OSError, IndexError):
                return True  # Exit remains unproven when a task cannot be inspected.
        return False
    except FileNotFoundError:  # procfs entry vanished: exited
        return False
    except (OSError, IndexError):
        return True  # An inspection failure cannot establish exit.


def reconcile(state_root: str = STATE_ROOT) -> dict:
    """Reconcile manifests, live processes and disk locks after a restart.

    Live guests keep their records; dead ones have their stale manifests
    reported for removal; disks locked without a live owner are reported
    as stale locks. Disks owned by an unknown (non-mdma) process are never
    cleaned up destructively.
    """
    report: dict = {"live": [], "stale": [], "unknown": [], "stale_locks": []}
    if not os.path.isdir(state_root):
        return report
    for filename in sorted(os.listdir(state_root)):
        if not filename.endswith(".manifest.json"):
            continue
        name = filename[: -len(".manifest.json")]
        guest = load_manifest(name, state_root)
        if guest is None:
            continue
        if guest.pid and _pid_alive(guest.pid) and _process_is_ours(guest):
            report["live"].append(guest.name)
            continue
        if guest.pid and _pid_alive(guest.pid) and not _process_is_ours(guest):
            # The recorded pid now belongs to a different program; the
            # ownership is uncertain, so nothing destructive happens.
            report["unknown"].append(guest.name)
            continue
        report["stale"].append(guest.name)
        for disk in guest.disks:
            lock_path = disk + ".lock"
            if os.path.exists(lock_path):
                probe_fd = os.open(lock_path, os.O_RDWR)
                try:
                    fcntl.flock(probe_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fcntl.flock(probe_fd, fcntl.LOCK_UN)
                    report["stale_locks"].append(lock_path)
                except OSError:
                    pass  # still held by someone else; leave it alone
                finally:
                    os.close(probe_fd)
    return report


# --- guest launch ----------------------------------------------------------------


def build_qemu_argv(
    guest: GuestRecord,
    *,
    memory_mb: int = 2048,
    smp: int = 2,
    kernel_image: str | None = None,
    install_iso: str | None = None,
    extra_netdev: str | None = None,
) -> list[str]:
    """Build the QEMU command line. KVM is mandatory, never optional.

    Readiness requires an actually creatable VM (KVM_CREATE_VM + vCPU),
    not just a device node - and there is no emulation fallback.
    """
    kvm = checks.kvm_vm_creation_check()
    if not kvm.available:
        raise VmError(f"KVM is required and not usable: {kvm.detail} (action: {kvm.action})")
    if shutil.which(QEMU_BINARY) is None:
        raise VmError(f"{QEMU_BINARY} is not installed (action: install qemu-system-x86)")
    argv = [
        QEMU_BINARY,
        "-name",
        f"{PROCESS_TAG}-{guest.name}",
        "-machine",
        "q35,accel=kvm",
        "-cpu",
        "host",
        "-m",
        str(memory_mb),
        "-smp",
        str(smp),
        "-display",
        "none",
        "-qmp",
        f"unix:{guest.qmp_socket},server,nowait",
        "-pidfile",
        os.path.join(os.path.dirname(guest.qmp_socket), f"{guest.name}.pid"),
    ]
    for disk in guest.disks:
        argv += [
            "-drive",
            f"file={disk},format=qcow2,if=virtio,cache={guest.cache_mode}",
        ]
    # User-mode networking with a distinct loopback management forward.
    if guest.management_forward:
        host, port = guest.management_forward
        argv += [
            "-netdev",
            f"user,id=mgmt,hostfwd=tcp:{host}:{port}-:22",
            "-device",
            "virtio-net-pci,netdev=mgmt",
        ]
    # Private guest-to-guest socket network for NFS traffic.
    if guest.private_endpoint:
        if extra_netdev:
            raise VmError("private_endpoint and extra_netdev are mutually exclusive")
        listen = guest.private_endpoint.startswith("listen:")
        endpoint = guest.private_endpoint.split(":", 1)[1]
        mode = "listen" if listen else "connect"
        argv += [
            "-netdev",
            f"socket,id=private,{mode}={endpoint}",
            "-device",
            "virtio-net-pci,netdev=private",
        ]
    if kernel_image:
        argv += ["-kernel", kernel_image]
    if install_iso:
        argv += ["-cdrom", install_iso, "-boot", "d"]
    return argv


@dataclass
class GuestHandle:
    """Live handle for a started guest; holds the disk locks.

    The lock file descriptors stay open for the guest's lifetime, so no
    second writer can acquire a disk while the guest runs - even though
    the controller process itself keeps running. After a controller
    restart, :func:`reattach` re-establishes the locks from the persistent
    manifest; :func:`stop_guest` releases them only once the guest exit is
    proven.
    """

    guest: GuestRecord
    locks: list[DiskLock] = field(default_factory=list)

    @property
    def pid(self) -> int | None:
        return self.guest.pid

    def release_locks(self) -> None:
        for lock in self.locks:
            lock.release()
        self.locks.clear()


def launch(
    guest: GuestRecord,
    *,
    state_root: str = STATE_ROOT,
    timeout: float = 120.0,
    qemu_argv: list[str] | None = None,
) -> GuestHandle:
    """Start a guest and RETURN A HANDLE HOLDING THE DISK LOCKS.

    The locks stay held until the guest exit is proven (see
    :func:`stop_guest`). On failure the started process is stopped and its
    exit PROVEN before the locks are released; if the exit cannot be
    proven, the locks are RETAINED and the error says so - a running guest
    is never left behind without its disk protection. Duplicate startup
    against a live guest is refused.
    """
    if not guest.disks:
        raise VmError("refusing to start a guest without explicit test disks")
    existing = load_manifest(guest.name, state_root)
    if existing and existing.pid and _pid_alive(existing.pid):
        if not _process_is_ours(existing):
            raise VmError(f"guest {guest.name!r} ownership is uncertain; refusing startup")
        raise DiskBusy(
            f"guest {guest.name} is already running (pid {existing.pid}); "
            "refusing duplicate startup"
        )
    locks: list[DiskLock] = []
    process: subprocess.Popen | None = None
    argv: list[str] = []
    try:
        for disk in guest.disks:
            lock = DiskLock(disk)
            lock.acquire()
            locks.append(lock)
        argv = qemu_argv or build_qemu_argv(guest)
        guest.argv = list(argv)
        os.makedirs(os.path.dirname(guest.qmp_socket), exist_ok=True)
        log_path = os.path.join(os.path.dirname(guest.qmp_socket), f"{guest.name}.qemu.log")
        with open(log_path, "ab") as log:
            process = subprocess.Popen(
                argv, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True
            )
        guest.pid = process.pid
        identity = _process_identity(process.pid)
        guest.process_start_ticks = identity["process_start_ticks"]
        guest.boot_id = identity["boot_id"]
        write_manifest(guest, state_root)
        # Confirm the guest actually started under KVM; no TCG fallback.
        deadline = time.monotonic() + timeout
        last = ""
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise VmError(
                    f"qemu exited during startup (rc={process.returncode}); see {log_path}"
                )
            try:
                with QmpClient(guest.qmp_socket) as client:
                    status = client.query_status()
                    if status.get("return", {}).get("status") == "running":
                        return GuestHandle(guest=guest, locks=locks)
                    last = str(status)
            except (OSError, VmError) as exc:
                last = str(exc)
            time.sleep(0.2)
        raise VmError(f"guest {guest.name} did not reach the running state: {last}")
    except BaseException as exc:
        # Never release the disk locks while a started guest might still be
        # running: stop it first and require a PROVEN exit.
        if process is not None and guest.pid is not None:
            stop = (
                {"exit_observed": True} if process.poll() is not None
                else abrupt_stop(guest.pid, guest=guest)
            )
            if not stop["exit_observed"]:
                raise VmError(
                    f"guest {guest.name} failed to start and its exit could not be "
                    f"proven ({stop['detail']}); disk locks are RETAINED - "
                    "reconcile before the next attempt"
                ) from exc
        for lock in locks:
            lock.release()
        raise


def stop_guest(handle: GuestHandle, *, state_root: str = STATE_ROOT) -> dict:
    """Abruptly stop the guest; release its locks only after proven exit."""
    stop = abrupt_stop(handle.pid, guest=handle.guest)
    if stop["exit_observed"]:
        handle.release_locks()
        manifest_path = state_path(handle.guest.name, state_root)
        if os.path.exists(manifest_path):
            os.unlink(manifest_path)
    return stop


def reattach(name: str, *, state_root: str = STATE_ROOT) -> GuestHandle:
    """Re-establish disk locks for a live guest after a controller restart.

    The persistent manifest identifies the guest's QEMU process; the locks
    are acquired again so concurrent writers stay excluded for the rest of
    the guest's lifetime. A guest that is no longer running is reported as
    stale instead of being adopted.
    """
    guest = load_manifest(name, state_root)
    if guest is None:
        raise VmError(f"no run manifest for guest {name!r}")
    if not guest.pid or not _pid_alive(guest.pid) or not _process_is_ours(guest):
        raise VmError(
            f"guest {name!r} is not live (pid {guest.pid}); reconcile first"
        )
    if guest.process_start_ticks is None:
        identity = _process_identity(guest.pid)
        guest.process_start_ticks = identity["process_start_ticks"]
        guest.boot_id = identity["boot_id"]
    if not _process_is_ours(guest):
        raise VmError(f"guest {name!r} changed during ownership verification")
    locks: list[DiskLock] = []
    try:
        for disk in guest.disks:
            lock = DiskLock(disk)
            lock.acquire()
            locks.append(lock)
    except BaseException:
        for lock in locks:
            lock.release()
        raise
    write_manifest(guest, state_root)
    return GuestHandle(guest=guest, locks=locks)


def relaunch(name: str, *, state_root: str = STATE_ROOT, timeout: float = 120.0) -> GuestHandle:
    """Restart the SAME persistent disks after an abrupt guest stop.

    Uses the exact command line recorded in the manifest, so abrupt-restart
    acceptance restarts the interrupted guest instead of substituting a
    fresh machine. A still-live guest is refused.
    """
    guest = load_manifest(name, state_root)
    if guest is None:
        raise VmError(f"no run manifest for guest {name!r}")
    if not guest.argv:
        raise VmError(f"guest {name!r} has no recorded command line to restart with")
    if guest.pid and _pid_alive(guest.pid):
        if not _process_is_ours(guest):
            raise VmError(f"guest {name!r} ownership is uncertain; refusing restart")
        raise DiskBusy(f"guest {name!r} is still running; stop it first")
    fresh = GuestRecord(
        name=guest.name,
        qmp_socket=guest.qmp_socket,
        disks=list(guest.disks),
        management_forward=guest.management_forward,
        private_endpoint=guest.private_endpoint,
        accelerator=guest.accelerator,
        cache_mode=guest.cache_mode,
        argv=list(guest.argv),
    )
    return launch(fresh, state_root=state_root, timeout=timeout, qemu_argv=list(guest.argv))


def query_status(qmp_socket: str) -> dict:
    """Return the guest run state through QMP (controller responsiveness)."""
    with QmpClient(qmp_socket) as client:
        return client.query_status()


def qmp_suspend(qmp_socket: str) -> None:
    """Freeze the guest vCPUs (QMP stop) to simulate a server outage."""
    with QmpClient(qmp_socket) as client:
        result = client.execute("stop")
        if "return" not in result:
            raise VmError(f"QMP stop failed: {result}")


def qmp_resume(qmp_socket: str) -> None:
    """Resume the guest vCPUs (QMP cont) after a simulated outage."""
    with QmpClient(qmp_socket) as client:
        result = client.execute("cont")
        if "return" not in result:
            raise VmError(f"QMP cont failed: {result}")


def abrupt_stop(
    pid: int | None, timeout: float = 30.0, *, guest: GuestRecord | None = None
) -> dict:
    """Stop one guest process WITHOUT guest shutdown and observe its exit.

    This is the interruption primitive for abrupt-restart acceptance: the
    guest kernel never gets a chance to clean up. Returns whether the exit
    was actually observed.
    """
    if pid is None or not _pid_alive(pid):
        return {"stopped": False, "exit_observed": False, "detail": "process not running"}
    try:
        pidfd = os.pidfd_open(pid)
    except ProcessLookupError:
        return {"stopped": False, "exit_observed": True, "detail": "already gone"}
    try:
        if guest is not None and (guest.pid != pid or not _process_is_ours(guest)):
            raise VmError(
                f"guest {guest.name!r} ownership is uncertain; refusing to stop pid {pid}"
            )
        try:
            signal.pidfd_send_signal(pidfd, signal.SIGKILL)
        except ProcessLookupError:
            return {"stopped": True, "exit_observed": True, "detail": "already gone"}
    finally:
        os.close(pidfd)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            return {"stopped": True, "exit_observed": True, "detail": "process exited"}
        time.sleep(0.1)
    return {"stopped": True, "exit_observed": False, "detail": "exit not observed in time"}
