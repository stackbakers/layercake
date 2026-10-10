"""The opt-in persistence barriers used by the abrupt-restart procedure.

`mdma.barriers` is a test-only hook: an import parks at the durable result of
one persistence operation and announces it, so acceptance can interrupt the
import in exactly that state. The second case class proves the WIRING: a real
import announces publication, target receipt and local commit in that order,
and the durable state at each announcement belongs to that operation only.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time
import unittest
from unittest.mock import patch

from mdma import barriers
from mdma.local_target import initialize_local_target
from tests.helpers import BaseCase

TAKEN = (
    "[[profiles.test.time.overrides]]\n"
    r"match = '[^/]+\.ARW'" + "\n"
    'taken = "2026-10-07 14:23:51"\n'
    'offset = "+02:00"\n'
)


class BarrierHookCase(BaseCase):
    """The hook is inert by default and synchronized when selected."""

    def setUp(self) -> None:
        super().setUp()
        barriers._reached.clear()
        self.addCleanup(barriers._reached.clear)
        self.directory = self.path("barrier")
        self.environment = {
            barriers.BOUNDARY_ENV: barriers.TARGET_RECEIPT,
            barriers.DIRECTORY_ENV: self.directory,
            barriers.TIMEOUT_ENV: "5",
        }

    def _reached_path(self, boundary: str) -> str:
        reached, _release = barriers.marker_paths(self.directory, boundary)
        return reached

    def _release_path(self, boundary: str) -> str:
        _reached, release = barriers.marker_paths(self.directory, boundary)
        return release

    def _reach_in_background(self, boundary: str):
        """Run `reach` in a thread and return (thread, error holder)."""
        errors: list[BaseException] = []

        def worker() -> None:
            try:
                barriers.reach(boundary)
            except BaseException as exc:  # pragma: no cover - reported by the test
                errors.append(exc)

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        return thread, errors

    def test_unspecified_import_never_parks_and_writes_nothing(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(barriers.BOUNDARY_ENV, None)
            start = time.monotonic()
            for boundary in barriers.BOUNDARIES:
                barriers.reach(boundary)
            self.assertLess(time.monotonic() - start, 1.0)
        self.assertFalse(os.path.exists(self.directory))

    def test_selected_boundary_announces_and_waits_for_the_release(self) -> None:
        with patch.dict(os.environ, self.environment, clear=False):
            thread, errors = self._reach_in_background(barriers.TARGET_RECEIPT)
            deadline = time.monotonic() + 5
            while not os.path.exists(self._reached_path(barriers.TARGET_RECEIPT)):
                self.assertLess(time.monotonic(), deadline, "no announcement written")
                time.sleep(0.01)
            # The import is parked until the announced operation is released.
            time.sleep(0.1)
            self.assertTrue(thread.is_alive())
            self.assertEqual(errors, [])
            with open(self._reached_path(barriers.TARGET_RECEIPT), encoding="ascii") as stream:
                announced = stream.read().splitlines()
            self.assertEqual(announced[0], barriers.TARGET_RECEIPT)
            self.assertEqual(int(announced[1]), os.getpid())
            with open(self._release_path(barriers.TARGET_RECEIPT), "w", encoding="ascii") as stream:
                stream.write("released\n")
            thread.join(5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors, [])

    def test_other_boundaries_pass_through_while_one_is_selected(self) -> None:
        with patch.dict(os.environ, self.environment, clear=False):
            barriers.reach(barriers.PUBLICATION)
            barriers.reach(barriers.LOCAL_COMMIT)
        self.assertFalse(os.path.exists(self._reached_path(barriers.PUBLICATION)))
        self.assertFalse(os.path.exists(self._reached_path(barriers.LOCAL_COMMIT)))

    def test_the_first_announcement_parks_once_only(self) -> None:
        with patch.dict(os.environ, self.environment, clear=False):
            reached = self._reached_path(barriers.TARGET_RECEIPT)
            release = self._release_path(barriers.TARGET_RECEIPT)
            thread, errors = self._reach_in_background(barriers.TARGET_RECEIPT)
            deadline = time.monotonic() + 5
            while not os.path.exists(reached):
                self.assertLess(time.monotonic(), deadline, "no announcement written")
                time.sleep(0.01)
            first = os.stat(reached).st_mtime_ns
            with open(release, "w", encoding="ascii") as stream:
                stream.write("released\n")
            thread.join(5)
            self.assertEqual(errors, [])
            # A later occurrence of the SAME boundary must pass through: with
            # the release withdrawn, a second park would fail after the timeout.
            os.remove(release)
            environment = dict(self.environment)
            environment[barriers.TIMEOUT_ENV] = "0.3"
            with patch.dict(os.environ, environment, clear=False):
                barriers.reach(barriers.TARGET_RECEIPT)
            self.assertEqual(os.stat(reached).st_mtime_ns, first)

    def test_unknown_boundary_name_fails_loudly(self) -> None:
        environment = dict(self.environment)
        environment[barriers.BOUNDARY_ENV] = "local-comit"
        with patch.dict(os.environ, environment, clear=False):
            with self.assertRaises(barriers.PersistenceBarrierError):
                barriers.reach(barriers.PUBLICATION)

    def test_selected_boundary_without_directory_fails_loudly(self) -> None:
        environment = dict(self.environment)
        environment.pop(barriers.DIRECTORY_ENV)
        with patch.dict(os.environ, environment, clear=False):
            with self.assertRaises(barriers.PersistenceBarrierError):
                barriers.reach(barriers.TARGET_RECEIPT)

    def test_missing_release_fails_instead_of_continuing(self) -> None:
        environment = dict(self.environment)
        environment[barriers.TIMEOUT_ENV] = "0.2"
        with patch.dict(os.environ, environment, clear=False):
            with self.assertRaises(barriers.PersistenceBarrierError):
                barriers.reach(barriers.TARGET_RECEIPT)


class BoundaryOperationCase(BaseCase):
    """A real import announces each boundary at its own persistence operation."""

    def setUp(self) -> None:
        super().setUp()
        barriers._reached.clear()
        self.addCleanup(barriers._reached.clear)
        self.barrier_dir = self.path("barrier")
        self.runtime = self.path("runtime")
        os.makedirs(self.runtime, mode=0o700, exist_ok=True)
        self.target = self.path("target")
        os.makedirs(self.target)
        initialize_local_target(self.target)

    def state_db(self) -> str:
        return self.path("state-home", "mdma", "state.sqlite3")

    def environment(self) -> dict[str, str]:
        return {
            "XDG_STATE_HOME": self.path("state-home"),
            "XDG_RUNTIME_DIR": self.runtime,
            barriers.BOUNDARY_ENV: ",".join(barriers.BOUNDARIES),
            barriers.DIRECTORY_ENV: self.barrier_dir,
            barriers.TIMEOUT_ENV: "30",
        }

    def durable_state(self) -> tuple[int, int]:
        """(persisted target receipts, locally committed groups)."""
        connection = sqlite3.connect(
            f"file:{self.state_db()}?mode=ro", uri=True, timeout=5
        )
        try:
            committed = connection.execute(
                "SELECT COUNT(*) FROM groups"
                " WHERE receipt_path IS NOT NULL OR state='confirmed'"
            ).fetchone()[0]
        finally:
            connection.close()
        receipts = 0
        for _directory, _subdirs, names in os.walk(
            os.path.join(self.target, ".mdma", "receipts")
        ):
            receipts += len([name for name in names if name.endswith(".json")])
        return receipts, committed

    def _release_thread(self, observations: list, stop: threading.Event) -> threading.Thread:
        seen: set[str] = set()

        def worker() -> None:
            while not stop.is_set():
                for boundary in barriers.BOUNDARIES:
                    if boundary in seen:
                        continue
                    reached = os.path.join(self.barrier_dir, f"{boundary}.reached")
                    if not os.path.isfile(reached):
                        continue
                    seen.add(boundary)
                    observations.append((boundary, self.durable_state()))
                    with open(
                        os.path.join(self.barrier_dir, f"{boundary}.release"),
                        "w",
                        encoding="ascii",
                    ) as stream:
                        stream.write("released\n")
                time.sleep(0.005)

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        return thread

    def test_every_boundary_parks_at_its_own_persistence_operation(self) -> None:
        source = self.make_source({"card/DSC0001.ARW": b"card media bytes 0001"})
        config = self.write_config(self.local_profile(self.target, extra=TAKEN))
        observations: list = []
        stop = threading.Event()
        thread = self._release_thread(observations, stop)
        try:
            with patch.dict(os.environ, self.environment(), clear=False):
                code, out, _err = self.run_cli(
                    "import", source, "--profile", "test", "--config", config, "--json"
                )
        finally:
            stop.set()
            thread.join(5)
        self.assertEqual(code, 0, out)
        self.assertEqual(
            [boundary for boundary, _state in observations],
            list(barriers.BOUNDARIES),
        )
        # Publication: a destination file exists, no receipt is persisted.
        self.assertEqual(observations[0][1], (0, 0))
        # Target receipt: the receipt IS persisted and the local commit is not.
        self.assertEqual(observations[1][1], (1, 0))
        # Local commit: receipt and commit are durable; the job is not finalized.
        self.assertEqual(observations[2][1], (1, 1))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
