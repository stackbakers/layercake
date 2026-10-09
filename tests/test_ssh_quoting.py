"""Shell-quoting and remote-script review tests.

These tests need no SSH server: the reviewed scripts are executed by the real
``sh``, ``bash`` and ``zsh`` on this machine, exactly as the remote login
shell would execute them. They verify that quoting keeps hostile path values
as data and that ``--``-guarded operands never become options.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import unittest

from mdma.ssh_target import (
    _find_pairs,
    _op_flush,
    _op_hash,
    _op_identity_write,
    _op_list,
    _op_mkdirs,
    _op_publish,
    _op_stat,
    _op_write,
    _remote_command,
    parse_remote_stat,
    parse_response,
    posix_quote,
)
from mdma.targets import TargetError
from tests.helpers import BaseCase

HAVE_BASH = shutil.which("bash") is not None
HAVE_ZSH = shutil.which("zsh") is not None

HOSTILE_NAMES = (
    b"plain.jpg",
    b"with space.jpg",
    b"quote'and\"dquote.jpg",
    b"newline\nin name.jpg",
    b"leading-dash.jpg",
    b"-rf.jpg",
    b"--help.jpg",
    b"dollar$sign.jpg",
    b"$(touch PWNED).jpg",
    b"`touch PWNED2`.jpg",
    b"semi;colon&amp.jpg",
    b"back\\slash.jpg",
    b"tab\tname.jpg",
    b"*glob?[a].jpg",
)

#: Names outside UTF-8; some filesystems reject them, so their use is probed.
BYTE_NAMES = (b"\xff\xfe-bytes.jpg",)


def byte_names_supported(directory: bytes) -> bool:
    probe = os.path.join(directory, b".probe-\xff")
    try:
        with open(probe, "wb"):
            pass
        os.unlink(probe)
        return True
    except OSError:
        return False


def run_script(script: bytes) -> subprocess.CompletedProcess:
    """Execute one reviewed script through a real ``sh``."""
    return subprocess.run(
        ["sh", "-c", os.fsdecode(_remote_command(script))],
        input=b"",
        capture_output=True,
    )


class PosixQuoteCase(BaseCase):
    def test_round_trip_through_real_sh(self) -> None:
        for value in HOSTILE_NAMES + (b"", b"''", b"a'b'c", b"no-nul-here"):
            with self.subTest(value=value):
                quoted = posix_quote(value)
                result = subprocess.run(
                    ["sh", "-c", b"printf %s " + quoted],
                    capture_output=True,
                )
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stdout, value)

    def test_round_trip_through_bash_and_zsh_login_shells(self) -> None:
        shells = [shell for shell, present in (("bash", HAVE_BASH), ("zsh", HAVE_ZSH)) if present]
        self.assertTrue(shells, "no bash or zsh available")
        for shell in shells:
            for value in HOSTILE_NAMES:
                with self.subTest(shell=shell, value=value):
                    script = b"printf %s " + posix_quote(value)
                    result = subprocess.run(
                        [shell, "-c", _remote_command(script).decode("utf-8", "surrogateescape")],
                        capture_output=True,
                    )
                    self.assertEqual(result.returncode, 0)
                    self.assertEqual(result.stdout, value)

    def test_nul_bytes_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            posix_quote(b"a\x00b")


class ReviewedScriptCase(BaseCase):
    """Execute the real operation scripts against hostile local paths."""

    def setUp(self) -> None:
        super().setUp()
        self.root = os.fsencode(self.root)
        self.names = HOSTILE_NAMES + (
            BYTE_NAMES if byte_names_supported(self.root) else ()
        )

    def _script(self, op: tuple[str, bytes]):
        op_id, script = op
        result = subprocess.run(
            ["sh", "-c", os.fsdecode(_remote_command(script))],
            input=b"",
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return op_id, parse_response(result.stdout, op_id, result.returncode, "")

    def test_hostile_names_are_listed_and_stat_ed_losslessly(self) -> None:
        digest_dir = os.path.join(self.root, b"files")
        os.makedirs(digest_dir)
        for name in self.names:
            with open(os.path.join(digest_dir, name), "wb") as stream:
                stream.write(b"payload:" + name)
        op_id, response = self._script(_op_list(digest_dir))
        names = sorted(
            path.rsplit(b"/", 1)[-1]
            for _type, path in _find_pairs(response.body_tokens())
        )
        self.assertEqual(names, sorted(self.names))
        for name in self.names:
            with self.subTest(name=name):
                op_id, response = self._script(_op_stat(os.path.join(digest_dir, name)))
                entry = parse_remote_stat(response.fields[b"entry"])
                self.assertEqual(entry.st_size, len(b"payload:" + name))

    def test_command_substitution_text_is_never_executed(self) -> None:
        digest_dir = os.path.join(self.root, b"files")
        os.makedirs(digest_dir)
        for name in self.names:
            with open(os.path.join(digest_dir, name), "wb") as stream:
                stream.write(b"data")
        self._script(_op_list(digest_dir))
        self.assertFalse(os.path.exists(os.path.join(self.root, b"PWNED")))
        self.assertFalse(os.path.exists(os.path.join(self.root, b"PWNED2")))

    def test_leading_dash_names_are_treated_as_operands(self) -> None:
        digest_dir = os.path.join(self.root, b"files")
        os.makedirs(digest_dir)
        tricky = os.path.join(digest_dir, b"--help")
        with open(tricky, "wb") as stream:
            stream.write(b"not an option")
        op_id, response = self._script(_op_stat(tricky))
        size = parse_remote_stat(response.fields[b"entry"]).st_size
        self.assertEqual(size, len(b"not an option"))

    def test_write_flush_hash_and_publish_hostile_destination(self) -> None:
        os.makedirs(os.path.join(self.root, b".mdma/staging/job/attempt"))
        staging = os.path.join(self.root, b".mdma/staging/job/attempt/data")
        with open(staging, "wb") as stream:
            stream.write(b"")
        payload = b"line one\nline $(touch PWNED)\nline three\n"
        op_id, script = _op_write(staging)
        result = subprocess.run(
            ["sh", "-c", os.fsdecode(_remote_command(script))],
            input=payload,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        parse_response(result.stdout, op_id, result.returncode, "")
        self._script(_op_flush(self.root, b".mdma/staging/job/attempt/data"))
        op_id, response = self._script(_op_hash(self.root, b".mdma/staging/job/attempt/data"))
        self.assertEqual(response.fields[b"digest"].split()[0].decode(), _sha256(payload))
        hostile_destination = b"weird 'dir\nname/$weird.jpg"
        self._script(_op_publish(self.root, b".mdma/staging/job/attempt/data", hostile_destination))
        published = os.path.join(self.root, *hostile_destination.split(b"/"))
        with open(published, "rb") as stream:
            self.assertEqual(stream.read(), payload)
        self.assertFalse(os.path.exists(os.path.join(self.root, b"PWNED")))

    def test_mkdirs_creates_and_validates_real_directories(self) -> None:
        op_id, _response = self._script(_op_mkdirs([b"a/b/c"], self.root))
        self.assertTrue(os.path.isdir(os.path.join(self.root, b"a/b/c")))
        os.symlink(os.path.join(self.root, b"a"), os.path.join(self.root, b"link"))
        op_id, script = _op_mkdirs([b"link/deeper"], self.root)
        result = subprocess.run(
            ["sh", "-c", os.fsdecode(_remote_command(script))],
            capture_output=True,
        )
        with self.assertRaises(TargetError):
            parse_response(result.stdout, op_id, result.returncode, result.stderr.decode())


#: Hostile target root components: quoting must survive inside nested contexts.
HOSTILE_ROOT_COMPONENTS = (
    "with space",
    "$(touch EXECUTED)",
    "`touch EXECUTED`",
    "quote'and'dquote",
    "semi;colon&background",
    'double"quote',
    "star*glob?[x]",
    "back\\slash",
)


class HostileRootCase(BaseCase):
    """The target *root* path is hostile, not just the leaf names."""

    def _hostile_root(self) -> tuple[bytes, bytes]:
        marker = os.path.join(self.root.encode(), b"EXECUTED")
        root = os.fsencode(self.root)
        for component in HOSTILE_ROOT_COMPONENTS:
            root = os.path.join(root, component.encode("utf-8"))
        os.makedirs(root, exist_ok=True)
        return root, marker

    def _run(self, script: bytes, cwd: bytes) -> bytes:
        result = subprocess.run(
            ["sh", "-c", os.fsdecode(_remote_command(script))],
            input=b"",
            capture_output=True,
            cwd=cwd,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_identity_write_with_hostile_root_executes_nothing(self) -> None:
        root, marker = self._hostile_root()
        os.makedirs(os.path.join(root, b".mdma"), exist_ok=True)
        identity = '{"schema":"mdma.target","version":1,"target_uuid":"x"}'
        op_id, script = _op_identity_write(
            root, identity, b".abcdef012345.target.json.new"
        )
        stdout = self._run(script, cwd=root)
        response = parse_response(stdout, op_id, 0, "")
        self.assertEqual(response.status, "ok")
        # The identity is published as data, the scratch file is removed and
        # no path content was executed as shell code.
        metadata = os.path.join(root, b".mdma")
        self.assertEqual(os.listdir(metadata), [b"target.json"])
        with open(os.path.join(metadata, b"target.json"), "rb") as stream:
            self.assertEqual(stream.read(), identity.encode())
        self.assertFalse(os.path.exists(marker))
        self.assertFalse(os.path.exists(os.path.join(root, b"EXECUTED")))

    def test_repeated_identity_write_keeps_the_first_and_leaves_no_scratch(self) -> None:
        root, marker = self._hostile_root()
        os.makedirs(os.path.join(root, b".mdma"), exist_ok=True)
        first = '{"schema":"mdma.target","version":1,"target_uuid":"first"}'
        op_id, script = _op_identity_write(root, first, b".111111111111.target.json.new")
        self._run(script, cwd=root)
        second = '{"schema":"mdma.target","version":1,"target_uuid":"second"}'
        op_id, script = _op_identity_write(root, second, b".222222222222.target.json.new")
        stdout = self._run(script, cwd=root)
        with self.assertRaisesRegex(TargetError, "already exists"):
            parse_response(stdout, op_id, 0, "")
        metadata = os.path.join(root, b".mdma")
        self.assertEqual(os.listdir(metadata), [b"target.json"])
        with open(os.path.join(metadata, b"target.json"), "rb") as stream:
            self.assertEqual(stream.read(), first.encode())
        self.assertFalse(os.path.exists(marker))

    def test_every_read_script_survives_a_hostile_root(self) -> None:
        root, marker = self._hostile_root()
        payload = b"payload bytes"
        data = os.path.join(root, b".mdma/staging/job/attempt/data")
        os.makedirs(os.path.dirname(data), exist_ok=True)
        with open(data, "wb") as stream:
            stream.write(payload)
        for op in (
            _op_list(root),
            _op_stat(data),
            _op_hash(root, b".mdma/staging/job/attempt/data"),
            _op_flush(root, b".mdma/staging/job/attempt/data"),
            _op_mkdirs([b".mdma/receipts"], root),
        ):
            op_id, script = op
            with self.subTest(op=op_id):
                stdout = self._run(script, cwd=root)
                response = parse_response(stdout, op_id, 0, "")
                self.assertEqual(response.status, "ok")
        self.assertFalse(os.path.exists(marker))

    def test_every_operation_script_is_valid_shell_with_hostile_paths(self) -> None:
        """A quoted value must never be embedded inside another quoted string."""
        from mdma.ssh_target import (
            _op_capabilities,
            _op_cleanup,
            _op_create_staging,
            _op_init_probe,
            _op_publish,
            _op_read_identity,
            _op_read_receipt,
            _op_receipts,
            _op_sync_existing,
            _op_write_marker,
        )

        root = os.path.join(
            self.root.encode(), b"space $(touch EXECUTED) 'quote'", b"star*glob?"
        )
        leaf = b"leaf space $(touch EXECUTED2) 'q'"
        relative = b".mdma/staging/" + leaf + b"/attempt/data"
        staging_abs = os.path.join(root, relative)
        operations = (
            _op_capabilities(root),
            _op_stat(os.path.join(root, leaf)),
            _op_list(root),
            _op_receipts(root),
            _op_read_receipt(os.path.join(root, relative)),
            _op_read_identity(root),
            _op_mkdirs([relative, b".mdma/receipts"], root),
            _op_create_staging(
                root,
                b".mdma/staging/" + leaf,
                b".mdma/staging/" + leaf + b"/attempt",
                '{"schema": "mdma.staging-owner"}',
            ),
            _op_write(staging_abs),
            _op_flush(root, relative),
            _op_sync_existing(root, relative),
            _op_hash(root, relative),
            _op_publish(root, relative, b"2026/" + leaf + b".jpg"),
            _op_write_marker(os.path.dirname(staging_abs), '{"schema": "x"}'),
            _op_cleanup(
                os.path.dirname(staging_abs),
                os.path.join(root, b".mdma/staging/" + leaf),
                [b"data", b"owner.json"],
            ),
            _op_identity_write(
                root, '{"schema": "mdma.target"}', b".c0ffee.target.json.new"
            ),
            _op_init_probe(root, "abcdef012345"),
        )
        for op_id, script in operations:
            with self.subTest(op=op_id):
                result = subprocess.run(
                    ["sh", "-n"],
                    input=_remote_command(script),
                    capture_output=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.root.encode(), b"EXECUTED")))
        self.assertFalse(os.path.exists(os.path.join(self.root.encode(), b"EXECUTED2")))


def _sha256(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
