"""Coalesced removable-media discovery for the import service.

The scheduler only proposes work. A caller must revalidate and claim the
source in the core worker before accessing it, and must call finished only
when that worker has actually exited.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Callable

from mdma.config import ConfigError, matching_automation_profile
from mdma.removable import Filesystem


@dataclass(frozen=True)
class ScheduledImport:
    device: Filesystem
    profile: str
    generation: int


def _identity(device: Filesystem) -> tuple:
    return (device.object_path, device.reader, device.reader_serial, device.device_number,
            device.uuid, device.media_generation)


class DiscoveryScheduler:
    """Debounce discovery and queue each observed insertion at most once.

    All methods are intended for one event-loop thread. The caller owns worker
    lifecycle and must not acknowledge completion until access has ceased.
    """

    def __init__(self, devices: Callable[[], list[Filesystem]], profiles: Callable,
                 *, concurrency: int = 1, debounce: float = 0.5):
        if concurrency < 1 or debounce < 0:
            raise ValueError("concurrency must be positive and debounce nonnegative")
        self._devices = devices
        self._profiles = profiles
        self.concurrency = concurrency
        self.debounce = debounce
        self._deadline = None
        self._present = {}
        self._generation = 0
        self._queue = deque()
        self._active = {}
        self.errors = {}

    def changed(self, now: float) -> None:
        """Schedule a fresh snapshot after the last event in a burst."""
        self._deadline = now + self.debounce

    def poll(self, now: float) -> None:
        if self._deadline is None or now < self._deadline:
            return
        # Keep the pending deadline if either discovery or configuration fails.
        devices = self._devices()
        profiles = self._profiles()
        current = {_identity(device): device for device in devices}
        self._deadline = None
        for identity in set(self._present) - set(current):
            del self._present[identity]
            self.errors.pop(identity, None)
        self._queue = deque(item for item in self._queue
                            if _identity(item.device) in current)
        for identity, device in current.items():
            if identity in self._present:
                continue
            self._generation += 1
            generation = self._generation
            self._present[identity] = generation
            try:
                profile = matching_automation_profile(device, profiles)
            except ConfigError as exc:
                self.errors[identity] = str(exc)
                continue
            if profile is not None:
                self._queue.append(ScheduledImport(device, profile.name, generation))

    def take_ready(self, limit: int | None = None) -> list[ScheduledImport]:
        """Reserve available slots, verifying queued devices against a fresh snapshot."""
        if not self._queue or len(self._active) >= self.concurrency:
            return []
        current = {_identity(device): device for device in self._devices()}
        profiles = self._profiles()
        result = []
        remaining = len(self._queue)
        while remaining and len(self._active) < self.concurrency and (limit is None or len(result) < limit):
            remaining -= 1
            item = self._queue.popleft()
            identity = _identity(item.device)
            device = current.get(identity)
            if device is None or self._present.get(identity) != item.generation:
                continue
            try:
                profile = matching_automation_profile(device, profiles)
            except ConfigError as exc:
                self.errors[identity] = str(exc)
                continue
            if profile is None or profile.name != item.profile:
                continue
            # A device may have disappeared and reappeared while its old worker
            # is still stopping. Never reserve two workers for the same source.
            if any(active.device.device_number == device.device_number
                   for active in self._active.values()):
                self._queue.append(item)
                continue
            item = ScheduledImport(device, item.profile, item.generation)
            self._active[item.generation] = item
            result.append(item)
        return result

    def finished(self, generation: int) -> None:
        """Release a slot after the caller has observed the actual worker exit."""
        del self._active[generation]
