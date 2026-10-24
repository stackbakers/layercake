"""Environment, tool and feature prerequisite checks.

Every check returns a :class:`CheckResult` whose status is one of:

* ``ok`` - the prerequisite is usable,
* ``missing`` - the tool/feature is not present,
* ``unusable`` - present but not usable for the configured user.

Checks never modify the system. Version strings are sanitized before they
reach an evidence report (see :mod:`testenv.report`).
"""

from __future__ import annotations

import fcntl
import importlib.util
import os
import platform
import re
import shutil
import subprocess
from dataclasses import dataclass

#: KVM ioctl request numbers (see <linux/kvm.h>).
KVM_GET_API_VERSION = 0xAE00
KVM_CREATE_VM = 0xAE01
KVM_CREATE_VCPU = 0xAE41
KVM_EXPECTED_API_VERSION = 12

_SSHD_CANDIDATES = (
    os.environ.get("MDMA_TEST_SSHD"),
    "/usr/sbin/sshd",
    "/usr/local/sbin/sshd",
)

_SANITIZED = re.compile(r"[\x00-\x1f\x7f]")


@dataclass(frozen=True)
class CheckResult:
    """Outcome of a single prerequisite check."""

    name: str
    status: str  # "ok" | "missing" | "unusable"
    detail: str = ""
    version: str | None = None
    action: str = ""

    @property
    def available(self) -> bool:
        return self.status == "ok"

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status,
            "detail": self.detail,
            "version": self.version,
            "action": self.action,
        }


def _clean(text: str) -> str:
    return _SANITIZED.sub(" ", text).strip()


def _probe_version(argv: list[str]) -> str | None:
    try:
        result = subprocess.run(
            argv, capture_output=True, text=True, timeout=15, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    line = (result.stdout or result.stderr).strip().splitlines()
    return _clean(line[0]) if line else None


def tool_check(name: str, binary: str, version_argv: list[str] | None = None) -> CheckResult:
    """Check that ``binary`` is an executable on PATH."""
    path = shutil.which(binary)
    if path is None:
        return CheckResult(
            name,
            "missing",
            f"{binary} is not on PATH",
            action=f"install the package providing {binary}",
        )
    version = _probe_version(version_argv) if version_argv else None
    return CheckResult(name, "ok", path, version=version)


def ssh_client_check() -> CheckResult:
    return tool_check("ssh", "ssh", ["ssh", "-V"])


def ssh_keygen_check() -> CheckResult:
    return tool_check("ssh-keygen", "ssh-keygen", ["ssh-keygen", "-V"])


def sshd_check() -> CheckResult:
    """Check that a runnable sshd exists (executability, not installation)."""
    for candidate in _SSHD_CANDIDATES:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return CheckResult("sshd", "ok", candidate)
    return CheckResult(
        "sshd",
        "missing",
        "no runnable sshd executable is available",
        action="install openssh-server, or point MDMA_TEST_SSHD at an sshd binary",
    )


def exiftool_check() -> CheckResult:
    return tool_check("exiftool", "exiftool", ["exiftool", "-ver"])


def zip_check() -> CheckResult:
    return tool_check("zip", "zip", ["zip", "--version"])


def dbus_run_session_check() -> CheckResult:
    return tool_check("dbus-run-session", "dbus-run-session", ["dbus-run-session", "--help"])


def gjs_check() -> CheckResult:
    return tool_check("gjs", "gjs", ["gjs", "--version"])


def desktop_python() -> str:
    """Resolve the designated desktop interpreter.

    Prefers ``MDMA_DESKTOP_PYTHON``, then the ``.venv-desktop`` created by
    ``make bootstrap-desktop`` (distribution Python with
    ``--system-site-packages``), then the system ``python3``.
    """
    explicit = os.environ.get("MDMA_DESKTOP_PYTHON")
    if explicit:
        return explicit
    candidate = os.path.join(os.getcwd(), ".venv-desktop", "bin", "python")
    if os.access(candidate, os.X_OK):
        return candidate
    return "python3"


def gio_check(python: str | None = None) -> CheckResult:
    """Check that Gio (python3-gi) is importable with the given interpreter."""
    interpreter = python or desktop_python()
    if shutil.which(interpreter) is None:
        return CheckResult(
            "gio", "missing", f"{interpreter} not found", action="run make bootstrap-desktop"
        )
    probe = (
        "import gi; from gi.repository import Gio; print(gi.__version__ or 'gi')"
    )
    try:
        result = subprocess.run(
            [interpreter, "-c", probe],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return CheckResult(
            "gio", "unusable", f"probe failed: {exc}", action="run make bootstrap-desktop"
        )
    if result.returncode != 0:
        detail = (
            _clean(result.stderr.strip().splitlines()[-1])
            if result.stderr.strip()
            else "Gio import failed"
        )
        return CheckResult(
            "gio",
            "missing",
            detail,
            action="install python3-gi/gir1.2-glib-2.0 and run make bootstrap-desktop",
        )
    return CheckResult("gio", "ok", f"importable via {interpreter}", version=_clean(result.stdout))


def docker_daemon_check(binary: str | None = None) -> CheckResult:
    """Check daemon reachability/authorization, not just CLI presence."""
    cli = binary or os.environ.get("DOCKER_CMD") or "docker"
    if shutil.which(cli) is None:
        return CheckResult(
            "docker_daemon",
            "missing",
            f"{cli} CLI is not on PATH",
            action="install Docker CLI/Compose or use the opt-in tools image",
        )
    try:
        result = subprocess.run(
            [cli, "version", "--format", "{{.Server.Version}}"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return CheckResult(
            "docker_daemon",
            "unusable",
            f"probe failed: {exc}",
            action="check DOCKER_HOST and daemon health",
        )
    if result.returncode != 0:
        stderr = _clean(result.stderr.strip())
        lowered = stderr.lower()
        if "permission denied" in lowered:
            action = (
                "add the configured user to the daemon socket group (numeric gid) "
                "or fix DOCKER_HOST"
            )
        elif (
            "cannot connect" in lowered
            or "connection refused" in lowered
            or "is the docker daemon running" in lowered
        ):
            action = "make the configured daemon reachable via DOCKER_HOST or start it"
        else:
            action = "verify DOCKER_HOST/daemon authorization for the configured user"
        return CheckResult("docker_daemon", "unusable", stderr[-300:], action=action)
    return CheckResult("docker_daemon", "ok", "daemon reachable", version=_clean(result.stdout))


def _open_kvm_device(path: str) -> tuple[int | None, CheckResult | None]:
    if not os.path.exists(path):
        return None, CheckResult(
            "kvm",
            "missing",
            f"{path} does not exist",
            action=(
                "provide KVM access (nested virtualization included) "
                "or run VM suites on the host"
            ),
        )
    try:
        return os.open(path, os.O_RDWR), None
    except OSError as exc:
        return None, CheckResult(
            "kvm",
            "unusable",
            f"cannot open {path}: {exc.strerror}",
            action="add the configured user to the numeric group of /dev/kvm",
        )


def kvm_device_check() -> CheckResult:
    """Check /dev/kvm exists AND reports a usable KVM API level."""
    path = os.environ.get("MDMA_KVM_DEVICE", "/dev/kvm")
    fd, failure = _open_kvm_device(path)
    if failure is not None:
        return failure
    try:
        # KVM_GET_API_VERSION returns the version as the ioctl RETURN VALUE.
        version = int(fcntl.ioctl(fd, KVM_GET_API_VERSION, 0))
    except OSError as exc:
        return CheckResult(
            "kvm",
            "unusable",
            f"KVM API probe failed: {exc.strerror}",
            action="verify kernel KVM support for the configured user",
        )
    finally:
        os.close(fd)
    if version < KVM_EXPECTED_API_VERSION:
        return CheckResult(
            "kvm",
            "unusable",
            f"KVM API version {version} is too old (need >= {KVM_EXPECTED_API_VERSION})",
            action="update the host kernel",
        )
    return CheckResult("kvm", "ok", f"{path} usable, KVM API v{version}", version=str(version))


def kvm_vm_creation_check(path: str | None = None) -> CheckResult:
    """Prove a VM and one vCPU can actually be created for this user.

    A CLI binary or a device node alone never establishes readiness: the
    creation of a real (empty) VM via KVM_CREATE_VM plus KVM_CREATE_VCPU
    is the minimum usable-acceleration proof.
    """
    device = path or os.environ.get("MDMA_KVM_DEVICE", "/dev/kvm")
    device_check = kvm_device_check()
    if not device_check.available:
        return CheckResult(
            "kvm_vm",
            device_check.status,
            f"device check failed: {device_check.detail}",
            action=device_check.action,
        )
    fd, failure = _open_kvm_device(device)
    if failure is not None:
        return CheckResult("kvm_vm", failure.status, failure.detail, action=failure.action)
    vm_fd: int | None = None
    try:
        vm_fd = int(fcntl.ioctl(fd, KVM_CREATE_VM, 0))
        if vm_fd < 0:
            raise OSError("KVM_CREATE_VM returned a negative descriptor")
        vcpu_fd = int(fcntl.ioctl(vm_fd, KVM_CREATE_VCPU, 0))
        if vcpu_fd < 0:
            raise OSError("KVM_CREATE_VCPU returned a negative descriptor")
        os.close(vcpu_fd)
    except OSError as exc:
        return CheckResult(
            "kvm_vm",
            "unusable",
            f"KVM VM creation failed for the configured user: {exc}",
            action=(
                "verify nested/KVM permissions for the configured user; "
                "no emulation fallback exists"
            ),
        )
    finally:
        if vm_fd is not None and vm_fd >= 0:
            os.close(vm_fd)
        os.close(fd)
    return CheckResult("kvm_vm", "ok", "KVM VM and vCPU creation works")


def qemu_check() -> CheckResult:
    binary = os.environ.get("MDMA_QEMU", "qemu-system-x86_64")
    result = tool_check("qemu", binary, [binary, "--version"])
    if result.available:
        result = CheckResult("qemu", "ok", result.detail, version=result.version)
    return result


def desktop_session_check() -> CheckResult:
    """Check for a supported GNOME Shell Wayland session (GNOME 50, Ubuntu 26.04)."""
    session = os.environ.get("XDG_SESSION_TYPE", "")
    if session != "wayland":
        return CheckResult(
            "desktop_session",
            "missing",
            f"XDG_SESSION_TYPE={session or 'unset'} is not wayland",
            action=(
                "run desktop suites inside the designated "
                "Ubuntu 26.04.1 GNOME 50 Wayland session"
            ),
        )
    version = _probe_version(["gnome-shell", "--version"])
    if version is None:
        return CheckResult(
            "desktop_session",
            "missing",
            "gnome-shell is not runnable",
            action="run desktop suites in the GNOME session, not a plain container",
        )
    if " 50" not in version and not version.startswith("GNOME Shell 50"):
        return CheckResult(
            "desktop_session",
            "unusable",
            f"unsupported session: {version}",
            action="use the designated Ubuntu 26.04.1 GNOME Shell 50 environment",
        )
    return CheckResult("desktop_session", "ok", version, version=version)


def parse_os_release(text: str) -> dict:
    """Parse KEY=value lines from an os-release file."""
    release: dict = {}
    for line in text.splitlines():
        key, _, value = line.partition("=")
        key = key.strip()
        if not key:
            continue
        release[key] = value.strip().strip('"')
    return release


def os_release_check(os_release_path: str = "/etc/os-release") -> CheckResult:
    """Check the designated Ubuntu 26.04.1 desktop environment."""
    try:
        with open(os_release_path, encoding="utf-8") as stream:
            release = parse_os_release(stream.read())
    except OSError:
        return CheckResult(
            "os_release",
            "missing",
            f"cannot read {os_release_path}",
            action="run desktop suites in the designated Ubuntu 26.04.1 VM",
        )
    distro_id = release.get("ID", "")
    version = release.get("VERSION_ID", "")
    if distro_id != "ubuntu" or version != "26.04":
        return CheckResult(
            "os_release",
            "unusable",
            f"unsupported environment: {distro_id or 'unknown'} {version or 'unknown'}",
            action="use the designated Ubuntu 26.04.1 desktop VM",
        )
    return CheckResult("os_release", "ok", f"Ubuntu {version}", version=version)


def kernel_release() -> str:
    return platform.release()


#: Feature probes: implementation presence for features owned by other
#: changes. A suite that requires an absent feature reports it as
#: ``feature_unavailable`` instead of passing an empty run.
FEATURE_PROBES: dict[str, tuple[str, str]] = {
    "dbus_contracts": ("tests/test_dbus_contracts.py", "D-Bus feature contract tests"),
    "udisks_service": ("src/mdma/udisks_service.py", "UDisks device service implementation"),
    "user_service": ("src/mdma/user_service.py", "systemd user-service integration"),
    "gnome_extension": ("src/mdma/gnome_extension.py", "GNOME extension helpers"),
}


def feature_check(feature_id: str) -> CheckResult:
    try:
        module, description = FEATURE_PROBES[feature_id]
    except KeyError:  # pragma: no cover - registry guard
        return CheckResult(f"feature:{feature_id}", "unusable", "unknown feature probe")
    spec_name = module.replace("/", ".").removesuffix(".py")
    try:
        spec_found = importlib.util.find_spec(spec_name) is not None
    except (ImportError, ValueError):
        spec_found = False
    if not spec_found and not os.path.exists(os.path.join(os.getcwd(), module)):
        return CheckResult(
            f"feature:{feature_id}",
            "missing",
            f"{description} is not implemented ({module} absent)",
            action="implement the feature change before requesting its acceptance",
        )
    return CheckResult(f"feature:{feature_id}", "ok", description)


def desktop_bus_check(name: str, bus: str, service: str | None = None) -> CheckResult:
    """Query existing bus names without activating services or launching a bus."""
    action = (
        "run in the Ubuntu GNOME session and make the required "
        f"{service or bus + ' bus'} available; no service is enabled automatically"
    )
    if not shutil.which("gdbus"):
        return CheckResult(name, "missing", "gdbus is not on PATH", action="install libglib2.0-bin")
    address = os.environ.get(
        "DBUS_SESSION_BUS_ADDRESS" if bus == "session" else "DBUS_SYSTEM_BUS_ADDRESS", ""
    )
    if not address:
        path = (
            os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/nonexistent"), "bus")
            if bus == "session" else "/run/dbus/system_bus_socket"
        )
        if not os.path.exists(path):
            return CheckResult(name, "missing", f"no existing {bus} bus endpoint", action=action)
        address = "unix:path=" + path
    method = "NameHasOwner" if service else "GetId"
    argv = [
        "gdbus", "call", "--address", address, "--timeout", "5",
        "--dest", "org.freedesktop.DBus", "--object-path", "/org/freedesktop/DBus",
        "--method", "org.freedesktop.DBus." + method,
    ]
    if service:
        argv.append(service)
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return CheckResult(name, "unusable", f"{bus} bus query failed or timed out", action=action)
    if result.returncode:
        return CheckResult(name, "unusable", f"{bus} bus query failed", action=action)
    if service and result.stdout.strip() != "(true,)":
        return CheckResult(
            name, "missing", f"{service} has no owner on the {bus} bus", action=action
        )
    if not result.stdout.strip():
        return CheckResult(name, "unusable", "empty bus response", action=action)
    return CheckResult(name, "ok", f"{service or bus + ' bus'} reachable (no activation)")


def desktop_media_check() -> CheckResult:
    """Record operator prerequisites, independently of actual device acceptance."""
    reader = os.environ.get("MDMA_DESKTOP_READER_READY") == "1"
    media = os.environ.get("MDMA_DESKTOP_MEDIA_READY") == "1"
    if not reader or not media:
        return CheckResult(
            "desktop_media", "missing", "reader/test-media readiness not confirmed by operator",
            action="connect the reader and disposable test media; explicitly set "
            "MDMA_DESKTOP_READER_READY=1 and MDMA_DESKTOP_MEDIA_READY=1; "
            "device scenarios still require real execution",
        )
    return CheckResult(
        "desktop_media", "ok", "operator confirms reader and disposable media; "
        "this declaration is not device acceptance",
    )


#: Registry of check ids used by suite definitions.
CHECKS: dict[str, object] = {
    "ssh": ssh_client_check,
    "ssh-keygen": ssh_keygen_check,
    "sshd": sshd_check,
    "exiftool": exiftool_check,
    "zip": zip_check,
    "dbus-run-session": dbus_run_session_check,
    "gjs": gjs_check,
    "gio": gio_check,
    "docker_daemon": docker_daemon_check,
    "kvm": kvm_device_check,
    "kvm_vm": kvm_vm_creation_check,
    "qemu": qemu_check,
    "desktop_session": desktop_session_check,
    "os_release": os_release_check,
    "desktop_session_bus": lambda: desktop_bus_check("desktop_session_bus", "session"),
    "desktop_system_bus": lambda: desktop_bus_check("desktop_system_bus", "system"),
    "desktop_udisks": lambda: desktop_bus_check(
        "desktop_udisks", "system", "org.freedesktop.UDisks2"
    ),
    "desktop_polkit": lambda: desktop_bus_check(
        "desktop_polkit", "system", "org.freedesktop.PolicyKit1"
    ),
    "desktop_user_systemd": lambda: desktop_bus_check(
        "desktop_user_systemd", "session", "org.freedesktop.systemd1"
    ),
    "desktop_notifications": lambda: desktop_bus_check(
        "desktop_notifications", "session", "org.freedesktop.Notifications"
    ),
    "desktop_media": desktop_media_check,
}


def run_check(check_id: str, **kwargs: object) -> CheckResult:
    if check_id == "gio":
        return gio_check(python=kwargs.get("python"))
    factory = CHECKS.get(check_id)
    if factory is None:
        return CheckResult(check_id, "unusable", f"unknown check {check_id}")
    return factory()  # type: ignore[call-arg]
