"""NFS composite backend driven through the stub transport and a synthetic mount.

A real privileged NFS mount is not available on an unprivileged host, so the
mount table is supplied directly and the SSH route is driven by
``tests/ssh_stub.py``, which executes the reviewed remote scripts locally.
This exercises the composite write/verify paths, the two-way route challenge
and identity binding. It does not stand in for kernel NFS acceptance, which is
covered by the integration fixture that skips without privileges.
"""

from __future__ import annotations

import hashlib
import json
import os
import unittest
import uuid
from unittest.mock import patch

from mdma.nfs_target import (
    MountRecord,
    NfsMountSession,
    NfsTargetBackend,
    NfsTargetProfile,
    diagnose_nfs_target,
    initialize_nfs_target,
)
from mdma.nfs_worker import (
    NfsWorkerPendingError,
    NfsWorkerSupervisor,
    STALL_ENV,
    fd_mount_id,
    force_stop,
    wait_for_exit,
)
from mdma.sourceio import hash_source
from mdma.ssh_target import (
    SshConnectionError,
    SshProtocolError,
    SshTargetProfile,
    initialize_ssh_target,
)
from mdma.targets import TargetError
from mdma.transfer import copy_verified_file
from tests.helpers import BaseCase

STUB = os.path.join(os.path.dirname(__file__), "ssh_stub.py")


class MutableReader:
    """A mountinfo reader whose entries can be swapped or stacked mid-test."""

    def __init__(self, records: MountRecord | list[MountRecord]) -> None:
        self.records: list[MountRecord] = (
            list(records) if isinstance(records, list) else [records]
        )

    @property
    def record(self) -> MountRecord:
        return self.records[0]

    @record.setter
    def record(self, value: MountRecord) -> None:
        self.records = [value]

    def stack(self, *records: MountRecord) -> None:
        """Add mounts that are mounted over the existing entries."""
        self.records = [*self.records, *records]

    def __call__(self) -> list[MountRecord]:
        return list(self.records)


def _stalled_pid(case: BaseCase, exception) -> None:
    force_stop(exception.pid)
    case.assertTrue(wait_for_exit(exception.pid, 3.0))


def synthetic_mount(
    mount_point: str,
    export: str = "srv:/export",
    filesystem_type: str = "nfs4",
    options: str = "rw",
) -> object:
    # The record must carry the real mount ID and device of the directory
    # standing in for the mount, so the worker/controller mount-identity and
    # device checks accept it while the filesystem type and export are faked.
    directory_fd = os.open(mount_point, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        mount_id = fd_mount_id(directory_fd)
        target_stat = os.fstat(directory_fd)
    finally:
        os.close(directory_fd)
    record = MountRecord(
        mount_id=mount_id if mount_id is not None else 1,
        parent_id=36,
        device=f"{os.major(target_stat.st_dev)}:{os.minor(target_stat.st_dev)}",
        root=b"/",
        mount_point=os.fsencode(mount_point),
        mount_options=frozenset(options.split(",")),
        filesystem_type=filesystem_type,
        source=os.fsencode(export),
        super_options=frozenset({"rw"}),
    )
    return lambda: [record]


class NfsCompositeCase(BaseCase):
    def setUp(self) -> None:
        super().setUp()
        self.target_root = self.path("target-root")
        os.makedirs(self.target_root)

    def profile(
        self,
        mount_path: str | None = None,
        server_root: str | None = None,
        export: str = "srv:/export",
        **kwargs,
    ) -> NfsTargetProfile:
        return NfsTargetProfile.from_values(
            mount_path=mount_path or self.target_root,
            expected_export=export,
            server_root=server_root or self.target_root,
            ssh_host="stub-host",
            **kwargs,
        )

    def backend(self, profile: NfsTargetProfile, reader) -> NfsTargetBackend:
        return NfsTargetBackend(profile, ssh_executable=STUB, mountinfo_reader=reader)

    def initialize(self, profile: NfsTargetProfile, reader):
        return initialize_nfs_target(
            profile, ssh_executable=STUB, mountinfo_reader=reader
        )


class NfsInitCase(NfsCompositeCase):
    def test_initialize_binds_a_shared_uuid_and_diagnoses_read_only(self) -> None:
        reader = synthetic_mount(self.target_root)
        diagnosis = self.initialize(self.profile(), reader)
        self.assertTrue(diagnosis.initialized)
        self.assertTrue(diagnosis.target_uuid)
        self.assertEqual(diagnosis.root, os.fsencode(self.target_root))
        with open(
            os.path.join(self.target_root, ".mdma", "target.json"), encoding="utf-8"
        ) as stream:
            record = json.load(stream)
        self.assertEqual(record["target_uuid"], diagnosis.target_uuid)

        again = diagnose_nfs_target(
            self.profile(), ssh_executable=STUB, mountinfo_reader=reader
        )
        self.assertTrue(again.initialized)
        self.assertEqual(again.target_uuid, diagnosis.target_uuid)

    def test_repeated_initialization_preserves_identity(self) -> None:
        reader = synthetic_mount(self.target_root)
        first = self.initialize(self.profile(), reader)
        second = self.initialize(self.profile(), reader)
        self.assertEqual(first.target_uuid, second.target_uuid)

    def test_diagnose_reports_uninitialized_without_writing(self) -> None:
        reader = synthetic_mount(self.target_root)
        diagnosis = diagnose_nfs_target(
            self.profile(), ssh_executable=STUB, mountinfo_reader=reader
        )
        self.assertFalse(diagnosis.initialized)
        self.assertIsNone(diagnosis.target_uuid)
        self.assertFalse(os.path.exists(os.path.join(self.target_root, ".mdma")))

    def test_wrong_export_is_rejected_before_any_write(self) -> None:
        reader = synthetic_mount(self.target_root, export="srv:/other")
        with self.assertRaisesRegex(TargetError, "does not match"):
            self.initialize(self.profile(), reader)
        self.assertFalse(os.path.exists(os.path.join(self.target_root, ".mdma")))

    def test_mismatched_nfs_and_ssh_roots_cannot_initialize(self) -> None:
        client = self.path("client-root")
        server = self.path("server-root")
        os.makedirs(client)
        os.makedirs(server)
        reader = synthetic_mount(client)
        profile = self.profile(mount_path=client, server_root=server)
        with self.assertRaises(TargetError):
            self.initialize(profile, reader)

    def test_mismatched_identity_is_rejected_by_diagnosis(self) -> None:
        initialize_ssh_target(
            SshTargetProfile.from_values(host="stub-host", root=self.target_root, port=22),
            ssh_executable=STUB,
        )
        client = self.path("client-root")
        os.makedirs(os.path.join(client, ".mdma"))
        decoy = {
            "schema": "mdma.target",
            "version": 1,
            "target_uuid": str(uuid.uuid4()),
            "filesystem_type": "ext4",
            "capabilities": {
                "hardlinks": True,
                "file_fsync": True,
                "directory_fsync": True,
            },
        }
        with open(os.path.join(client, ".mdma", "target.json"), "w", encoding="utf-8") as stream:
            json.dump(decoy, stream)
        reader = synthetic_mount(client)
        profile = self.profile(mount_path=client, server_root=self.target_root)
        with self.assertRaisesRegex(TargetError, "different targets"):
            diagnose_nfs_target(profile, ssh_executable=STUB, mountinfo_reader=reader)

    def test_challenge_routes_succeeds_on_a_consistent_mount(self) -> None:
        reader = synthetic_mount(self.target_root)
        diagnosis = self.initialize(self.profile(), reader)
        backend = self.backend(self.profile(), reader)
        self.assertEqual(backend.challenge_routes(), diagnosis.target_uuid)
        backend.close()


class NfsMountSafetyCase(NfsCompositeCase):
    def test_open_rejects_an_unmounted_local_directory(self) -> None:
        before = set(os.listdir(self.target_root))
        reader = synthetic_mount(self.target_root, filesystem_type="ext4")
        backend = self.backend(self.profile(), reader)
        with self.assertRaisesRegex(TargetError, "not an NFS mount"):
            backend.challenge_routes()
        self.assertEqual(set(os.listdir(self.target_root)), before)

    def test_mid_run_mount_change_stops_writes_below_the_mountpoint(self) -> None:
        from mdma.nfs_target import NfsMountSession

        client = self.path("client")
        os.makedirs(client)
        before = set(os.listdir(client))

        class MutableReader:
            def __init__(self, record):
                self.record = record

            def __call__(self):
                return [self.record]

        reader = MutableReader(synthetic_mount(client)()[0])
        session = NfsMountSession(
            self.profile(mount_path=client, server_root=client), reader
        )
        session.open()
        try:
            # The mount is replaced (unmounted) before the next operation.
            reader.record = synthetic_mount(client, filesystem_type="ext4")()[0]
            with self.assertRaisesRegex(TargetError, "not an NFS mount"):
                session.open_relative(b"would-be-file", os.O_WRONLY | os.O_CREAT, 0o600)
        finally:
            session.close()
        self.assertEqual(set(os.listdir(client)), before)

    def test_replaced_mount_identity_is_detected(self) -> None:
        from mdma.nfs_target import NfsMountSession

        client = self.path("client")
        os.makedirs(client)

        class MutableReader:
            def __init__(self, record):
                self.record = record

            def __call__(self):
                return [self.record]

        reader = MutableReader(synthetic_mount(client)()[0])
        session = NfsMountSession(
            self.profile(mount_path=client, server_root=client), reader
        )
        session.open()
        try:
            replacement = synthetic_mount(client)()[0]
            object.__setattr__(replacement, "mount_id", 999)
            reader.record = replacement
            with self.assertRaisesRegex(TargetError, "identity changed"):
                session.revalidate()
        finally:
            session.close()


class NfsIsolationCase(NfsCompositeCase):
    """Every potentially blocking NFS syscall runs in a supervised worker."""

    def backend_on(
        self, reader, liveness: float = 0.3
    ) -> NfsTargetBackend:
        return NfsTargetBackend(
            self.profile(),
            ssh_executable=STUB,
            mountinfo_reader=reader,
            worker_supervisor=NfsWorkerSupervisor(liveness_seconds=liveness),
        )

    def test_mount_open_is_isolated_in_a_supervised_worker(self) -> None:
        reader = synthetic_mount(self.target_root)
        backend = self.backend_on(reader)
        with patch.dict(os.environ, {STALL_ENV: "5"}):
            with self.assertRaises(NfsWorkerPendingError) as caught:
                backend.open_session()
        self.assertTrue(caught.exception.cancellation_pending)
        _stalled_pid(self, caught.exception)

    def test_client_read_is_isolated_in_a_supervised_worker(self) -> None:
        reader = synthetic_mount(self.target_root)
        self.initialize(self.profile(), reader)
        backend = self.backend_on(reader)
        backend.open_session()  # mount open completes before the stall begins
        with patch.dict(os.environ, {STALL_ENV: "5"}):
            with self.assertRaises(NfsWorkerPendingError) as caught:
                backend._read_client(b".mdma/target.json")
        _stalled_pid(self, caught.exception)
        backend.close()

    def test_pending_probe_error_is_not_masked_by_cleanup(self) -> None:
        reader = synthetic_mount(self.target_root)
        self.initialize(self.profile(), reader)
        backend = self.backend_on(reader)
        backend.open_session()  # mount open completes before the stall begins
        # A stalled worker during a route probe must surface as pending, and
        # probe cleanup must not replace it with a different error or release
        # the active attempt.
        with patch.dict(os.environ, {STALL_ENV: "5"}):
            with self.assertRaises(NfsWorkerPendingError) as caught:
                backend.challenge_routes()
        self.assertTrue(caught.exception.cancellation_pending)
        _stalled_pid(self, caught.exception)
        backend.close()

    def test_mount_lookup_does_not_resolve_the_nfs_path(self) -> None:
        reader = synthetic_mount(self.target_root)
        session = NfsMountSession(self.profile(), reader)
        with patch(
            "mdma.nfs_target.os.path.realpath",
            side_effect=AssertionError("the NFS path must not be resolved"),
        ):
            record = session._validate()
        self.assertEqual(record.mount_point, os.fsencode(self.target_root))

    def test_controller_performs_no_metadata_access_on_open(self) -> None:
        reader = synthetic_mount(self.target_root)
        backend = self.backend_on(reader)
        calls = {"count": 0}
        real_fstat = os.fstat

        def counting_fstat(fd):
            calls["count"] += 1
            return real_fstat(fd)

        with patch("os.fstat", counting_fstat):
            backend.open_session()
        # The worker (a separate process) does its own fstat; the controller
        # must not touch the pinned descriptor's metadata.
        self.assertEqual(calls["count"], 0)
        backend.close()

    def test_mount_change_after_staging_stops_publication(self) -> None:
        client = self.target_root
        reader = MutableReader(synthetic_mount(client)()[0])
        self.initialize(self.profile(), reader)
        backend = self.backend(self.profile(), reader)
        source = os.path.join(self.root, "src.bin")
        with open(source, "wb") as stream:
            stream.write(b"payload")
        snapshot = hash_source(source)
        job_id, attempt_id = str(uuid.uuid4()), str(uuid.uuid4())
        staging = backend.create_staging(job_id, attempt_id)
        backend.stage_from_source(staging, os.fsencode(source), snapshot)
        backend.flush(staging)
        # The mount is replaced mid-run, after staging but before publication.
        replacement = synthetic_mount(client)()[0]
        object.__setattr__(replacement, "mount_id", 999)
        reader.record = replacement
        with self.assertRaisesRegex(TargetError, "identity changed"):
            backend.publish_no_replace(staging, b"media/x.bin")
        backend.release_staging(staging)
        backend.close()
        self.assertFalse(os.path.exists(os.path.join(client, "media", "x.bin")))


class NfsReconciliationCase(NfsCompositeCase):
    def test_ssh_and_nfs_routes_share_one_identity(self) -> None:
        from mdma.ssh_target import SshTargetBackend, diagnose_ssh_target

        reader = synthetic_mount(self.target_root)
        diagnosis = self.initialize(self.profile(), reader)
        ssh_profile = SshTargetProfile.from_values(
            host="stub-host", root=self.target_root, port=22
        )
        ssh_diagnosis = diagnose_ssh_target(ssh_profile, ssh_executable=STUB)
        self.assertEqual(ssh_diagnosis.target_uuid, diagnosis.target_uuid)

        nfs_backend = self.backend(self.profile(), reader)
        ssh_backend = SshTargetBackend(ssh_profile, ssh_executable=STUB)
        self.assertEqual(nfs_backend.normalized_root(), ssh_backend.normalized_root())
        self.assertTrue(nfs_backend.root_matches(ssh_backend.root))
        self.assertTrue(ssh_backend.root_matches(nfs_backend.root))
        nfs_backend.close()

    def test_interrupted_attempt_is_retained_and_never_reused(self) -> None:
        reader = synthetic_mount(self.target_root)
        self.initialize(self.profile(), reader)
        backend = self.backend(self.profile(), reader)
        source = os.path.join(self.root, "source.bin")
        payload = b"retain-me" * 1000
        with open(source, "wb") as stream:
            stream.write(payload)
        snapshot = hash_source(source)

        job_id = str(uuid.uuid4())
        interrupted = str(uuid.uuid4())
        staging_a = backend.create_staging(job_id, interrupted)
        backend.stage_from_source(staging_a, os.fsencode(source), snapshot)
        backend.release_staging(staging_a)

        completed = str(uuid.uuid4())
        staging_b = backend.create_staging(job_id, completed)
        backend.stage_from_source(staging_b, os.fsencode(source), snapshot)
        backend.flush(staging_b)
        backend.publish_no_replace(staging_b, b"media.bin")
        backend.release_staging(staging_b)

        unresolved = backend.cleanup_job_staging(job_id)
        backend.close()
        # The interrupted attempt's writer result is unproven over SSH, so its
        # staging is retained instead of being removed or reused.
        self.assertTrue(any(interrupted in item for item in unresolved))
        self.assertFalse(any(completed in item for item in unresolved))
        self.assertTrue(os.path.exists(staging_a))
        self.assertFalse(os.path.exists(staging_b))
        with open(os.path.join(self.target_root, "media.bin"), "rb") as stream:
            self.assertEqual(stream.read(), payload)


    def test_over_mounting_the_same_path_is_detected(self) -> None:
        from mdma.nfs_target import NfsMountSession

        client = self.path("client")
        os.makedirs(client)
        reader = MutableReader(synthetic_mount(client)()[0])
        session = NfsMountSession(
            self.profile(mount_path=client, server_root=client), reader
        )
        session.open()
        try:
            bound = reader.record
            # The path is mounted over again, and the covering mount carries a
            # SMALLER id: mount ids are reused by the kernel, so neither the
            # id nor the list order identifies the visible mount. mdma must
            # refuse the ambiguity instead of writing into the hidden mount.
            covering = MountRecord(
                mount_id=bound.mount_id - 1,
                parent_id=bound.parent_id,
                device=bound.device,
                root=b"/",
                mount_point=bound.mount_point,
                mount_options=bound.mount_options,
                filesystem_type=bound.filesystem_type,
                source=bound.source,
                super_options=bound.super_options,
            )
            reader.stack(covering)
            with self.assertRaisesRegex(TargetError, "covered by multiple mounts"):
                session.revalidate()
        finally:
            session.close()


    def test_over_mounted_ancestor_stops_confirmation(self) -> None:
        from mdma.nfs_target import NfsMountSession

        client = self.path("client")
        os.makedirs(client)
        bound = synthetic_mount(client)()[0]
        # The parent mount of the bound archive: the synthetic bound record
        # names it as its parent, so the initial chain is complete and the
        # archive is visible.
        ancestor_root = MountRecord(
            mount_id=bound.parent_id,
            parent_id=bound.parent_id,
            device=bound.device,
            root=b"/",
            mount_point=os.fsencode(self.root),
            mount_options=bound.mount_options,
            filesystem_type=bound.filesystem_type,
            source=b"root-server:/srv/root",
            super_options=bound.super_options,
        )
        reader = MutableReader([ancestor_root, bound])
        session = NfsMountSession(
            self.profile(mount_path=client, server_root=client), reader
        )
        session.open()
        try:
            # ... is mounted over again by another mount. The bound entry keeps
            # its unchanged identity below the hidden subtree, so the ancestor
            # ambiguity is what reveals the over-mount.
            covering = MountRecord(
                mount_id=bound.parent_id - 1,
                parent_id=bound.parent_id,
                device=ancestor_root.device,
                root=b"/",
                mount_point=os.fsencode(self.root),
                mount_options=bound.mount_options,
                filesystem_type=bound.filesystem_type,
                source=b"covering-server:/srv/covering",
                super_options=bound.super_options,
            )
            reader.stack(covering)
            with self.assertRaisesRegex(TargetError, "over-mounted ancestor"):
                session.revalidate()
        finally:
            session.close()


    def test_first_time_mounted_ancestor_stops_confirmation(self) -> None:
        from mdma.nfs_target import NfsMountSession

        client = self.path("client")
        os.makedirs(client)
        bound = synthetic_mount(client)()[0]
        # Only the archive is mounted: the parent directory is a plain
        # directory, so no ancestor entry exists yet.
        reader = MutableReader(bound)
        session = NfsMountSession(
            self.profile(mount_path=client, server_root=client), reader
        )
        session.open()
        try:
            # A filesystem is mounted on the parent directory for the first
            # time. Its mount id is not part of the bound mount's parent
            # chain, so the archive below it is no longer visible and the
            # binding must be refused before anything is confirmed.
            new_parent = MountRecord(
                mount_id=bound.mount_id - 7,
                parent_id=36,
                device=bound.device,
                root=b"/",
                mount_point=os.fsencode(self.root),
                mount_options=bound.mount_options,
                filesystem_type=bound.filesystem_type,
                source=b"new-server:/srv/parent",
                super_options=bound.super_options,
            )
            reader.stack(new_parent)
            with self.assertRaisesRegex(TargetError, "not visible on this client"):
                session.revalidate()
        finally:
            session.close()


class NfsTransferCase(NfsCompositeCase):
    def test_verified_copy_writes_through_mount_and_verifies_over_ssh(self) -> None:
        reader = synthetic_mount(self.target_root)
        self.initialize(self.profile(), reader)
        backend = self.backend(self.profile(), reader)
        source = os.path.join(self.root, "source.bin")
        payload = os.urandom(2 * 1024 * 1024 + 17)
        with open(source, "wb") as stream:
            stream.write(payload)
        job_id, attempt_id = str(uuid.uuid4()), str(uuid.uuid4())
        result = copy_verified_file(
            backend, os.fsencode(source), b"media/2026/photo.bin", job_id, attempt_id
        )
        backend.close()
        self.assertEqual(result.sha256, hashlib.sha256(payload).hexdigest())
        published = os.path.join(self.target_root, "media", "2026", "photo.bin")
        with open(published, "rb") as stream:
            self.assertEqual(stream.read(), payload)

    def test_ssh_loss_withholds_confirmation(self) -> None:
        reader = synthetic_mount(self.target_root)
        self.initialize(self.profile(), reader)
        backend = self.backend(self.profile(), reader)
        source = os.path.join(self.root, "ssh-loss.bin")
        with open(source, "wb") as stream:
            stream.write(b"never-confirmed")
        snapshot = hash_source(source)
        job_id, attempt_id = str(uuid.uuid4()), str(uuid.uuid4())
        staging = backend.create_staging(job_id, attempt_id)
        backend.stage_from_source(staging, os.fsencode(source), snapshot)
        backend.flush(staging)
        # The mount stays writable, but the SSH route fails before publication.
        with patch.dict(os.environ, {"MDMA_SSH_STUB_MODE": "garbage"}):
            with self.assertRaises((SshConnectionError, SshProtocolError, TargetError)):
                backend.publish_no_replace(staging, b"media/lost.bin")
        backend.release_staging(staging)
        unresolved = backend.cleanup_job_staging(job_id)
        backend.close()
        self.assertFalse(os.path.exists(os.path.join(self.target_root, "media", "lost.bin")))
        self.assertTrue(any(attempt_id in item for item in unresolved))

    def test_client_cache_equality_cannot_override_server_mismatch(self) -> None:
        """A staged file corrupted on the server is caught by the SSH hash."""
        reader = synthetic_mount(self.target_root)
        self.initialize(self.profile(), reader)
        backend = self.backend(self.profile(), reader)
        source = os.path.join(self.root, "source.bin")
        payload = b"A" * 4096
        with open(source, "wb") as stream:
            stream.write(payload)
        snapshot = hash_source(source)
        job_id, attempt_id = str(uuid.uuid4()), str(uuid.uuid4())
        staging = backend.create_staging(job_id, attempt_id)
        backend.stage_from_source(staging, os.fsencode(source), snapshot)
        backend.flush(staging)
        # Corrupt the server-side bytes after staging but before verification.
        relative = os.path.relpath(staging, backend.root)
        with open(staging, "r+b") as stream:
            stream.seek(0)
            stream.write(b"B" * 16)
        digest, _size, _before, _after = backend.hash(relative)
        backend.release_staging(staging)
        backend.close()
        self.assertNotEqual(digest, snapshot.sha256)


if __name__ == "__main__":
    unittest.main()
