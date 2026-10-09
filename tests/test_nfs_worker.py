"""Supervised NFS worker isolation, pending cancellation and retained claims."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from mdma import nfs_worker
from mdma.nfs_worker import (
    NfsWorkerPendingError,
    NfsWorkerSupervisor,
    STALL_ENV,
    force_stop,
    stage_worker,
    wait_for_exit,
)
from mdma.source_claim import SourceBusyError, claim_source
from mdma.sourceio import hash_source
from mdma.targets import TargetError
from tests.helpers import BaseCase


class NfsWorkerCase(BaseCase):
    def setUp(self) -> None:
        super().setUp()
        self.source_root = self.path("source")
        os.makedirs(self.source_root)
        self.source = os.path.join(self.source_root, "media.bin")
        self.payload = os.urandom(64 * 1024)
        with open(self.source, "wb") as stream:
            stream.write(self.payload)
        self.snapshot = hash_source(self.source)
        self.root = self.path("mount")
        os.makedirs(self.root)
        with open(os.path.join(self.root, "data"), "wb"):
            pass
        self.root_fd = os.open(self.root, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        self.addCleanup(self._cleanup)

    def _cleanup(self) -> None:
        try:
            os.close(self.root_fd)
        except OSError:
            pass
        if self._worker_pid:
            force_stop(self._worker_pid)
            wait_for_exit(self._worker_pid, 3.0)

    _worker_pid: int | None = None

    def test_worker_stages_bytes_and_reports_the_digest(self) -> None:
        supervisor = NfsWorkerSupervisor()
        frame = supervisor.run(
            stage_worker,
            (self.root_fd, b"data", os.fsencode(self.source), self.snapshot, 0o644),
            "stage",
        )
        self.assertEqual(frame["status"], "ok")
        self.assertEqual(frame["sha256"], self.snapshot.sha256)
        self.assertEqual(frame["size"], len(self.payload))
        with open(os.path.join(self.root, "data"), "rb") as stream:
            self.assertEqual(stream.read(), self.payload)
        self.assertTrue(supervisor.last_pid)
        self.assertTrue(wait_for_exit(supervisor.last_pid, 1.0))

    def test_timeout_reports_pending_and_keeps_the_worker_alive(self) -> None:
        supervisor = NfsWorkerSupervisor(liveness_seconds=0.3)
        with patch.dict(os.environ, {STALL_ENV: "5"}):
            with self.assertRaises(NfsWorkerPendingError) as caught:
                supervisor.run(
                    stage_worker,
                    (self.root_fd, b"data", os.fsencode(self.source), self.snapshot, 0o644),
                    "stage",
                )
        error = caught.exception
        self._worker_pid = error.pid
        self.assertTrue(error.cancellation_pending)
        self.assertIn("cancellation pending", str(error))
        # The blocked worker still holds its handles: it must not be reported
        # as stopped while it can still be writing.
        self.assertFalse(wait_for_exit(error.pid, 0.2))

    def test_retained_source_claim_outlives_the_controller(self) -> None:
        runtime = self.path("runtime")
        os.makedirs(runtime, mode=0o700)
        with patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime}):
            claim = claim_source(self.source_root)
            claim.acquire()
            supervisor = NfsWorkerSupervisor(liveness_seconds=0.3)
            try:
                with patch.dict(os.environ, {STALL_ENV: "5"}):
                    with self.assertRaises(NfsWorkerPendingError) as caught:
                        supervisor.run(
                            stage_worker,
                            (
                                self.root_fd,
                                b"data",
                                os.fsencode(self.source),
                                self.snapshot,
                                0o644,
                            ),
                            "stage",
                        )
                self._worker_pid = caught.exception.pid
                # The controller hands the claim to the inherited worker
                # without unlocking it, so the medium stays claimed until the
                # worker is confirmed to have exited.
                claim.detach()
                with self.assertRaises(SourceBusyError):
                    claim_source(self.source_root).acquire()
            finally:
                if self._worker_pid:
                    force_stop(self._worker_pid)
                    self.assertTrue(wait_for_exit(self._worker_pid, 3.0))
                    self._worker_pid = None
                claim.release()
            # Once the worker is gone the medium is free again.
            claim_source(self.source_root).acquire().release()

    def test_worker_error_is_transported(self) -> None:
        supervisor = NfsWorkerSupervisor()
        with self.assertRaises((OSError, TargetError)):
            supervisor.run(
                stage_worker,
                (self.root_fd, b"missing/data", os.fsencode(self.source), self.snapshot, 0o644),
                "stage",
            )

    def test_open_relative_rejects_crossing_a_mount_boundary(self) -> None:
        nested = os.path.join(self.root, "sub")
        os.makedirs(nested)
        fd = os.open(self.root, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            # A nested bind mount shares the device but has a different mount
            # ID; the worker must refuse to keep opening relative to it.
            calls = {"count": 0}

            def fake_mount_id(_fd: int) -> int:
                calls["count"] += 1
                return 5 if calls["count"] == 1 else 6

            with patch.object(nfs_worker, "fd_mount_id", fake_mount_id):
                with self.assertRaisesRegex(TargetError, "mount boundary"):
                    nfs_worker._open_relative(fd, b"sub", os.O_RDONLY)
        finally:
            os.close(fd)

    def test_open_relative_accepts_the_same_mount(self) -> None:
        nested = os.path.join(self.root, "sub")
        os.makedirs(nested)
        with open(os.path.join(nested, "file"), "wb") as stream:
            stream.write(b"ok")
        fd = os.open(self.root, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            child = nfs_worker._open_relative(fd, b"sub/file", os.O_RDONLY)
        finally:
            os.close(fd)
        try:
            self.assertEqual(os.read(child, 16), b"ok")
        finally:
            os.close(child)


if __name__ == "__main__":
    unittest.main()
