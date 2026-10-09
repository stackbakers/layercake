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


def _sha256(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
