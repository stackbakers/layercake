"""Real NFS acceptance: a genuine kernel mount plus an SSH route to the export.

These tests provision a disposable loopback NFS export (see
``tests/nfs_fixture.py``) and a real OpenSSH server (see ``tests/ssh_fixture.py``)
so that mdma's NFS composite backend is exercised against an actual mount.
When the host lacks root/``CAP_SYS_ADMIN`` or the NFS client/server tooling,
every test in the class is skipped with the explicit reason reported by the
fixture rather than silently substituting a mock for kernel acceptance.
"""

from __future__ import annotations

import hashlib
import json
import os
import unittest
import uuid

from mdma.nfs_target import (
    NfsTargetBackend,
    NfsTargetProfile,
    diagnose_nfs_target,
    initialize_nfs_target,
)
from mdma.targets import TargetError
from mdma.transfer import copy_verified_file
from tests import nfs_fixture, ssh_fixture
from tests.helpers import BaseCase


class NfsIntegrationCase(BaseCase):
    server = None
    export = None

    @classmethod
    def setUpClass(cls) -> None:
        reason = nfs_fixture.unavailable_reason()
        if reason is None and ssh_fixture.find_sshd() is None:
            reason = "no runnable sshd is available for the SSH route"
        if reason is not None:
            raise unittest.SkipTest(f"real NFS integration unavailable here: {reason}")
        try:
            cls._server_context = ssh_fixture.TemporarySshServer()
            cls.server = cls._server_context.__enter__()
        except ssh_fixture.SshServerUnavailable as exc:  # pragma: no cover - env dependent
            cls._server_context = None
            raise unittest.SkipTest(f"real NFS integration unavailable here: {exc}") from exc
        try:
            cls._export_context = nfs_fixture.TemporaryNfsExport()
            cls.export = cls._export_context.__enter__()
        except nfs_fixture.NfsIntegrationUnavailable as exc:  # pragma: no cover - env dependent
            cls._server_context.__exit__(None, None, None)
            cls._server_context = None
            cls._export_context = None
            raise unittest.SkipTest(f"real NFS integration unavailable here: {exc}") from exc

    @classmethod
    def tearDownClass(cls) -> None:
        if getattr(cls, "_export_context", None) is not None:
            cls._export_context.__exit__(None, None, None)
            cls._export_context = None
        if getattr(cls, "_server_context", None) is not None:
            cls._server_context.__exit__(None, None, None)
            cls._server_context = None
        cls.server = None
        cls.export = None

    def profile(self, mount_path=None, server_root=None) -> NfsTargetProfile:
        return NfsTargetProfile.from_values(
            mount_path=mount_path or self.export.mount_dir,
            expected_export=self.export.expected_export,
            server_root=server_root or self.export.server_root,
            ssh_host=self.server.host,
            ssh_user=self.server.user,
            ssh_port=self.server.port,
        )

    def backend(self, profile) -> NfsTargetBackend:
        return NfsTargetBackend(profile, extra_options=self.server.options())

    def test_real_mount_is_initialized_and_round_trips(self) -> None:
        diagnosis = initialize_nfs_target(
            self.profile(), extra_options=self.server.options()
        )
        self.assertTrue(diagnosis.initialized)
        self.assertTrue(diagnosis.target_uuid)
        with open(
            os.path.join(self.export.server_root, ".mdma", "target.json"), encoding="utf-8"
        ) as stream:
            self.assertEqual(json.load(stream)["target_uuid"], diagnosis.target_uuid)

        backend = self.backend(self.profile())
        source = self.path("source.bin")
        payload = os.urandom(1024 * 1024 + 7)
        with open(source, "wb") as stream:
            stream.write(payload)
        result = copy_verified_file(
            backend,
            os.fsencode(source),
            b"media/photo.bin",
            str(uuid.uuid4()),
            str(uuid.uuid4()),
        )
        backend.close()
        self.assertEqual(result.sha256, hashlib.sha256(payload).hexdigest())
        on_server = os.path.join(self.export.server_root, "media", "photo.bin")
        with open(on_server, "rb") as stream:
            self.assertEqual(stream.read(), payload)
        # The bytes are also visible through the mount, proving both routes
        # address the same archive.
        with open(os.path.join(self.export.mount_dir, "media", "photo.bin"), "rb") as stream:
            self.assertEqual(stream.read(), payload)

    def test_ssh_unavailability_withholds_confirmation(self) -> None:
        self.backend(self.profile())  # ensure the target is reachable before use
        initialize_nfs_target(self.profile(), extra_options=self.server.options())
        # Point the SSH route at a closed port while the mount stays writable.
        broken = NfsTargetProfile.from_values(
            mount_path=self.export.mount_dir,
            expected_export=self.export.expected_export,
            server_root=self.export.server_root,
            ssh_host=self.server.host,
            ssh_user=self.server.user,
            ssh_port=1,  # nothing listens here
        )
        backend = NfsTargetBackend(broken, extra_options=self.server.options())
        source = self.path("ssh-loss.bin")
        with open(source, "wb") as stream:
            stream.write(b"should-not-be-confirmed")
        with self.assertRaises(TargetError):
            copy_verified_file(
                backend, os.fsencode(source), b"media/loss.bin", str(uuid.uuid4()), str(uuid.uuid4())
            )
        backend.close()
        self.assertFalse(os.path.exists(os.path.join(self.export.server_root, "media", "loss.bin")))

    def test_wrong_server_root_cannot_initialize(self) -> None:
        other = self.path("other-root")
        os.makedirs(other)
        with self.assertRaises(TargetError):
            initialize_nfs_target(
                self.profile(server_root=other), extra_options=self.server.options()
            )

    def test_diagnose_reads_reality_without_writing(self) -> None:
        initialize_nfs_target(self.profile(), extra_options=self.server.options())
        before = _tree(os.path.join(self.export.server_root, ".mdma"))
        diagnosis = diagnose_nfs_target(
            self.profile(), extra_options=self.server.options()
        )
        self.assertTrue(diagnosis.initialized)
        self.assertEqual(_tree(os.path.join(self.export.server_root, ".mdma")), before)


def _tree(root: str) -> set[str]:
    found: set[str] = set()
    for directory, _subdirs, names in os.walk(root):
        for name in names:
            found.add(os.path.relpath(os.path.join(directory, name), root))
    return found


if __name__ == "__main__":
    unittest.main()
