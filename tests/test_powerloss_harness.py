"""Executable boundary contract of the in-guest abrupt-restart harness.

The harness must accept a boundary only in the durable state of THAT
persistence operation: a persisted target receipt is never reported as a
publication interrupt, and the local commit is never confused with the
receipt. The fake import performs the durable effects of one operation,
announces it and exits or parks - exactly the states the real import can
produce.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import unittest
import uuid

from mdma.state import StateStore
from tests.helpers import BaseCase, write

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HARNESS = os.path.join(WORKSPACE, "infra", "vm", "powerloss-harness.sh")

FAKE_IMPORT = '''\
"""Fake import: durable effects of one boundary, announcement, exit code."""
import json
import os
import sqlite3
import sys
import time

state = os.environ["FAKE_STATE"]
announce = os.environ.get("FAKE_ANNOUNCE") or state
target = os.environ["FAKE_TARGET"]
job = os.environ["FAKE_JOB_ID"]
now = "2026-10-10T00:00:00+00:00"

if state == "exited-early":
    sys.exit(0)

connection = sqlite3.connect(os.environ["MDMA_STATE_DB"])
connection.execute(
    "INSERT INTO jobs (job_id, target_uuid, source_descriptor, saved_plan,"
    " effective_config, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
    (job, os.environ["FAKE_TARGET_UUID"], "{}", "{}", "{}", "running", now, now),
)
connection.commit()

receipt_relative = ".mdma/receipts/" + job + "/g1/receipt.json"
receipt_path = os.path.join(target, receipt_relative)


def publish():
    path = os.path.join(target, "DCIM", "NEW-" + job + ".ARW")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as stream:
        stream.write(b"published media bytes")


def persist_receipt():
    os.makedirs(os.path.dirname(receipt_path), exist_ok=True)
    with open(receipt_path, "w", encoding="utf-8") as stream:
        json.dump({"schema": "mdma.group-receipt", "job_id": job, "group_id": "g1"}, stream)


def commit_group():
    connection.execute(
        "INSERT OR REPLACE INTO groups"
        " (job_id, group_id, state, receipt_path, confirmed_at) VALUES (?, ?, ?, ?, ?)",
        (job, "g1", "confirmed", receipt_relative.encode("utf-8"), now),
    )
    connection.commit()


if state in ("publication",):
    publish()
if state in ("target-receipt", "local-commit"):
    publish()
    persist_receipt()
if state == "local-commit":
    commit_group()

barrier = os.environ["MDMA_PERSISTENCE_BARRIER_DIR"]
reached = os.path.join(barrier, announce + ".reached")
with open(reached + ".partial", "w", encoding="ascii") as stream:
    stream.write(announce + "\\n" + str(os.getpid()) + "\\n")
os.replace(reached + ".partial", reached)

release = os.path.join(barrier, announce + ".release")
deadline = time.monotonic() + 60
while time.monotonic() < deadline and not os.path.exists(release):
    time.sleep(0.02)

if state == "local-commit":
    connection.execute("UPDATE jobs SET status='completed' WHERE job_id=?", (job,))
    connection.commit()
json.dump({"schema": "mdma.import-result", "job_id": job}, sys.stdout)
sys.exit(int(os.environ.get("FAKE_RC", "0")))
'''


class HarnessBoundaryCase(BaseCase):
    """The harness accepts only the state of the selected operation."""

    def setUp(self) -> None:
        super().setUp()
        self.marker_dir = self.path("markers")
        self.target = self.path("target")
        self.source = self.path("source")
        self.log = self.path("import.log")
        for directory in (self.marker_dir, self.target, self.source):
            os.makedirs(directory, exist_ok=True)
        self.db = self.path("state-home", "mdma", "state.sqlite3")
        StateStore(self.db).connect().close()
        self.target_uuid = str(uuid.uuid4())
        connection = sqlite3.connect(self.db)
        connection.execute(
            "INSERT INTO targets (target_uuid, root, filesystem_type, initialized_at)"
            " VALUES (?, ?, ?, ?)",
            (self.target_uuid, b"/target", "ext4", "2026-10-10T00:00:00+00:00"),
        )
        connection.commit()
        connection.close()
        self.job_id = str(uuid.uuid4())
        self.fake_import = self.path("fake-import.py")
        write(self.fake_import.encode(), FAKE_IMPORT.encode())

    # -- helpers -----------------------------------------------------------

    def _run(
        self,
        boundary: str,
        *,
        state: str,
        announce: str | None = None,
        rc: int = 0,
    ) -> tuple[str, subprocess.CompletedProcess, list[str], list[str]]:
        run_id = "run-" + uuid.uuid4().hex[:8]
        self.addCleanup(self._release_parked, run_id)
        environment = dict(os.environ)
        environment.update(
            {
                "MDMA_STATE_DB": self.db,
                "MDMA_HARNESS_HOLD_SECONDS": "1",
                "MDMA_HARNESS_WATCH_SECONDS": "10",
                "MDMA_HARNESS_BARRIER_SECONDS": "30",
                "FAKE_STATE": state,
                "FAKE_ANNOUNCE": announce or state,
                "FAKE_RC": str(rc),
                "FAKE_TARGET": self.target,
                "FAKE_TARGET_UUID": self.target_uuid,
                "FAKE_JOB_ID": self.job_id,
            }
        )
        result = subprocess.run(
            [
                "sh",
                HARNESS,
                run_id,
                boundary,
                self.source,
                self.marker_dir,
                self.target,
                self.log,
                "--",
                sys.executable,
                self.fake_import,
            ],
            env=environment,
            capture_output=True,
            text=True,
            timeout=120,
        )
        return run_id, result, self._marker(run_id, boundary), self._unconfirmed(run_id, boundary)

    def _marker(self, run_id: str, boundary: str) -> list[str]:
        path = os.path.join(self.marker_dir, run_id, boundary)
        if not os.path.isfile(path):
            return []
        with open(path, encoding="utf-8") as stream:
            return stream.read().splitlines()

    def _unconfirmed(self, run_id: str, boundary: str) -> list[str]:
        path = os.path.join(self.marker_dir, run_id, f"{boundary}.unconfirmed")
        if not os.path.isfile(path):
            return []
        with open(path, encoding="utf-8") as stream:
            return stream.read().splitlines()

    def _release_parked(self, run_id: str) -> None:
        """Release/kill an import the harness stopped at a boundary."""
        import signal

        barrier = os.path.join(self.marker_dir, run_id, "barrier")
        if not os.path.isdir(barrier):
            return
        for name in sorted(os.listdir(barrier)):
            if not name.endswith(".reached"):
                continue
            with open(os.path.join(barrier, name), encoding="ascii") as stream:
                lines = stream.read().splitlines()
            if len(lines) < 2 or not lines[1].strip().isdigit():
                continue
            pid = int(lines[1])
            for delivery in (signal.SIGCONT, signal.SIGTERM):
                try:
                    os.kill(pid, delivery)
                except ProcessLookupError:
                    break
                except OSError:
                    break

    def _assert_accepted(self, result, marker, run_id, token="held") -> None:
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(marker[0], run_id)
        self.assertEqual(marker[1], token)
        self.assertTrue(marker[2].strip(), marker)

    # -- scenarios ---------------------------------------------------------

    def test_publication_without_any_receipt_is_accepted(self) -> None:
        run_id, result, marker, unconfirmed = self._run(
            "publication", state="publication"
        )
        self.assertEqual(unconfirmed, [], result.stderr)
        self._assert_accepted(result, marker, run_id)
        self.assertIn("new destination file", marker[2])

    def test_persisted_receipt_is_rejected_at_publication(self) -> None:
        # The state of the receipt operation (receipt durable, local commit
        # missing) must never be reported as a publication interrupt.
        _run_id, result, marker, unconfirmed = self._run(
            "publication", state="target-receipt", announce="publication"
        )
        self.assertEqual(result.returncode, 6, result.stderr)
        self.assertEqual(marker, [])
        self.assertIn("persisted=1, committed=0", unconfirmed[1])
        self.assertIn("publication boundary was already passed", unconfirmed[1])

    def test_a_committed_group_is_rejected_at_publication(self) -> None:
        # 1 persisted receipt and 1 local commit are past BOTH operations;
        # equal counters must never satisfy the publication boundary.
        _run_id, result, marker, unconfirmed = self._run(
            "publication", state="local-commit", announce="publication"
        )
        self.assertEqual(result.returncode, 6, result.stderr)
        self.assertEqual(marker, [])
        self.assertIn("persisted=1, committed=1", unconfirmed[1])
        self.assertIn("publication boundary was already passed", unconfirmed[1])

    def test_the_same_state_is_accepted_at_the_receipt_boundary(self) -> None:
        run_id, result, marker, unconfirmed = self._run(
            "target-receipt", state="target-receipt"
        )
        self.assertEqual(unconfirmed, [], result.stderr)
        self._assert_accepted(result, marker, run_id)
        self.assertIn("persisted receipt without a local commit", marker[2])

    def test_local_commit_is_rejected_at_the_receipt_boundary(self) -> None:
        _run_id, result, marker, unconfirmed = self._run(
            "target-receipt", state="local-commit", announce="target-receipt"
        )
        self.assertEqual(result.returncode, 6, result.stderr)
        self.assertEqual(marker, [])
        self.assertIn("persisted=1, committed=1", unconfirmed[1])

    def test_local_commit_is_accepted_after_a_successful_import(self) -> None:
        run_id, result, marker, unconfirmed = self._run(
            "local-commit", state="local-commit"
        )
        self.assertEqual(unconfirmed, [], result.stderr)
        self._assert_accepted(result, marker, run_id, token="exited")
        self.assertIn("rc=0", marker[2])

    def test_failed_import_after_the_local_commit_is_rejected(self) -> None:
        _run_id, result, marker, unconfirmed = self._run(
            "local-commit", state="local-commit", rc=1
        )
        self.assertEqual(result.returncode, 6, result.stderr)
        self.assertEqual(marker, [])
        self.assertIn("rc=1", unconfirmed[1])

    def test_import_that_exits_before_the_boundary_is_never_accepted(self) -> None:
        _run_id, result, marker, unconfirmed = self._run(
            "publication", state="exited-early"
        )
        self.assertEqual(result.returncode, 5, result.stderr)
        self.assertEqual(marker, [])
        self.assertEqual(unconfirmed, [])
        self.assertIn("exited before boundary", result.stderr)

    def test_announced_operation_of_another_boundary_is_rejected(self) -> None:
        _run_id, result, marker, unconfirmed = self._run(
            "publication", state="target-receipt", announce="local-commit"
        )
        self.assertEqual(result.returncode, 6, result.stderr)
        self.assertEqual(marker, [])
        self.assertIn("is not the selected boundary", unconfirmed[1])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
