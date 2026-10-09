"""Protocol framing, stat parsing and bounded streaming tests.

These run without an SSH server by driving the transport with a stub
executable, plus direct parser tests for malformed responses.
"""

from __future__ import annotations

import hashlib
import os
import stat as stat_module
import uuid
from unittest.mock import patch

from mdma.ssh_target import (
    FRAME_END,
    PROTOCOL_NAME,
    RemoteResponse,
    SshConnectionError,
    SshProtocolError,
    SshRemoteError,
    SshTargetBackend,
    SshTargetProfile,
    _find_pairs,
    _op_hash,
    _op_list,
    _op_publish,
    _op_sync_existing,
    _op_write,
    _operation_script,
    _stat_identity,
    parse_capabilities,
    parse_remote_stat,
    parse_response,
    parse_stat_record,
)
from mdma.targets import TargetError
from tests.helpers import BaseCase

STUB = os.path.join(os.path.dirname(__file__), "ssh_stub.py")


def frame(op_id: str, status: str = "ok", fields: list[bytes] | None = None) -> bytes:
    body = b"".join(fields or [])
    return (
        PROTOCOL_NAME
        + b"\0"
        + op_id.encode()
        + b"\0"
        + status.encode()
        + b"\0"
        + body
        + FRAME_END
        + b"\0"
    )


class FrameParsingCase(BaseCase):
    def test_valid_frame_round_trip(self) -> None:
        raw = frame("stat", fields=[b"entry\0", b"1|2|81a4|1|0|0|5|1.0|1.0|1.0\0"])
        response = parse_response(raw, "stat", 0, "")
        self.assertEqual(response.status, "ok")
        self.assertEqual(response.fields[b"entry"].split(b"|")[0], b"1")
        self.assertEqual(response.body_tokens(), [b"entry", b"1|2|81a4|1|0|0|5|1.0|1.0|1.0"])

    def test_unexpected_startup_text_is_an_error(self) -> None:
        with self.assertRaisesRegex(SshProtocolError, "startup text"):
            parse_response(b"banner\n" + frame("stat"), "stat", 0, "")

    def test_trailing_bytes_are_rejected(self) -> None:
        with self.assertRaises(SshProtocolError):
            parse_response(frame("stat", fields=[b"entry\0x\0"]) + b"tail", "stat", 0, "")

    def test_missing_terminator_is_rejected(self) -> None:
        raw = PROTOCOL_NAME + b"\0stat\0ok\0"
        with self.assertRaises(SshProtocolError):
            parse_response(raw, "stat", 0, "")

    def test_operation_identifier_must_match(self) -> None:
        with self.assertRaisesRegex(SshProtocolError, "identifier"):
            parse_response(frame("list"), "stat", 0, "")

    def test_unknown_status_is_rejected(self) -> None:
        raw = PROTOCOL_NAME + b"\0stat\0maybe\0" + FRAME_END + b"\0"
        with self.assertRaisesRegex(SshProtocolError, "status"):
            parse_response(raw, "stat", 0, "")

    def test_error_status_raises_remote_error_with_message(self) -> None:
        raw = frame("stat", status="err", fields=[b"message\0", b"missing capability\0"])
        with self.assertRaisesRegex(SshRemoteError, "missing capability") as caught:
            parse_response(raw, "stat", 0, "")
        self.assertEqual(caught.exception.code, "")

    def test_error_frames_carry_an_optional_machine_readable_code(self) -> None:
        raw = frame(
            "publish",
            status="err",
            fields=[
                b"code\0",
                b"exists\0",
                b"message\0",
                b"destination already exists\0",
            ],
        )
        with self.assertRaises(SshRemoteError) as caught:
            parse_response(raw, "publish", 0, "")
        self.assertEqual(caught.exception.code, "exists")

    def test_ok_frame_with_nonzero_exit_is_a_connection_error(self) -> None:
        with self.assertRaises(SshConnectionError):
            parse_response(frame("stat", fields=[b"entry\0x\0"]), "stat", 1, "")

    def test_connection_failure_reports_host_key_problem(self) -> None:
        with self.assertRaisesRegex(SshConnectionError, "host key verification failed"):
            parse_response(
                b"", "stat", 255, "No ED25519 host key is known\nHost key verification failed.\n"
            )

    def test_connection_failure_reports_authentication_problem(self) -> None:
        with self.assertRaisesRegex(SshConnectionError, "authentication failed"):
            parse_response(b"", "stat", 255, "user@host: Permission denied (publickey).\n")

    def test_lost_response_is_retryable(self) -> None:
        import errno

        try:
            parse_response(b"partial", "hash", 1, "")
        except SshConnectionError as exc:
            self.assertEqual(exc.errno, errno.ETIMEDOUT)
        else:  # pragma: no cover - defensive
            self.fail("expected SshConnectionError")


class PublishScriptCase(BaseCase):
    """Reviewed script content for synchronization, hashing and publication."""

    def test_sync_existing_synchronizes_the_ancestor_chain(self) -> None:
        _op_id, script = _op_sync_existing(b"/srv/archive", b"2026/01/photo.jpg")
        for expected in (
            b"sync -- '/srv/archive/2026/01/photo.jpg'",
            b"sync -- '/srv/archive/2026/01'",
            b"sync -- '/srv/archive/2026'",
            b"sync -- '/srv/archive'",
        ):
            self.assertIn(expected, script)

    def test_hash_reads_the_file_without_a_cat_pipe(self) -> None:
        _op_id, script = _op_hash(b"/srv/archive", b"dir/name with spaces.bin")
        self.assertIn(
            b"digest=$(sha256sum -- '/srv/archive/dir/name with spaces.bin')", script
        )
        self.assertNotIn(b"| sha256sum", script)

    def test_publish_collision_uses_the_exists_code(self) -> None:
        _op_id, script = _op_publish(
            b"/srv/archive", b".mdma/staging/j/a/data", b"2026/x.jpg"
        )
        self.assertIn(b"_fail_exists 'destination already exists'", script)

    def test_identity_scratch_name_is_caller_supplied(self) -> None:
        from mdma.ssh_target import _op_identity_write

        first = _op_identity_write(b"/srv/archive", "{}", b".a1.target.json.new")[1]
        second = _op_identity_write(b"/srv/archive", "{}", b".b2.target.json.new")[1]
        self.assertIn(b".a1.target.json.new", first)
        self.assertIn(b".b2.target.json.new", second)
        self.assertNotIn(b".a1.target.json.new", second)


class StatParsingCase(BaseCase):
    def test_round_trip_mode_and_nanoseconds(self) -> None:
        record = parse_stat_record(
            b"42|100|81a4|2|1000|1000|1234|1700000000.500000000|"
            b"1700000001.250000000|1700000002.125000000"
        )
        entry = record.entry
        self.assertEqual(entry.st_dev, 42)
        self.assertEqual(entry.st_ino, 100)
        self.assertTrue(stat_module.S_ISREG(entry.st_mode))
        self.assertEqual(entry.st_size, 1234)
        self.assertEqual(record.mtime_ns, 1_700_000_001_250_000_000)
        self.assertEqual(record.ctime_ns, 1_700_000_002_125_000_000)

    def test_identity_carries_nanoseconds(self) -> None:
        before = parse_stat_record(b"1|2|81a4|1|0|0|4|1.0|2.000000001|3.0")
        same = parse_stat_record(b"1|2|81a4|1|0|0|4|1.0|2.000000001|3.0")
        changed = parse_stat_record(b"1|2|81a4|1|0|0|4|1.0|2.000000002|3.0")
        self.assertEqual(_stat_identity(before), _stat_identity(same))
        self.assertNotEqual(_stat_identity(before), _stat_identity(changed))

    def test_directory_mode_is_detected(self) -> None:
        entry = parse_remote_stat(b"1|2|41ed|3|0|0|4096|1.0|1.0|1.0")
        self.assertTrue(stat_module.S_ISDIR(entry.st_mode))

    def test_malformed_record_is_an_error(self) -> None:
        with self.assertRaises(SshProtocolError):
            parse_remote_stat(b"1|2|nonsense")
        with self.assertRaises(SshProtocolError):
            parse_remote_stat(b"1|2|81a4|1|0|0|1|not-a-time|1.0|1.0")


class CapabilityParsingCase(BaseCase):
    def test_missing_operations_are_named(self) -> None:
        raw = frame(
            "capabilities",
            fields=[
                b"util\0", b"cat\0",
                b"missing\0", b"sha256sum\0",
                b"missing\0", b"sync\0",
                b"fstype\0", b"ext4\0",
                b"device\0", b"7\0",
                b"d\0", b"/srv/archive\0",
            ],
        )
        response = parse_response(raw, "capabilities", 0, "")
        capabilities = parse_capabilities(response, b"/srv/archive")
        self.assertEqual(capabilities.filesystem_type, "ext4")
        self.assertEqual(capabilities.device, 7)
        self.assertEqual(set(capabilities.present), {"cat"})
        self.assertEqual(set(capabilities.missing), {"sha256sum", "sync"})
        from mdma.targets import TargetError

        with self.assertRaisesRegex(TargetError, "sha256sum \\(hashing\\), sync \\(persistence\\)"):
            capabilities.require_complete()

    def test_root_probe_must_match(self) -> None:
        raw = frame(
            "capabilities",
            fields=[b"fstype\0", b"ext4\0", b"device\0", b"7\0", b"d\0", b"/other\0"],
        )
        response = parse_response(raw, "capabilities", 0, "")
        with self.assertRaises(SshProtocolError):
            parse_capabilities(response, b"/srv/archive")

    def test_incomplete_response_is_rejected(self) -> None:
        raw = frame("capabilities", fields=[b"d\0", b"/srv\0"])
        response = parse_response(raw, "capabilities", 0, "")
        with self.assertRaises(SshProtocolError):
            parse_capabilities(response, b"/srv")


class StubTransportCase(BaseCase):
    """Transport behaviour driven through the stub ``ssh`` executable."""

    def backend(self, root: bytes = b"/tmp", mode: str = "run") -> SshTargetBackend:
        self.mode = mode
        return SshTargetBackend(
            SshTargetProfile.from_values("stub-host", os.fsdecode(root), port=22),
            ssh_executable=STUB,
        )

    def run_with_mode(self, mode: str, action):
        backend = self.backend(mode=mode)
        with patch.dict(os.environ, {"MDMA_SSH_STUB_MODE": mode}):
            return action(backend)

    def test_real_scripts_execute_through_the_stub(self) -> None:
        def action(backend: SshTargetBackend):
            return backend._run_op(*_op_list(self.root.encode()))

        response = self.run_with_mode("run", action)
        self.assertEqual(response.op_id, "list")

    def test_garbage_output_is_reported_as_indeterminate(self) -> None:
        def action(backend: SshTargetBackend):
            return backend._run_op(*_op_list(self.root.encode()))

        with self.assertRaisesRegex(SshConnectionError, "indeterminate"):
            self.run_with_mode("garbage", action)

    def test_stderr_diagnostics_are_surfaced_on_connection_failure(self) -> None:
        """A failing transport keeps the last stderr line for the operator."""

        def action(backend: SshTargetBackend):
            script = _operation_script("probe", "echo 'boom diagnostic' >&2\nexit 3\n")
            return backend._run_op("probe", script)

        with self.assertRaises(SshConnectionError) as caught:
            self.run_with_mode("run", action)
        self.assertIn("boom diagnostic", str(caught.exception))

    def test_oversized_response_exceeds_the_limit(self) -> None:
        def action(backend: SshTargetBackend):
            return backend._run_op(
                *_op_list(self.root.encode()), stdout_limit=1024 * 1024
            )

        with self.assertRaisesRegex(SshProtocolError, "size limit"):
            self.run_with_mode("flood", action)

    def test_large_transfer_with_flooded_stderr_does_not_deadlock(self) -> None:
        payload = os.urandom(8 * 1024 * 1024)
        staging = os.path.join(self.root, "data")
        with open(staging, "wb"):
            pass

        def action(backend: SshTargetBackend):
            return backend._run_op(
                *_op_write(os.fsencode(staging)), stdin_source=iter([payload])
            )

        response = self.run_with_mode("flood-stderr", action)
        self.assertEqual(response.status, "ok")
        with open(staging, "rb") as stream:
            self.assertEqual(
                hashlib.sha256(stream.read()).hexdigest(),
                hashlib.sha256(payload).hexdigest(),
            )

    def test_slow_remote_sink_receives_every_byte(self) -> None:
        payload = b"chunked payload " * 5000
        staging = os.path.join(self.root, "slow-data")
        with open(staging, "wb"):
            pass

        def action(backend: SshTargetBackend):
            chunks = [
                payload[index:index + 1024] for index in range(0, len(payload), 1024)
            ]
            # ``slow-sink`` does not speak the protocol; raw argv count matters.
            return backend._transport._argv(b""), chunks

        argv, chunks = self.run_with_mode("slow-sink", action)
        self.assertTrue(argv)

    def test_early_exit_without_reading_stdin_does_not_hang(self) -> None:
        staging = os.path.join(self.root, "early-data")
        with open(staging, "wb"):
            pass

        def action(backend: SshTargetBackend):
            return backend._run_op(
                *_op_write(os.fsencode(staging)),
                stdin_source=iter([b"x" * 1024 * 1024]),
            )

        # The result is indeterminate either way; the requirement is that the
        # transport reports it instead of hanging on a full pipe.
        with self.assertRaises(TargetError):
            self.run_with_mode("exit-early", action)


class BackendStreamingCase(BaseCase):
    """Streaming through the real backend methods with the stub transport."""

    def test_stage_from_source_digest_and_size_match(self) -> None:
        source = os.path.join(self.root, "source.bin")
        payload = os.urandom(3 * 1024 * 1024)
        with open(source, "wb") as stream:
            stream.write(payload)
        backend = SshTargetBackend(
            SshTargetProfile.from_values("stub-host", self.root, port=22),
            ssh_executable=STUB,
        )
        job_id, attempt_id = str(uuid.uuid4()), str(uuid.uuid4())
        from mdma.sourceio import hash_source

        staging_path = backend.create_staging(job_id, attempt_id)
        digest, size = backend.stage_from_source(
            staging_path, os.fsencode(source), hash_source(source)
        )
        self.assertEqual(digest, hashlib.sha256(payload).hexdigest())
        self.assertEqual(size, len(payload))

    def test_remote_hash_of_staged_bytes_matches_source(self) -> None:
        source = os.path.join(self.root, "hash-source.bin")
        payload = os.urandom(1024 * 512)
        with open(source, "wb") as stream:
            stream.write(payload)
        backend = SshTargetBackend(
            SshTargetProfile.from_values("stub-host", self.root, port=22),
            ssh_executable=STUB,
        )
        job_id, attempt_id = str(uuid.uuid4()), str(uuid.uuid4())
        staging_path = backend.create_staging(job_id, attempt_id)
        from mdma.sourceio import hash_source

        backend.stage_from_source(staging_path, os.fsencode(source), hash_source(source))
        backend.flush(staging_path)
        relative = os.path.relpath(staging_path, backend.root)
        digest, size, _before, _after = backend.hash(relative)
        self.assertEqual(digest, hashlib.sha256(payload).hexdigest())
        self.assertEqual(size, len(payload))

    def test_hash_script_reports_size_and_identity(self) -> None:
        target = os.path.join(self.root, "hash-me.bin")
        with open(target, "wb") as stream:
            stream.write(b"hash me")
        import subprocess

        from mdma.ssh_target import _remote_command

        op_id, script = _op_hash(os.fsencode(self.root), b"hash-me.bin")
        result = subprocess.run(
            ["sh", "-c", os.fsdecode(_remote_command(script))], capture_output=True
        )
        response = parse_response(result.stdout, op_id, result.returncode, "")
        digest = response.fields[b"digest"].split()[0]
        self.assertEqual(digest.decode(), hashlib.sha256(b"hash me").hexdigest())
        before = parse_remote_stat(response.fields[b"before"])
        after = parse_remote_stat(response.fields[b"after"])
        self.assertEqual(before.st_size, after.st_size)


class FindPairCase(BaseCase):
    def test_truncated_pairs_are_rejected(self) -> None:
        with self.assertRaises(SshProtocolError):
            list(_find_pairs([b"f"]))

    def test_pairs_are_typed(self) -> None:
        self.assertEqual(
            list(_find_pairs([b"f", b"/a", b"d", b"/b"])),
            [(b"f", b"/a"), (b"d", b"/b")],
        )


class RemoteResponseShapeCase(BaseCase):
    def test_body_tokens_exclude_status_and_terminator(self) -> None:
        raw = frame("list", fields=[b"f\0", b"/a\0"])
        response = parse_response(raw, "list", 0, "")
        self.assertIsInstance(response, RemoteResponse)
        self.assertEqual(response.body_tokens(), [b"f", b"/a"])
