"""SSH backend tests against an isolated real OpenSSH server.

The fixture starts a real ``sshd`` on an unprivileged localhost port with
generated host and user keys and an isolated ``known_hosts``. The fixture
server provides the mandatory Linux utilities and deliberately requires no
mdma, Python or rsync on the "remote" side.

Every test uses its own fresh target root so tests stay independent. Tests
skip when no runnable ``sshd`` exists (see ``tests/ssh_fixture.py``), so the
suite still passes on hosts without an SSH server.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat as stat_module
import subprocess
import time
import unittest
import uuid
from unittest.mock import patch

from mdma.sourceio import SourceChangedError, hash_source
from mdma.ssh_target import (
    SshConnectionError,
    SshProtocolError,
    SshTargetBackend,
    SshTargetProfile,
    diagnose_ssh_target,
    initialize_ssh_target,
)
from mdma.targets import TargetError
from tests import ssh_fixture
from tests.helpers import BaseCase, write


class _MissingServer(unittest.SkipTest):
    pass


SSH_EXECUTABLE = shutil.which("ssh") or "/usr/bin/ssh"


class SshServerCase(BaseCase):
    """Base case with one isolated real SSH server per class and root per test."""

    server = None

    @classmethod
    def setUpClass(cls) -> None:
        if ssh_fixture.find_sshd() is None:
            raise _MissingServer("no runnable sshd available for SSH target tests")
        try:
            cls._server_context = ssh_fixture.TemporarySshServer()
            cls.server = cls._server_context.__enter__()
        except ssh_fixture.SshServerUnavailable as exc:  # pragma: no cover - env dependent
            cls._server_context = None
            raise _MissingServer(str(exc)) from exc

    @classmethod
    def tearDownClass(cls) -> None:
        context = getattr(cls, "_server_context", None)
        if context is not None:
            context.__exit__(None, None, None)
            cls._server_context = None
            cls.server = None

    def profile(self, root_override: str | None = None) -> SshTargetProfile:
        return SshTargetProfile.from_values(
            self.server.host,
            root_override or self.target_root,
            user=self.server.user,
            port=self.server.port,
        )

    def backend(self, root_override: str | None = None, **kwargs) -> SshTargetBackend:
        return SshTargetBackend(
            self.profile(root_override), extra_options=self.server.options(), **kwargs
        )

    def initialize(self, root_override: str | None = None):
        return initialize_ssh_target(
            self.profile(root_override), extra_options=self.server.options()
        )

    def remote_path(self, relative: str) -> str:
        return os.path.join(self.target_root, relative)


class SshLifecycleCase(SshServerCase):
    """Remote identity, capability checks and explicit failure modes."""

    def setUp(self) -> None:
        super().setUp()
        self.target_root = self.path("target-root")
        os.makedirs(self.target_root)

    def test_initialize_and_diagnose_report_a_stable_identity(self) -> None:
        diagnosis = self.initialize()
        self.assertTrue(diagnosis.initialized)
        self.assertTrue(diagnosis.target_uuid)
        self.assertTrue(diagnosis.hardlinks)
        self.assertTrue(diagnosis.file_fsync)
        self.assertTrue(diagnosis.directory_fsync)
        again = diagnose_ssh_target(self.profile(), extra_options=self.server.options())
        self.assertEqual(again.target_uuid, diagnosis.target_uuid)
        self.assertEqual(diagnosis.root, os.fsencode(self.target_root))

    def test_repeated_initialization_never_replaces_identity(self) -> None:
        first = self.initialize()
        second = self.initialize()
        self.assertEqual(first.target_uuid, second.target_uuid)
        with open(
            os.path.join(self.target_root, ".mdma", "target.json"), encoding="utf-8"
        ) as stream:
            record = json.load(stream)
        self.assertEqual(record["schema"], "mdma.target")
        self.assertEqual(record["target_uuid"], first.target_uuid)

    def test_diagnosis_without_initialization_creates_nothing(self) -> None:
        diagnosis = diagnose_ssh_target(self.profile(), extra_options=self.server.options())
        self.assertFalse(diagnosis.initialized)
        self.assertIsNone(diagnosis.target_uuid)
        self.assertFalse(os.path.exists(os.path.join(self.target_root, ".mdma")))

    def test_initialization_accepts_hostile_root_paths(self) -> None:
        """Special characters in the target root must stay pure data."""
        marker = os.path.join(self.root, "EXECUTED")
        hostile_root = os.path.join(
            self.root, "root with space", f"$(touch {marker}) 'quoted'"
        )
        os.makedirs(hostile_root)
        diagnosis = self.initialize(hostile_root)
        self.assertTrue(diagnosis.initialized)
        self.assertTrue(diagnosis.target_uuid)
        self.assertFalse(os.path.exists(marker))
        metadata = os.path.join(hostile_root, ".mdma")
        self.assertEqual(sorted(os.listdir(metadata)), ["receipts", "staging", "target.json"])
        self.assertFalse(any(name.endswith(".new") for name in os.listdir(metadata)))
        again = initialize_ssh_target(
            self.profile(hostile_root), extra_options=self.server.options()
        )
        self.assertEqual(again.target_uuid, diagnosis.target_uuid)
        self.assertFalse(os.path.exists(marker))

    def test_concurrent_initialization_never_corrupts_the_identity(self) -> None:
        import threading

        results: list[str] = []
        errors: list[BaseException] = []
        barrier = threading.Barrier(3)

        def initialize() -> None:
            try:
                barrier.wait(timeout=10)
                results.append(self.initialize().target_uuid or "")
            except BaseException as exc:  # pragma: no cover - surfaced below
                errors.append(exc)

        threads = [threading.Thread(target=initialize) for _ in range(2)]
        for thread in threads:
            thread.start()
        barrier.wait(timeout=10)
        for thread in threads:
            thread.join(timeout=30)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        # Both initializers must observe the same, still valid identity.
        self.assertEqual(results[0], results[1])
        with open(
            os.path.join(self.target_root, ".mdma", "target.json"), encoding="utf-8"
        ) as stream:
            record = json.load(stream)
        self.assertEqual(record["target_uuid"], results[0])
        self.assertTrue(all(record["capabilities"].values()))
        # No scratch file may survive.
        leftovers = [
            name for name in os.listdir(os.path.join(self.target_root, ".mdma"))
            if name.endswith(".new")
        ]
        self.assertEqual(leftovers, [])

    def test_missing_root_is_a_defined_target_error(self) -> None:
        missing = os.path.join(self.target_root, "absent-root")
        with self.assertRaisesRegex(TargetError, "does not exist"):
            self.backend(missing).validate()

    def test_unavailable_credentials_fail_without_hanging(self) -> None:
        backend = SshTargetBackend(
            self.profile(),
            extra_options=(
                ("IdentitiesOnly", "yes"),
                ("IdentityFile", "/nonexistent/mdma-test-key"),
                ("UserKnownHostsFile", self.server.known_hosts),
            ),
        )
        with self.assertRaises(SshConnectionError) as caught:
            backend.validate()
        self.assertIn("authentication", str(caught.exception))

    def test_existing_master_does_not_bypass_connection_checks(self) -> None:
        control = self.path("master.sock")
        argv = [SSH_EXECUTABLE, "-F", "/dev/null", "-M", "-N", "-S", control]
        for key, value in self.server.options():
            argv.extend(["-o", f"{key}={value}"])
        argv.extend(["-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
                     "-p", str(self.server.port), self.profile().destination()])
        master = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 10
            while not os.path.exists(control) and master.poll() is None:
                self.assertLess(time.monotonic(), deadline, "SSH master did not start")
                time.sleep(0.05)
            self.assertIsNone(master.poll(), "SSH master exited before the probe")
            empty = self.path("empty_known_hosts")
            write(empty.encode(), b"")
            stale = self.path("stale_known_hosts")
            with open(self.server.known_hosts, encoding="ascii") as stream:
                host_field = stream.read().split()[0]
            with open(self.server.user_key + ".pub", encoding="ascii") as stream:
                other_public = stream.read().strip()
            write(stale.encode(), f"{host_field} {other_public}\n".encode())
            for identity, known_hosts, expected in (
                (self.path("absent_key"), self.server.known_hosts, "authentication"),
                (self.server.user_key, empty, "host key"),
                (self.server.user_key, stale, "host key"),
            ):
                with self.subTest(expected=expected):
                    backend = SshTargetBackend(self.profile(), extra_options=(
                        ("ControlMaster", "auto"), ("ControlPath", control),
                        ("IdentityFile", identity), ("IdentitiesOnly", "yes"),
                        ("UserKnownHostsFile", known_hosts),
                        ("GlobalKnownHostsFile", "/dev/null"),
                    ))
                    with self.assertRaises(SshConnectionError) as caught:
                        backend.validate()
                    self.assertIn(expected, str(caught.exception).lower())
            self.assertEqual(os.listdir(self.target_root), [])
        finally:
            master.terminate()
            master.communicate(timeout=10)

    def test_unknown_host_key_fails_before_any_transfer(self) -> None:
        empty = os.path.join(self.root, "empty_known_hosts")
        write(empty.encode(), b"")
        backend = SshTargetBackend(
            self.profile(),
            extra_options=(
                ("IdentityFile", self.server.user_key),
                ("IdentitiesOnly", "yes"),
                ("UserKnownHostsFile", empty),
            ),
        )
        with self.assertRaises(SshConnectionError) as caught:
            backend.validate()
        self.assertIn("host key", str(caught.exception).lower())
        self.assertEqual(os.listdir(self.target_root), [])

    def test_changed_host_key_fails(self) -> None:
        altered = os.path.join(self.root, "altered_known_hosts")
        host_field = open(self.server.known_hosts, encoding="ascii").read().split()[0]
        fake = (
            "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIL6Jr2k8kJ8u0oQ1j6gmV4mXp2x0nGm4sJ2hXqWz1aBc"
        )
        with open(altered, "w", encoding="ascii") as stream:
            stream.write(f"{host_field} {fake}\n")
        backend = SshTargetBackend(
            self.profile(),
            extra_options=(
                ("IdentityFile", self.server.user_key),
                ("IdentitiesOnly", "yes"),
                ("UserKnownHostsFile", altered),
            ),
        )
        with self.assertRaises(SshConnectionError) as caught:
            backend.validate()
        self.assertIn("host key", str(caught.exception).lower())

    def test_missing_utilities_name_each_missing_operation(self) -> None:
        # A PATH with only a shell symlink: the login shell works, every
        # mandatory utility is absent and no helper may be installed.
        shell_only = os.path.join(self.root, "shell-only")
        os.makedirs(shell_only)
        os.symlink("/bin/sh", os.path.join(shell_only, "sh"))
        try:
            with ssh_fixture.TemporarySshServer(
                extra_config=f"SetEnv PATH={shell_only}\n"
            ) as restricted:
                root = os.path.join(restricted.base, "restricted-root")
                os.makedirs(root, exist_ok=True)
                profile = SshTargetProfile.from_values(
                    restricted.host, root, user=restricted.user, port=restricted.port
                )
                backend = SshTargetBackend(profile, extra_options=restricted.options())
                with self.assertRaises(TargetError) as caught:
                    backend.validate()
                message = str(caught.exception)
                self.assertIn("helper", message)
                for expected in (
                    "sha256sum (hashing)",
                    "find (directory enumeration)",
                    "sync (persistence)",
                ):
                    self.assertIn(expected, message)
                self.assertEqual(os.listdir(root), [])
        except ssh_fixture.SshServerUnavailable as exc:  # pragma: no cover - env dependent
            self.skipTest(f"restricted sshd unavailable: {exc}")


class SshBackendContractCase(SshServerCase):
    """The shared target contract executed over real SSH."""

    def setUp(self) -> None:
        super().setUp()
        self.target_root = self.path("target-root")
        os.makedirs(self.target_root)
        self.initialize()
        self.backend_instance = self.backend()
        self.job_id = str(uuid.uuid4())

    def _stage(self, data: bytes) -> tuple[bytes, dict]:
        attempt = str(uuid.uuid4())
        staging = self.backend_instance.create_staging(self.job_id, attempt)
        self.backend_instance.write(staging, data)
        self.backend_instance.flush(staging)
        relative = os.path.relpath(staging, self.backend_instance.root)
        return staging, {"attempt": attempt, "relative": relative}

    def test_read_only_probes_round_trip(self) -> None:
        write(self.remote_path("2026/01/a.jpg").encode(), b"payload")
        entry = self.backend_instance.stat_entry(b"2026/01/a.jpg")
        self.assertIsNotNone(entry)
        self.assertTrue(stat_module.S_ISREG(entry.st_mode))
        self.assertEqual(entry.st_size, 7)
        self.assertIsNone(self.backend_instance.stat_entry(b"2026/01/missing.jpg"))
        self.assertEqual(self.backend_instance.list_entries(b"2026/01"), [b"a.jpg"])
        self.assertEqual(self.backend_instance.list_entries(b"2026"), [b"01"])
        self.assertIn(b".mdma", self.backend_instance.list_entries())

    def test_hash_and_sync_read_real_remote_content(self) -> None:
        write(self.remote_path("video.mov").encode(), b"media payload")
        self.backend_instance.sync_existing(b"video.mov")
        digest, size, before, after = self.backend_instance.hash(b"video.mov")
        self.assertEqual(digest, hashlib.sha256(b"media payload").hexdigest())
        self.assertEqual(size, 13)
        self.assertTrue(stat_module.S_ISREG(before.st_mode))
        self.assertTrue(stat_module.S_ISREG(after.st_mode))

    def test_large_streamed_write_matches_the_source_hash(self) -> None:
        source = os.path.join(self.root, "source.bin")
        data = os.urandom(4 * 1024 * 1024)
        write(source.encode(), data)
        snapshot = hash_source(source)
        staging = self.backend_instance.create_staging(self.job_id, str(uuid.uuid4()))
        stream_hash, copied = self.backend_instance.stage_from_source(
            staging, source.encode(), snapshot
        )
        self.assertEqual(stream_hash, snapshot.sha256)
        self.assertEqual(copied, len(data))
        self.backend_instance.flush(staging)
        digest, size, _before, _after = self.backend_instance.hash(
            os.path.relpath(staging, self.backend_instance.root)
        )
        self.assertEqual(digest, snapshot.sha256)
        self.assertEqual(size, len(data))

    def test_successful_sending_alone_cannot_pass_verification(self) -> None:
        source = os.path.join(self.root, "source.bin")
        write(source.encode(), b"correct bytes")
        snapshot = hash_source(source)
        staging = self.backend_instance.create_staging(self.job_id, str(uuid.uuid4()))
        self.backend_instance.stage_from_source(staging, source.encode(), snapshot)
        self.backend_instance.flush(staging)
        relative = os.path.relpath(staging, self.backend_instance.root)
        # Corrupt the server-side bytes after the send stream succeeded.
        write(os.path.join(self.target_root.encode(), relative), b"damaged bytes!")
        digest, size, _before, _after = self.backend_instance.hash(relative)
        self.assertNotEqual(digest, snapshot.sha256)
        self.assertEqual(size, len(b"damaged bytes!"))
        # The transfer layer compares the staged hash with the source hash, so
        # corrupted server content can never be published as verified.
        from mdma.transfer import VerificationError, verify_existing_candidate

        write(os.path.join(self.target_root.encode(), b"2026/01/corrupt.jpg"), b"damaged bytes!")
        with self.assertRaises(VerificationError):
            verify_existing_candidate(
                self.backend_instance,
                source.encode(),
                b"2026/01/corrupt.jpg",
            )

    def test_free_destination_is_published_with_matching_bytes(self) -> None:
        staging, _info = self._stage(b"published content")
        self.backend_instance.publish_no_replace(staging, b"2026/01/fresh.jpg")
        digest, size, _b, _a = self.backend_instance.hash(b"2026/01/fresh.jpg")
        self.assertEqual(digest, hashlib.sha256(b"published content").hexdigest())
        self.assertEqual(size, len(b"published content"))

    def test_occupied_destination_is_preserved_without_overwrite(self) -> None:
        write(self.remote_path("2026/01/kept.jpg").encode(), b"existing content")
        staging, _info = self._stage(b"new content")
        with self.assertRaises(FileExistsError):
            self.backend_instance.publish_no_replace(staging, b"2026/01/kept.jpg")
        digest, _size, _b, _a = self.backend_instance.hash(b"2026/01/kept.jpg")
        self.assertEqual(digest, hashlib.sha256(b"existing content").hexdigest())

    def test_concurrent_destination_creation_is_detected(self) -> None:
        write(self.remote_path("2026/race.jpg").encode(), b"competitor bytes")
        staging, _info = self._stage(b"planned bytes")
        with self.assertRaises(FileExistsError):
            self.backend_instance.publish_no_replace(staging, b"2026/race.jpg")
        digest, _size, _b, _a = self.backend_instance.hash(b"2026/race.jpg")
        self.assertEqual(digest, hashlib.sha256(b"competitor bytes").hexdigest())

    def test_publication_collision_reaches_the_shared_conflict_handling(self) -> None:
        """A collision must look like the local no-replace failure."""
        source = os.path.join(self.root, "collision-source.bin")
        write(source.encode(), b"different bytes")
        write(self.remote_path("2026/01/taken.jpg").encode(), b"occupant")
        from mdma.transfer import DestinationConflictError, verify_existing_candidate

        try:
            verify_existing_candidate(self.backend_instance, source.encode(), b"2026/01/taken.jpg")
        except DestinationConflictError:
            pass
        else:  # pragma: no cover - the occupied bytes differ
            self.fail("expected a destination conflict for different bytes")

        payload = os.path.join(self.root, "payload.bin")
        write(payload.encode(), b"payload")
        snapshot = hash_source(payload)
        staging = self.backend_instance.create_staging(self.job_id, str(uuid.uuid4()))
        self.backend_instance.stage_from_source(staging, payload.encode(), snapshot)
        self.backend_instance.flush(staging)
        with self.assertRaises(FileExistsError):
            self.backend_instance.publish_no_replace(staging, b"2026/01/taken.jpg")

    def test_receipts_are_durable_and_readable(self) -> None:
        job_id = str(uuid.uuid4())
        payload = json.dumps(
            {"schema": "mdma.group-receipt", "job_id": job_id, "members": []},
            ensure_ascii=False,
        ).encode()
        path = self.backend_instance.write_receipt(
            job_id, "group", str(uuid.uuid4()), payload
        )
        self.assertEqual(self.backend_instance.read_receipt(path), payload)
        self.assertIn(path, self.backend_instance.receipt_paths(job_id))
        self.assertEqual(self.backend_instance.read_receipts(job_id), [payload])

    def test_receipt_paths_include_every_group(self) -> None:
        job_id = str(uuid.uuid4())
        payloads = []
        for index in range(3):
            payload = json.dumps(
                {"schema": "mdma.group-receipt", "job_id": job_id, "group": index},
                ensure_ascii=False,
            ).encode()
            payloads.append(payload)
            self.backend_instance.write_receipt(
                job_id, f"group-{index}", str(uuid.uuid4()), payload
            )
        found = self.backend_instance.receipt_paths(job_id)
        self.assertEqual(len(found), 3)
        self.assertEqual(sorted(self.backend_instance.read_receipts(job_id)), sorted(payloads))
        # A second job's receipts stay separate.
        other = str(uuid.uuid4())
        self.backend_instance.write_receipt(
            other, "group", str(uuid.uuid4()), b'{"schema": "mdma.group-receipt"}'
        )
        self.assertEqual(len(self.backend_instance.receipt_paths(other)), 1)
        self.assertEqual(len(self.backend_instance.receipt_paths(job_id)), 3)

    def test_hash_surfaces_read_errors_instead_of_partial_streams(self) -> None:
        if os.geteuid() == 0:  # pragma: no cover - root ignores file modes
            self.skipTest("file permissions cannot block root")
        target = self.remote_path("unreadable.bin")
        write(target.encode(), b"0123456789")
        os.chmod(target, 0o000)
        self.addCleanup(os.chmod, target, 0o600)
        with self.assertRaises((TargetError, SshConnectionError)):
            self.backend_instance.hash(b"unreadable.bin")

    def test_receipt_attempt_cannot_be_reused(self) -> None:
        job_id = str(uuid.uuid4())
        attempt = str(uuid.uuid4())
        payload = json.dumps({"schema": "x", "job_id": job_id}).encode()
        self.backend_instance.write_receipt(job_id, "group", attempt, payload)
        with self.assertRaises(TargetError):
            self.backend_instance.write_receipt(job_id, "group", attempt, payload)

    def test_cleanup_removes_owned_released_attempts(self) -> None:
        staging, info = self._stage(b"data to discard")
        self.backend_instance.release_staging(staging)
        self.assertEqual(self.backend_instance.cleanup_job_staging(self.job_id), [])
        self.assertIsNone(self.backend_instance.stat_entry(info["relative"]))

    def test_unreleased_attempt_is_retained(self) -> None:
        _staging, info = self._stage(b"still active")
        issues = self.backend_instance.cleanup_job_staging(self.job_id)
        self.assertTrue(any("retained" in issue for issue in issues))
        self.assertIsNotNone(self.backend_instance.stat_entry(info["relative"]))

    def test_foreign_attempt_is_never_cleaned(self) -> None:
        other = SshTargetBackend(self.profile(), extra_options=self.server.options())
        job_id = str(uuid.uuid4())
        staging = other.create_staging(job_id, str(uuid.uuid4()))
        other.write(staging, b"foreign data")
        other.release_staging(staging)
        issues = self.backend_instance.cleanup_job_staging(job_id)
        self.assertTrue(any("not owned by this process" in issue for issue in issues))
        self.assertIsNotNone(other.stat_entry(os.path.relpath(staging, other.root)))

    # -- disconnect recovery -------------------------------------------------

    def _lose_acknowledgement(self, op_id: str):
        """Fault injection: run the remote operation, then drop the response."""
        transport = self.backend_instance._transport
        original = transport.run

        def wrapper(target_op, script, stdin_source=None, stdout_limit=None):
            if target_op == op_id:
                original(target_op, script, stdin_source, stdout_limit or 0)
                raise SshConnectionError(
                    f"simulated disconnect after the remote {op_id} completed"
                )
            return original(target_op, script, stdin_source, stdout_limit or 0)

        return patch.object(transport, "run", side_effect=wrapper)

    def test_disconnect_after_write_marks_the_attempt_ambiguous(self) -> None:
        attempt = str(uuid.uuid4())
        staging = self.backend_instance.create_staging(self.job_id, attempt)
        with self._lose_acknowledgement("write"):
            with self.assertRaises(SshConnectionError):
                self.backend_instance.write(staging, b"bytes")
        state = self.backend_instance._attempts[attempt]
        self.assertTrue(state.ambiguous)
        self.backend_instance.release_staging(staging)
        # Ambiguous attempts are neither reused nor deleted.
        with self.assertRaisesRegex(TargetError, "unproven|ambiguous"):
            self.backend_instance.cleanup_owned_staging(self.job_id, attempt)
        with self.assertRaisesRegex(TargetError, "ambiguous"):
            self.backend_instance.write(staging, b"more")

    def test_disconnect_after_publication_is_reconciled_by_reading(self) -> None:
        staging, info = self._stage(b"published content")
        with self._lose_acknowledgement("publish"):
            with self.assertRaises(SshConnectionError):
                self.backend_instance.publish_no_replace(staging, b"2026/01/recovered.jpg")
        # The final file exists and reconciles to the intended bytes, so the
        # resume path verifies instead of replacing or duplicating it.
        digest, size, _b, _a = self.backend_instance.hash(b"2026/01/recovered.jpg")
        self.assertEqual(digest, hashlib.sha256(b"published content").hexdigest())
        self.assertEqual(size, len(b"published content"))
        self.assertTrue(self.backend_instance._attempts[info["attempt"]].ambiguous)
        issues = self.backend_instance.cleanup_job_staging(self.job_id)
        self.assertTrue(any("retained" in issue for issue in issues))

    def test_disconnect_after_receipt_publication_keeps_receipt_evidence(self) -> None:
        job_id = str(uuid.uuid4())
        payload = json.dumps(
            {"schema": "mdma.group-receipt", "job_id": job_id, "members": []},
            ensure_ascii=False,
        ).encode()
        with self._lose_acknowledgement("publish"):
            with self.assertRaises(SshConnectionError):
                self.backend_instance.write_receipt(
                    job_id, "group", str(uuid.uuid4()), payload
                )
        # The receipt is durable on the target even though the caller lost the
        # acknowledgement, so confirmation is withheld but never lost.
        found = self.backend_instance.receipt_paths(job_id)
        self.assertEqual(len(found), 1)
        self.assertEqual(self.backend_instance.read_receipt(found[0]), payload)

    def test_corrupted_protocol_output_is_not_success(self) -> None:
        backend = self.backend(ssh_executable=_stub_executable())
        with patch.dict(os.environ, {"MDMA_SSH_STUB_MODE": "garbage"}):
            with self.assertRaises((SshProtocolError, SshConnectionError)):
                backend.stat_entry(b"anything")


class SshSourceSafetyCase(SshServerCase):
    """SSH transfers must reject observable source changes like the local one."""

    def setUp(self) -> None:
        super().setUp()
        self.target_root = self.path("target-root")
        os.makedirs(self.target_root)
        self.initialize()
        self.backend_instance = self.backend()
        self.job_id = str(uuid.uuid4())

    def _replace_with_identical_bytes(self, source: str, payload: bytes, snapshot) -> None:
        """Swap the source for a different inode with identical bytes."""
        replacement = self.path("replacement.bin")
        write(replacement.encode(), payload)
        os.utime(replacement, ns=(snapshot.mtime_ns, snapshot.mtime_ns))
        os.replace(replacement, source)

    def test_replaced_source_is_rejected_like_the_local_backend(self) -> None:
        payload = b"identical bytes"
        source = self.path("source.bin")
        write(source.encode(), payload)
        snapshot = hash_source(source)
        self._replace_with_identical_bytes(source, payload, snapshot)

        staging = self.backend_instance.create_staging(self.job_id, str(uuid.uuid4()))
        with self.assertRaises(SourceChangedError):
            self.backend_instance.stage_from_source(staging, source.encode(), snapshot)

        # The local backend rejects the very same change, so both backends
        # agree on observable source mutations.
        from mdma.local_target import initialize_local_target
        from mdma.targets import LocalTargetBackend

        local_root = self.path("local-target")
        os.makedirs(local_root)
        initialize_local_target(local_root)
        local = LocalTargetBackend(local_root)
        local_staging = local.create_staging(self.job_id, str(uuid.uuid4()))
        try:
            with self.assertRaises(SourceChangedError):
                local.stage_from_source(local_staging, source.encode(), snapshot)
        finally:
            local.release_staging(local_staging)

    def test_symlinked_source_is_not_followed(self) -> None:
        target = self.path("real.bin")
        write(target.encode(), b"payload bytes")
        snapshot = hash_source(target)
        link = self.path("link.bin")
        os.symlink(target, link)
        staging = self.backend_instance.create_staging(self.job_id, str(uuid.uuid4()))
        with self.assertRaises(OSError) as caught:
            self.backend_instance.stage_from_source(staging, link.encode(), snapshot)
        self.assertNotIsInstance(caught.exception, SourceChangedError)
        self.assertEqual(self.backend_instance.hash(
            os.path.relpath(staging, self.backend_instance.root)
        )[1], 0)

    def test_changed_source_is_not_reported_as_a_connection_problem(self) -> None:
        payload = b"payload bytes"
        source = self.path("source.bin")
        write(source.encode(), payload)
        snapshot = hash_source(source)
        self._replace_with_identical_bytes(source, payload, snapshot)
        staging = self.backend_instance.create_staging(self.job_id, str(uuid.uuid4()))
        try:
            self.backend_instance.stage_from_source(staging, source.encode(), snapshot)
        except SourceChangedError as exc:
            # A changed source is a definite failure, never a retryable
            # transport loss that would silently re-read different bytes.
            self.assertNotIsInstance(exc, SshConnectionError)
            self.assertIsNone(exc.errno)
            from mdma.jobs import _is_retryable

            self.assertFalse(_is_retryable(exc))
        else:  # pragma: no cover - the replaced inode must be detected
            self.fail("expected SourceChangedError")


class SshCommandIntegrationCase(SshServerCase):
    """CLI-level import, index-target, verify and eligible over real SSH."""

    def setUp(self) -> None:
        super().setUp()
        self.target_root = self.path("target-root")
        os.makedirs(self.target_root)
        self.source = self.make_source({"DCIM/100MSDCF/A.JPG": b"photo-bytes"})
        self.runtime = self.path("runtime")
        os.makedirs(self.runtime, mode=0o700)
        self.environment = {
            "HOME": self.server.home,
            "XDG_STATE_HOME": self.path("state-home"),
            "XDG_RUNTIME_DIR": self.runtime,
        }
        self.alias = self.server.write_client_config("mdma-remote")
        self.ssh_wrapper_dir = self.path("bin")
        os.makedirs(self.ssh_wrapper_dir)
        wrapper = os.path.join(self.ssh_wrapper_dir, "ssh")
        write(
            wrapper.encode(),
            (
                "#!/bin/sh\n"
                f"exec {SSH_EXECUTABLE} -F {self.server.home}/.ssh/config \"$@\"\n"
            ).encode(),
        )
        os.chmod(wrapper, 0o755)
        self.environment["PATH"] = self.ssh_wrapper_dir + os.pathsep + os.environ["PATH"]
        self.config = self.write_config(
            "version = 1\n"
            "[profiles.remote.target]\n"
            'kind = "ssh"\n'
            f'root = "{self.target_root}"\n'
            f'host = "{self.alias}"\n'
            f'port = {self.server.port}\n'
            "\n[profiles.remote.transfer]\n"
            "timeout_seconds = 10.0\n"
        )
        self.initialize()

    def _run(self, *args: str):
        with patch.dict(os.environ, self.environment):
            return self.run_cli(*args)

    def test_import_index_verify_and_eligible_over_ssh(self) -> None:
        code, out, err = self._run(
            "import", self.source, "--profile", "remote", "--config", self.config, "--json"
        )
        self.assertEqual(err, "")
        result = json.loads(out)
        self.assertEqual(result["schema"], "mdma.import-result")
        self.assertEqual(result["status"], "completed")
        self.assertIn(code, (0, 4))
        job_id = result["job_id"]

        # The media are placed under the planned destination (the fallback
        # ``_undated`` namespace without capture-time metadata) and their
        # bytes are intact on the server.
        landed = []
        for directory, _subdirs, names in os.walk(self.target_root):
            for name in names:
                path = os.path.join(directory, name)
                with open(path, "rb") as stream:
                    if stream.read() == b"photo-bytes":
                        landed.append(os.path.relpath(path, self.target_root))
        self.assertEqual(len(landed), 1)
        self.assertFalse(landed[0].startswith(".mdma"))

        code, out, err = self._run(
            "index-target", "--profile", "remote", "--config", self.config, "--json"
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["schema"], "mdma.archive-index")

        code, out, err = self._run(
            "verify", job_id, "--profile", "remote", "--config", self.config, "--json"
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["schema"], "mdma.verify-result")

        code, out, err = self._run(
            "eligible", self.source, "--profile", "remote", "--config", self.config, "--json"
        )
        self.assertEqual(code, 0, err)
        eligibility = json.loads(out)
        self.assertEqual(eligibility["schema"], "mdma.eligibility-result")
        self.assertTrue(eligibility["whole_card_covered"])

    def test_resume_without_profile_rebuilds_the_remote_backend(self) -> None:
        code, out, _err = self._run(
            "import", self.source, "--profile", "remote", "--config", self.config, "--json"
        )
        self.assertIn(code, (0, 4))
        job_id = json.loads(out)["job_id"]
        code, out, err = self._run("resume", job_id, "--json")
        self.assertEqual(err, "")
        self.assertIn(code, (0, 4))
        self.assertEqual(json.loads(out)["status"], "completed")

    def test_doctor_and_init_target_report_the_remote_target(self) -> None:
        code, out, err = self._run(
            "doctor", "--profile", "remote", "--config", self.config, "--json"
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertTrue(payload["initialized"])
        self.assertEqual(payload["root"], self.target_root)

        code, out, err = self._run(
            "init-target", "--profile", "remote", "--config", self.config, "--json"
        )
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["initialized"])

    def test_target_selection_requires_exactly_one_source(self) -> None:
        code, _out, err = self._run("doctor")
        self.assertEqual(code, 2)
        self.assertIn("requires a target directory or --profile", err)

        code, _out, err = self._run(
            "doctor", self.target_root, "--profile", "remote", "--config", self.config
        )
        self.assertEqual(code, 2)
        self.assertIn("either a target directory or --profile", err)

    def test_import_into_uninitialized_remote_target_fails_before_transfer(self) -> None:
        fresh = self.path("uninitialized-root")
        os.makedirs(fresh)
        config = self.write_config(
            "version = 1\n"
            "[profiles.fresh.target]\n"
            'kind = "ssh"\n'
            f'root = "{fresh}"\n'
            f'host = "{self.alias}"\n'
            f'port = {self.server.port}\n'
        )
        code, _out, err = self._run(
            "import", self.source, "--profile", "fresh", "--config", config, "--json"
        )
        self.assertEqual(code, 2)
        self.assertIn("init-target", err)
        self.assertEqual(os.listdir(fresh), [])


def _stub_executable() -> str:
    return os.path.join(os.path.dirname(__file__), "ssh_stub.py")
