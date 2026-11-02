"""Non-blocking, generation-checked UDisks discovery snapshots."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
from threading import Lock


@dataclass(frozen=True)
class DiscoverySnapshot:
    devices: tuple
    error: str | None
    generation: int
    ready: bool


class AsyncDiscovery:
    """Run at most one discovery at a time and publish on the main loop.

    ``post_to_mainloop`` accepts a zero-argument callable. Consumers must still
    validate device identity under their normal claims before using a snapshot.
    """

    def __init__(self, udisks, post_to_mainloop, on_changed):
        self._udisks = udisks
        self._post = post_to_mainloop
        self._on_changed = on_changed
        self._lock = Lock()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mdma-discovery")
        self._generation = 0
        self._requested = 0
        self._running = False
        self._closed = False
        self._snapshot = DiscoverySnapshot((), None, 0, False)

    def snapshot(self):
        with self._lock:
            return deepcopy(self._snapshot)

    def request_refresh(self):
        with self._lock:
            if self._closed:
                raise RuntimeError("discovery is closed")
            self._generation += 1
            self._requested = self._generation
            self._snapshot = DiscoverySnapshot((), None, self._generation, False)
            self._start_locked()
            return self._generation

    def invalidate(self):
        with self._lock:
            if self._closed:
                raise RuntimeError("discovery is closed")
            self._generation += 1
            self._requested = 0
            self._snapshot = DiscoverySnapshot((), None, self._generation, False)

    def _start_locked(self):
        if self._running or not self._requested or self._closed:
            return
        generation = self._requested
        self._running = True
        self._executor.submit(self._run, generation)

    def _read_devices(self):
        try:
            return tuple(deepcopy(self._udisks.devices())), None
        except Exception:
            return (), "unavailable"

    def _run(self, generation):
        devices, error = self._read_devices()
        self._post(lambda: self._complete(generation, devices, error))

    def _complete(self, generation, devices, error):
        with self._lock:
            if self._closed:
                return
            self._running = False
            if generation == self._generation and generation == self._requested:
                self._requested = 0
                self._snapshot = DiscoverySnapshot(devices, error, generation, error is None)
                published = deepcopy(self._snapshot)
            else:
                published = None
            self._start_locked()
        if published is not None:
            self._on_changed(published)

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._requested = 0
            self._snapshot = DiscoverySnapshot((), None, self._generation, False)
        self._executor.shutdown(wait=False, cancel_futures=False)
