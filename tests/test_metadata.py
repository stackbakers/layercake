"""ExifTool integration (task 3.1) using a stub executable.

The stub verifies the integration and parsing layer only. It is never
presented as camera acceptance; real-camera fixtures are covered by
fixtures/README.md policy.
"""

from __future__ import annotations

import json
import os
import stat

from mdma.metadata import BatchError, find_exiftool, hash_file, probe_files
from tests.helpers import BaseCase, write

STUB = r'''#!/usr/bin/env python3
import json, os, sys, time

args = sys.argv[1:]
mode = os.environ.get("MDMA_STUB_MODE", "ok")
if mode == "timeout":
    time.sleep(5)
    sys.exit(0)
paths = []
if "-@" in args:
    with open(args[args.index("-@") + 1], encoding="utf-8", errors="surrogateescape") as fh:
        paths = fh.read().splitlines()
if mode == "malformed":
    sys.stdout.write("{not json at all")
    sys.exit(0)
if mode == "crash":
    sys.stderr.write("stub exploded")
    sys.exit(3)
items = []
for p in paths:
    name = os.path.basename(p)
    if mode == "missing-one" and name == "skipme.ARW":
        continue
    if mode == "error-one" and name == "broken.ARW":
        items.append({"SourceFile": p, "Error": "Unknown file format"})
        continue
    item = {"SourceFile": p, "FileType": "ARW", "MIMEType": "image/x-sony-arw"}
    if name.endswith(".ARW"):
        item["DateTimeOriginal"] = "2026:10:07 14:23:51+02:00"
    items.append(item)
json.dump(items, sys.stdout, ensure_ascii=False)
'''


class StubCase(BaseCase):
    def setUp(self) -> None:
        super().setUp()
        self.bindir = self.path("bin")
        os.makedirs(self.bindir, exist_ok=True)
        stub = os.path.join(self.bindir, "exiftool")
        write(os.fsencode(stub), STUB.encode())
        os.chmod(stub, os.stat(stub).st_mode | stat.S_IEXEC)
        self.old_path = os.environ.get("PATH")
        os.environ["PATH"] = self.bindir + os.pathsep + (self.old_path or "")

    def tearDown(self) -> None:
        if self.old_path is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = self.old_path
        super().tearDown()

    def files(self) -> list[bytes]:
        a = self.path("a.ARW").encode()
        b = self.path("b.ARW").encode()
        write(a, b"a")
        write(b, b"b")
        return [a, b]

    def test_stub_found_on_path(self) -> None:
        self.assertEqual(find_exiftool(), os.path.join(self.bindir, "exiftool"))

    def test_tags_parsed_and_matched_to_files(self) -> None:
        files = self.files()
        result = probe_files("exiftool", files, batch_files=10, timeout_seconds=10)
        self.assertEqual(result[files[0]].tags["DateTimeOriginal"], "2026:10:07 14:23:51+02:00")
        self.assertEqual(result[files[1]].tags["FileType"], "ARW")

    def test_missing_result_is_a_file_error(self) -> None:
        os.environ["MDMA_STUB_MODE"] = "missing-one"
        self.path("skipme.ARW")
        files = self.files() + [self.path("skipme.ARW").encode()]
        result = probe_files("exiftool", files, batch_files=10, timeout_seconds=10)
        self.assertIn("no exiftool result", result[files[-1]].error)

    def test_per_file_error_is_recorded(self) -> None:
        os.environ["MDMA_STUB_MODE"] = "error-one"
        self.path("broken.ARW")
        files = self.files() + [self.path("broken.ARW").encode()]
        result = probe_files("exiftool", files, batch_files=10, timeout_seconds=10)
        self.assertIn("Unknown file format", result[files[-1]].error)
        self.assertEqual(result[files[0]].tags["FileType"], "ARW")

    def test_malformed_output_raises_batch_error(self) -> None:
        os.environ["MDMA_STUB_MODE"] = "malformed"
        with self.assertRaises(BatchError):
            probe_files("exiftool", self.files(), batch_files=10, timeout_seconds=10)

    def test_timeout_kills_batch(self) -> None:
        os.environ["MDMA_STUB_MODE"] = "timeout"
        with self.assertRaises(BatchError):
            probe_files("exiftool", self.files(), batch_files=10, timeout_seconds=0.5)

    def test_batches_are_bounded(self) -> None:
        calls = []
        real_run = probe_files

        import mdma.metadata as meta

        original = meta._probe_batch

        def counting(exiftool, batch, timeout):
            calls.append(len(batch))
            return original(exiftool, batch, timeout)

        with __import__("unittest").mock.patch.object(meta, "_probe_batch", counting):
            real_run("exiftool", self.files() * 5, batch_files=2, timeout_seconds=10)
        self.assertEqual(calls, [2, 2, 2, 2, 2])

    def test_hash_file(self) -> None:
        p = self.path("h.bin").encode()
        write(p, b"hello")
        self.assertEqual(
            hash_file(p),
            "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824",
        )
