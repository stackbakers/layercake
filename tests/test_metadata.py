"""ExifTool integration (task 3.1) using a stub executable.

The stub verifies the integration and parsing layer only. It is never
presented as camera acceptance; real-camera fixtures are covered by
fixtures/README.md policy.
"""

from __future__ import annotations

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
if mode == "malformed":
    sys.stdout.write("{not json at all")
    sys.exit(0)
if mode == "crash":
    sys.stderr.write("stub exploded")
    sys.exit(3)
# Paths arrive as individual arguments; only dash-prefixed entries are options.
paths = [a for a in args if not a.startswith("-")]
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
        from unittest import mock

        import mdma.metadata as meta

        calls = []
        original = meta._probe_batch

        def counting(exiftool, batch, timeout):
            calls.append(len(batch))
            return original(exiftool, batch, timeout)

        with mock.patch.object(meta, "_probe_batch", counting):
            probe_files("exiftool", self.files() * 5, batch_files=2, timeout_seconds=10)
        self.assertEqual(calls, [2, 2, 2, 2, 2])

    def test_batches_bounded_by_cumulative_path_bytes(self) -> None:
        from unittest import mock

        import mdma.metadata as meta

        calls = []

        def counting(exiftool, batch, timeout):
            calls.append(sum(len(p) for p in batch))
            return {}

        # _probe_batch is mocked, so these paths never need to exist.
        long = b"/" + b"x" * 300 + b".ARW"
        # 1000 * ~306 bytes comfortably exceeds MAX_BATCH_BYTES.
        with mock.patch.object(meta, "_probe_batch", counting):
            probe_files("exiftool", [long] * 1000, batch_files=1000, timeout_seconds=10)
        self.assertTrue(all(size <= meta.MAX_BATCH_BYTES for size in calls))
        self.assertTrue(len(calls) > 1)

    def test_newline_names_are_immutable_arguments(self) -> None:
        """Regression: filenames must never become exiftool argfile lines.

        A newline in a name used to let the following line act as a separate
        argument (option injection). With direct argv passing the name stays
        one argument and the file is read, never written.
        """
        evil = self.path("photo\n-overwrite_original.jpg.ARW").encode()
        write(evil, b"precious")
        result = probe_files("exiftool", [evil], batch_files=10, timeout_seconds=10)
        self.assertEqual(result[evil].tags["FileType"], "ARW")
        with open(evil, "rb") as fh:
            self.assertEqual(fh.read(), b"precious")

    def test_non_absolute_paths_are_refused(self) -> None:
        with self.assertRaises(ValueError):
            probe_files("exiftool", [b"relative/path.ARW"], batch_files=10, timeout_seconds=10)

    def test_hash_file(self) -> None:
        p = self.path("h.bin").encode()
        write(p, b"hello")
        self.assertEqual(
            hash_file(p),
            "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824",
        )
