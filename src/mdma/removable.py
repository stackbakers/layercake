"""Optional UDisks2 integration. Importing this module never loads Gio."""

from __future__ import annotations

import json
import os
from contextlib import ExitStack
from dataclasses import asdict, dataclass, replace

BUS_NAME = "org.freedesktop.UDisks2"
ROOT = "/org/freedesktop/UDisks2"
BLOCK = BUS_NAME + ".Block"
DRIVE = BUS_NAME + ".Drive"
FILESYSTEM = BUS_NAME + ".Filesystem"


class DeviceError(OSError):
    """Discovery or a regular device operation failed."""

    def __init__(self, message: str, *, remote_name: str | None = None):
        super().__init__(message)
        self.remote_name = remote_name


class InvalidDeviceError(DeviceError):
    """The caller supplied an invalid or ambiguous device selector."""


class GioTransport:
    """Small synchronous transport, replaceable by a private test service."""

    def __init__(self) -> None:
        try:
            import gi

            gi.require_version("Gio", "2.0")
            from gi.repository import Gio, GLib
        except (ImportError, ValueError) as exc:
            raise DeviceError(
                "device commands require optional python3-gi and Gio (see docs/mdma-cli.md)"
            ) from exc
        self.Gio, self.GLib = Gio, GLib
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error as exc:
            raise DeviceError(f"system bus unavailable: {exc}") from exc

    def call(self, path, interface, method, signature=None, values=()):
        parameters = self.GLib.Variant(signature, values) if signature else None
        try:
            return self.bus.call_sync(
                BUS_NAME,
                path,
                interface,
                method,
                parameters,
                None,
                self.Gio.DBusCallFlags.NONE,
                30000,
                None,
            ).unpack()
        except self.GLib.Error as exc:
            raise DeviceError(
                f"{method} {path}: {exc}", remote_name=self.Gio.DBusError.get_remote_error(exc)
            ) from exc

    def snapshot(self):
        return self.call(ROOT, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")[0]

    def mount(self, path):
        return self.call(
            path, FILESYSTEM, "Mount", "(a{sv})", ({"options": self.GLib.Variant("s", "ro")},)
        )[0]

    def unmount(self, path):
        self.call(path, FILESYSTEM, "Unmount", "(a{sv})", ({},))


def _path(value) -> str:
    return os.fsdecode(bytes(value).rstrip(b"\0"))


@dataclass(frozen=True)
class Filesystem:
    object_path: str
    reader: str
    reader_serial: str
    device_node: str
    device_number: int
    uuid: str
    label: str
    media_generation: tuple
    mount_points: tuple[str, ...]

    def to_json(self):
        from mdma.nfs_target import read_mountinfo

        result = asdict(self)
        result["major_minor"] = [os.major(self.device_number), os.minor(self.device_number)]
        result["mount_ids"] = [
            record.mount_id
            for record in read_mountinfo()
            if os.fsdecode(record.mount_point) in self.mount_points
        ]
        return result


class UDisks:
    def __init__(self, transport=None):
        self.transport = transport if transport is not None else GioTransport()

    def select(self, selector: str) -> Filesystem:
        if not selector.startswith(ROOT + "/"):
            raise InvalidDeviceError("DEVICE must be a UDisks object path returned by devices")
        devices = self.devices()
        exact = [device for device in devices if device.object_path == selector]
        candidates = exact or [device for device in devices if device.reader == selector]
        if not candidates:
            raise InvalidDeviceError("selected filesystem or medium is unavailable")
        if len(candidates) != 1:
            raise InvalidDeviceError("multiple filesystems: select an explicit filesystem object path")
        return candidates[0]

    def medium(self, selector: str) -> list[Filesystem]:
        devices = self.devices(include_ignored=True)
        selected = [
            device
            for device in devices
            if device.object_path == selector or device.reader == selector
        ]
        if not selector.startswith(ROOT + "/") or not selected:
            raise DeviceError("selected medium is unavailable; use an object path from devices")
        return [device for device in devices if device.reader == selected[0].reader]

    def eject(self, selector: str, *, expected_identity=None, claimed_check=None) -> dict:
        from mdma.source_claim import SourceBusyError, claim_device

        devices = self.medium(selector)
        outcomes = []
        result = {
            "schema": "mdma.eject",
            "version": 1,
            "reader": devices[0].reader,
            "filesystems": outcomes,
            "backup_coverage": {
                "status": "not_checked",
                "selected_media_confirmed": None,
                "whole_card_covered": None,
                "unknown_files": "not_checked",
            },
            "removal": {"ready": False, "status": "failed"},
        }
        try:
            with ExitStack() as claims:
                # Lock every partition before unmounting any of them, including
                # unmounted partitions with a still-surviving source worker.
                for number in sorted({device.device_number for device in devices}):
                    claims.enter_context(claim_device(number))
                if claimed_check is not None and not claimed_check():
                    raise DeviceError("source state changed before eject")
                expected = {device.object_path: device for device in devices}

                def refreshed():
                    current = {device.object_path: device for device in self.medium(selector)}
                    if current.keys() != expected.keys() or any(
                        (
                            current[path].media_generation,
                            current[path].device_number,
                            current[path].uuid,
                        )
                        != (device.media_generation, device.device_number, device.uuid)
                        for path, device in expected.items()
                    ):
                        raise DeviceError("medium changed during eject; refresh devices")
                    if expected_identity is not None:
                        from mdma.service_workers import _source_identity

                        selected = current.get(selector)
                        if (selected is None or not selected.uuid
                                or not any(selected.media_generation[:2])
                                or _source_identity(asdict(selected)) != expected_identity):
                            raise DeviceError("medium identity does not match the confirmed source")
                    return current

                # Validate even an already-unmounted medium before reporting success.
                refreshed()
                for device in devices:
                    current = refreshed()[device.object_path]
                    outcome = {"object_path": device.object_path, "status": "unmounted"}
                    try:
                        if current.mount_points:
                            self.transport.unmount(device.object_path)
                        remaining = refreshed()[device.object_path].mount_points
                        if remaining:
                            raise DeviceError("filesystem still has mounts after regular unmount")
                    except OSError as exc:
                        outcome.update(status="failed", error=str(exc))
                    outcomes.append(outcome)
                remaining = refreshed()
                if all(outcome["status"] == "unmounted" for outcome in outcomes) and all(
                    not device.mount_points for device in remaining.values()
                ):
                    result["removal"] = {"ready": True, "status": "unmounted"}
        except (SourceBusyError, OSError) as exc:
            result["removal"]["error"] = str(exc)
        return result

    def source(self, selector: str) -> tuple[Filesystem, str, bool]:
        device = self.select(selector)
        if device.mount_points:
            return device, device.mount_points[0], False
        try:
            mount_path = self.transport.mount(device.object_path)
        except DeviceError as exc:
            if exc.remote_name != BUS_NAME + ".Error.AlreadyMounted":
                raise
            current = self.select(device.object_path)
            if (not current.mount_points
                    or replace(current, mount_points=device.mount_points) != device):
                raise DeviceError(
                    "medium changed or mount unavailable after automounter race"
                ) from exc
            return current, current.mount_points[0], False
        current = self.select(device.object_path)
        if (
            current.media_generation != device.media_generation
            or current.device_number != device.device_number
            or mount_path not in current.mount_points
        ):
            raise DeviceError("medium changed during mount; refresh devices")
        if not os.statvfs(mount_path).f_flag & os.ST_RDONLY:
            raise DeviceError("UDisks did not provide the requested read-only mount; no retry")
        return current, mount_path, True

    def observation(self, device: Filesystem, root: str, created: bool) -> dict:
        result = device.to_json()
        result["source_root"] = root
        result["mount_created_by_mdma"] = created
        result["source_stat_device"] = os.stat(root).st_dev
        result["source_stat_inode"] = os.stat(root).st_ino
        if result["source_stat_device"] != device.device_number:
            raise DeviceError("mount path does not refer to the selected block device")
        return result

    def guard(self, observation: dict):
        """Re-resolve before opening files and confirmation; failures are sticky."""
        from mdma.sourceio import SourceChangedError

        invalid = False
        owner_pid = os.getpid()
        expected = json.loads(json.dumps(observation))

        def check():
            nonlocal invalid
            try:
                if os.getpid() == owner_pid:
                    current = self.select(observation["object_path"]).to_json()
                else:
                    # Never use an inherited Gio connection after fork. The
                    # source worker checks kernel mount/root identity; its
                    # supervisor rechecks UDisks before confirming any group.
                    from mdma.nfs_target import read_mountinfo

                    current = dict(expected)
                    current["mount_ids"] = [
                        record.mount_id
                        for record in read_mountinfo()
                        if os.fsdecode(record.mount_point) in expected["mount_points"]
                    ]
                fields = (
                    "object_path",
                    "reader",
                    "device_number",
                    "uuid",
                    "media_generation",
                    "mount_points",
                    "mount_ids",
                )
                # JSON roundtrip normalizes tuples in saved observations.
                normalized = json.loads(json.dumps(current))
                if any(normalized[key] != expected[key] for key in fields):
                    invalid = True
                root_stat = os.stat(observation["source_root"])
                if (
                    root_stat.st_dev != observation["source_stat_device"]
                    or root_stat.st_ino != observation["source_stat_inode"]
                ):
                    invalid = True
            except OSError as exc:
                invalid = True
                raise SourceChangedError(f"source medium unavailable: {exc}") from exc
            if invalid:
                raise SourceChangedError(
                    "source medium or mount generation changed; create a new plan"
                )

        return check

    def devices(self, *, include_ignored: bool = False) -> list[Filesystem]:
        objects = self.transport.snapshot()
        result = []
        for path, interfaces in sorted(objects.items()):
            block = interfaces.get(BLOCK)
            if not block or FILESYSTEM not in interfaces:
                continue
            reader = block.get("Drive", "/")
            drive = objects.get(reader, {}).get(DRIVE, {})
            if not (
                drive.get("Removable")
                or drive.get("MediaRemovable")
                or drive.get("ConnectionBus") == "usb"
            ):
                continue
            if not drive.get("MediaAvailable", True):
                continue
            if block.get("HintIgnore", False) and not include_ignored:
                continue
            result.append(
                Filesystem(
                    path,
                    reader,
                    drive.get("Serial", ""),
                    _path(block.get("Device", b"")),
                    block.get("DeviceNumber", 0),
                    block.get("IdUUID", ""),
                    block.get("IdLabel", ""),
                    (
                        drive.get("TimeDetected", 0),
                        drive.get("TimeMediaDetected", 0),
                        drive.get("Media", ""),
                        block.get("Size", 0),
                    ),
                    tuple(_path(point) for point in interfaces[FILESYSTEM].get("MountPoints", [])),
                )
            )
        return result
