"""Disposable real-NFS integration environment for Linux hosts with privileges.

Provisioning a genuine NFS mount requires root (or ``CAP_SYS_ADMIN``) plus the
NFS server/client tooling. An unprivileged development container cannot mount
NFS, and mocks cannot stand in for kernel acceptance, so the environment
either sets up a real loopback export and mount or raises
:class:`NfsIntegrationUnavailable` with an explicit reason naming the missing
privileges or tooling. Tests that use it skip with that reason instead of
pretending NFS was exercised.

The environment never reconfigures a production export: it writes a uniquely
named owned entry under ``/etc/exports.d/`` (never touching ``/etc/exports``
itself), keeps a manifest of the resources it created, unwinds partial
startup, and retains backing directories whenever a regular unmount fails or
a worker exit is unproven.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import uuid

CAP_SYS_ADMIN = 21

#: Owned export entries live here and never modify /etc/exports itself.
EXPORTS_D = "/etc/exports.d"
OWNED_ENTRY_PREFIX = "mdma-test-"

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
    """A disposable loopback NFS export plus its client mount point.

    Lifecycle is transactional: the owned ``/etc/exports.d/`` entry is
    removed again on teardown, partial startup is unwound, and any
    uncertain state (busy mount, unproven worker) is retained and
    reported instead of destroyed or claimed as removed.
    """

    def __init__(self, base: str, client: str = "127.0.0.1") -> None:
        self.base = base
        self.client = client
        self.export_dir = os.path.join(base, "export")
        self.mount_dir = os.path.join(base, "mount")
        self._mounted = False
        self._entry_path: str | None = None
        self.cleanup_status = "not_started"
        self.retained: list[str] = []
        self.actions: list[str] = []

    def __enter__(self) -> NfsExport:
        return self.start()

    def __exit__(self, *exc_info: object) -> None:
        self.stop()

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> NfsExport:
        reason = unavailable_reason()
        if reason is not None:
            raise NfsIntegrationUnavailable(reason)
        os.makedirs(self.export_dir, exist_ok=True)
        os.makedirs(self.mount_dir, exist_ok=True)
        # Any failure after the first change to the host configuration must
        # unwind completely, so a partial export never escapes.
        try:
            self._write_owned_entry()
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
        self.cleanup_status = "active"
        return self

    def _write_owned_entry(self) -> None:
        # The export is rw/sync; mdma rejects soft/softerr mounts, so the
        # integration environment advertises the policy it supports.
        entry = f"{self.export_dir} {self.client}(rw,sync,no_subtree_check,no_root_squash)\n"
        os.makedirs(EXPORTS_D, exist_ok=True)
        entry_path = os.path.join(EXPORTS_D, f"{OWNED_ENTRY_PREFIX}{uuid.uuid4().hex[:12]}.exports")
        with open(entry_path, "w", encoding="utf-8") as stream:
            stream.write(entry)
        self._entry_path = entry_path
        self._write_manifest()

    def _write_manifest(self) -> str | None:
        if self._entry_path is None:
            return None
        manifest = {
            "schema": "mdma.nfs-fixture.manifest",
            "entry": self._entry_path,
            "export_dir": self.export_dir,
            "mount_dir": self.mount_dir,
            "base": self.base,
        }
        path = os.path.join(self.base, "nfs-fixture-manifest.json")
        try:
            with open(path, "w", encoding="utf-8") as stream:
                json.dump(manifest, stream, indent=2, sort_keys=True)
        except OSError:  # pragma: no cover - manifest is best effort
            return None
        return path

    def stop(self, worker_exit_proven: bool = True) -> dict:
        """Unmount, remove the owned entry and re-export.

        Returns a cleanup record. When the regular unmount fails or the
        worker exit is unproven, backing directories and the entry are
        retained and a recovery action is reported; nothing unrelated is
        ever removed or restored.
        """
        retained: list[str] = []
        actions: list[str] = []
        if self._mounted:
            unmount = subprocess.run(["umount", self.mount_dir], check=False)
            actions.append(f"umount {self.mount_dir}")
            if unmount.returncode == 0:
                self._mounted = False
            else:
                retained.append(f"mounted export {self.mount_dir} (regular unmount failed)")
        if self._mounted or not worker_exit_proven:
            if self._entry_path is not None:
                retained.append(f"owned export entry {self._entry_path}")
            retained.append(f"backing directory {self.base} (worker exit unproven or mount busy)")
            self.retained = retained
            self.actions = actions
            self.cleanup_status = "retained"
            return {
                "status": "retained",
                "retained": retained,
                "actions": actions
                + [
                    "recovery: resolve the busy mount or confirm the worker exit, "
                    "then unmount and remove the retained entry and directory"
                ],
            }
        if self._entry_path is not None and os.path.exists(self._entry_path):
            try:
                os.unlink(self._entry_path)
            except OSError:  # pragma: no cover - defensive
                retained.append(f"owned export entry {self._entry_path}")
            self._entry_path = None
            subprocess.run(["exportfs", "-ra"], check=False)
            actions.append("exportfs -ra after removing the owned entry")
        self.retained = retained
        self.actions = actions
        self.cleanup_status = "complete" if not retained else "retained"
        return {
            "status": self.cleanup_status,
            "retained": retained,
            "actions": actions,
        }

    def _run(self, argv: list[str]) -> None:
        subprocess.run(argv, check=True)

    @property
    def expected_export(self) -> str:
        return f"{self.client}:{self.export_dir}"

    @property
    def server_root(self) -> str:
        return self.export_dir


class TemporaryNfsExport:
    """Context manager creating a temporary base directory per export.

    The temporary base is only removed after a proven clean teardown; a
    retained fixture keeps its backing directory for recovery.
    """

    def __init__(self, **kwargs: object) -> None:
        self._kwargs = kwargs
        self._base: str | None = None
        self._export: NfsExport | None = None

    def __enter__(self) -> NfsExport:
        self._base = tempfile.mkdtemp(prefix="mdma-nfs-")
        export = NfsExport(self._base, **self._kwargs)  # type: ignore[arg-type]
        try:
            export.start()
        except NfsIntegrationUnavailable:
            shutil.rmtree(self._base, ignore_errors=True)
            self._base = None
            raise
        self._export = export
        return export

    def __exit__(self, *exc_info: object) -> None:
        record: dict = {"status": "complete"}
        if self._export is not None:
            record = self._export.stop()
            self._export = None
        if self._base is not None:
            if record["status"] == "complete":
                shutil.rmtree(self._base, ignore_errors=True)
            # Otherwise the backing directory stays for recovery; deleting
            # storage whose worker exit or unmount is unproven is forbidden.
            self._base = None
