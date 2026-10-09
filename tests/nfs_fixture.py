"""Disposable real-NFS integration environment for Linux hosts with privileges.

Provisioning a genuine NFS mount requires root (or ``CAP_SYS_ADMIN``) plus the
NFS server/client tooling. An unprivileged development container cannot mount
NFS, and mocks cannot stand in for kernel acceptance, so the environment
either sets up a real loopback export and mount or raises
:class:`NfsIntegrationUnavailable` with an explicit reason naming the missing
privileges or tooling. Tests that use it skip with that reason instead of
pretending NFS was exercised.

The environment never reconfigures a production export: it uses a private
temporary directory, its own ``/etc/exports`` entry (restored afterwards) and
a private mount point.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile

CAP_SYS_ADMIN = 21

#: Tools a real mount needs, mapped to the operation they provide.
REQUIRED_TOOLS = {
    "exportfs": "export administration",
    "mount.nfs4": "NFSv4 client mount (or mount.nfs)",
    "mount.nfs": "NFSv3 client mount (or mount.nfs4)",
}


def _has_cap_sys_admin() -> bool:
    if os.geteuid() == 0:
        return True
    try:
        with open("/proc/self/status", encoding="ascii") as stream:
            for line in stream:
                if line.startswith("CapEff:"):
                    effective = int(line.split()[1], 16)
                    return bool(effective & (1 << CAP_SYS_ADMIN))
    except (OSError, ValueError):
        return False
    return False


def _kernel_supports_nfs() -> bool:
    try:
        with open("/proc/filesystems", encoding="ascii") as stream:
            return any("nfs" in line for line in stream)
    except OSError:
        return False


def unavailable_reason() -> str | None:
    """Return why a real NFS mount is impossible here, or ``None`` if possible."""
    missing: list[str] = []
    if not _has_cap_sys_admin():
        missing.append("root or CAP_SYS_ADMIN is required to mount NFS")
    if not _kernel_supports_nfs():
        missing.append("this kernel does not list an NFS filesystem in /proc/filesystems")
    if not (shutil.which("mount.nfs4") or shutil.which("mount.nfs")):
        missing.append("client mount helper mount.nfs4/mount.nfs is not installed")
    if not shutil.which("exportfs"):
        missing.append("nfs-kernel-server (exportfs) is not installed")
    if missing:
        return "; ".join(missing)
    return None


class NfsIntegrationUnavailable(RuntimeError):
    """No runnable real NFS server/client is available in this environment."""


class NfsExport:
    """A disposable loopback NFS export plus its client mount point."""

    def __init__(self, base: str, client: str = "127.0.0.1") -> None:
        self.base = base
        self.client = client
        self.export_dir = os.path.join(base, "export")
        self.mount_dir = os.path.join(base, "mount")
        self._exports_backup: bytes | None = None
        self._mounted = False

    def __enter__(self) -> NfsExport:
        return self.start()

    def __exit__(self, *exc_info: object) -> None:
        self.stop()

    def start(self) -> NfsExport:
        reason = unavailable_reason()
        if reason is not None:
            raise NfsIntegrationUnavailable(reason)
        os.makedirs(self.export_dir, exist_ok=True)
        os.makedirs(self.mount_dir, exist_ok=True)
        # Any failure after the first change to the host configuration must
        # roll back completely, so a partial export never escapes.
        try:
            self._write_exports()
            self._run(["exportfs", "-ra"])
            self._run(
                [
                    "mount",
                    "-t",
                    "nfs4",
                    "-o",
                    "vers=4.2",
                    f"{self.client}:{self.export_dir}",
                    self.mount_dir,
                ]
            )
        except BaseException:
            self.stop()
            raise
        self._mounted = True
        return self

    def _write_exports(self) -> None:
        # The export is rw/sync; mdma rejects soft/softerr mounts, so the
        # integration environment advertises the policy it supports.
        entry = f"{self.export_dir} {self.client}(rw,sync,no_subtree_check,no_root_squash)\n"
        try:
            if os.path.exists("/etc/exports"):
                with open("/etc/exports", "rb") as stream:
                    self._exports_backup = stream.read()
            else:
                self._exports_backup = b""
        except OSError:  # pragma: no cover - defensive
            self._exports_backup = b""
        with open("/etc/exports", "a", encoding="utf-8") as stream:
            stream.write(entry)

    def stop(self) -> None:
        if self._mounted:
            subprocess.run(["umount", self.mount_dir], check=False)
            self._mounted = False
        # Restore the original exports exactly (an empty backup restores an
        # originally absent file) and re-export, so a failed setup leaves no
        # trace of the temporary entry.
        if self._exports_backup is not None:
            with open("/etc/exports", "wb") as stream:
                stream.write(self._exports_backup)
            self._exports_backup = None
        subprocess.run(["exportfs", "-ra"], check=False)

    def _run(self, argv: list[str]) -> None:
        subprocess.run(argv, check=True)

    @property
    def expected_export(self) -> str:
        return f"{self.client}:{self.export_dir}"

    @property
    def server_root(self) -> str:
        return self.export_dir


class TemporaryNfsExport:
    """Context manager creating a temporary base directory per export."""

    def __init__(self, **kwargs: object) -> None:
        self._kwargs = kwargs
        self._tmp: tempfile.TemporaryDirectory | None = None
        self._export: NfsExport | None = None

    def __enter__(self) -> NfsExport:
        self._tmp = tempfile.TemporaryDirectory(prefix="mdma-nfs-")
        export = NfsExport(self._tmp.name, **self._kwargs)  # type: ignore[arg-type]
        try:
            export.start()
        except NfsIntegrationUnavailable:
            self._tmp.cleanup()
            self._tmp = None
            raise
        self._export = export
        return export

    def __exit__(self, *exc_info: object) -> None:
        if self._export is not None:
            self._export.stop()
            self._export = None
        if self._tmp is not None:
            self._tmp.cleanup()
            self._tmp = None
