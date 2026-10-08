"""Archive indexing and import adoption of existing archive files.

Covers the archive-audit tasks 1.2, 1.3 and 1.4: index-target enumerates and
fully hashes archive content without touching it, index entries are only
candidates that must survive fresh verification, and import adopts matching
archive files through the normal receipt protocol.
"""

from __future__ import annotations

import hashlib
import json
import os
import unittest
from unittest.mock import patch

from mdma.audit import index_target
from mdma.local_target import initialize_local_target
from mdma.state import StateStore
from mdma.targets import LocalTargetBackend, TargetIntegrityError
from tests.helpers import BaseCase, write

MEDIA = b"legacy archive media bytes 0123456789"
SIDECAR = b"<xmp>legacy sidecar</xmp>"


def tree_manifest(root: str) -> dict[str, bytes]:
    """Every regular file below root as relative path -> exact bytes."""
    manifest: dict[str, bytes] = {}
    for directory, subdirs, names in os.walk(root):
        subdirs[:] = [d for d in subdirs if d != ".mdma"]
        for name in names:
            path = os.path.join(directory, name)
            rel = os.path.relpath(path, root)
            with open(path, "rb") as stream:
                manifest[rel] = stream.read()
    return manifest


class ArchiveIndexCase(BaseCase):
    def store(self) -> StateStore:
        # Same location the CLI uses via the patched XDG_STATE_HOME.
        return StateStore(os.path.join(self.root, "state-home", "mdma", "state.sqlite3"))

    def make_target(self) -> str:
        target = self.path("target")
        os.makedirs(target)
        initialize_local_target(target)
        return target

    def environment(self) -> dict[str, str]:
        runtime = self.path("runtime")
        os.makedirs(runtime, mode=0o700, exist_ok=True)
        return {
            "XDG_STATE_HOME": self.path("state-home"),
            "XDG_RUNTIME_DIR": runtime,
        }

    def index_cli(self, target: str) -> tuple[int, dict, str]:
        with patch.dict(os.environ, self.environment()):
            code, out, err = self.run_cli(
                "index-target",
                "--profile",
                "test",
                "--config",
                self.write_config(self.local_profile(target)),
                "--json",
            )
        payload = json.loads(out) if out.strip() else {}
        return code, payload, err

    def test_index_records_media_and_sidecars_without_touching_archive(self) -> None:
        target = self.make_target()
        write(os.path.join(target.encode(), b"legacy/DSC0001.ARW"), MEDIA)
        write(os.path.join(target.encode(), b"legacy/DSC0001.ARW.xmp"), SIDECAR)
        write(os.path.join(target.encode(), b"legacy/README.TXT"), b"not media")
        write(os.path.join(target.encode(), b".mdma/receipts/keep.json"), b"{}")
        before = tree_manifest(target)
        before_meta = {
            rel: os.stat(os.path.join(target, rel)) for rel in before
        }

        code, result, err = self.index_cli(target)
        self.assertEqual(err, "")
        self.assertEqual(code, 0)
        self.assertEqual(result["schema"], "mdma.archive-index")
        self.assertEqual(result["counts"]["media"], 1)
        self.assertEqual(result["counts"]["sidecar"], 1)
        self.assertEqual(result["unstable"], [])
        self.assertEqual(result["unreadable"], [])
        self.assertEqual(result["unsupported"], ["legacy/README.TXT"])
        self.assertIn("mdma", result["namespace_excluded"])

        after = tree_manifest(target)
        self.assertEqual(after, before)
        for rel, info in before_meta.items():
            current = os.stat(os.path.join(target, rel))
            self.assertEqual(
                (current.st_size, current.st_mtime_ns),
                (info.st_size, info.st_mtime_ns),
                rel,
            )

        with self.store().transaction() as connection:
            rows = connection.execute(
                "SELECT path FROM content_index ORDER BY path"
            ).fetchall()
        paths = sorted(os.fsdecode(bytes(row[0])) for row in rows)
        self.assertEqual(paths, ["legacy/DSC0001.ARW", "legacy/DSC0001.ARW.xmp"])

    def test_index_requires_initialized_target(self) -> None:
        target = self.path("uninitialized")
        os.makedirs(target)
        write(os.path.join(target.encode(), b"DSC0001.ARW"), MEDIA)
        with patch.dict(os.environ, self.environment()):
            code, out, err = self.run_cli(
                "index-target",
                "--profile",
                "test",
                "--config",
                self.write_config(self.local_profile(target)),
                "--json",
            )
        self.assertEqual(code, 2)
        self.assertIn("not initialized", err)
        self.assertFalse(os.path.exists(os.path.join(target, ".mdma")))

    def test_index_reports_unsupported_entries_without_indexing_them(self) -> None:
        target = self.make_target()
        write(os.path.join(target.encode(), b"notes.TXT"), b"plain text")
        result = index_target(self.store(), LocalTargetBackend(target))
        self.assertEqual(result["unsupported"], ["notes.TXT"])
        self.assertEqual(result["counts"]["indexed"], 0)

    def test_unstable_entry_reported_and_not_trusted(self) -> None:
        target = self.make_target()
        write(os.path.join(target.encode(), b"DSC0001.ARW"), MEDIA)

        def unstable_hash(backend, relative_path):
            # Same size, same mtime, changed bytes: exactly the failure the
            # backend reports when a file changes while it is being hashed.
            raise TargetIntegrityError("target file changed while it was being hashed")

        with patch.object(LocalTargetBackend, "hash", unstable_hash):
            result = index_target(self.store(), LocalTargetBackend(target))
        self.assertEqual(len(result["unstable"]), 1)
        self.assertIn("changed while", result["unstable"][0])
        with self.store().transaction() as connection:
            self.assertEqual(
                connection.execute("SELECT count(*) FROM content_index").fetchone()[0],
                0,
            )

    def test_index_replaces_previous_target_scope(self) -> None:
        target = self.make_target()
        backend = LocalTargetBackend(target)
        write(os.path.join(target.encode(), b"a.ARW"), b"one")
        index_target(self.store(), backend)
        os.unlink(os.path.join(target, "a.ARW"))
        write(os.path.join(target.encode(), b"b.MP4"), b"two")
        index_target(self.store(), backend)
        with self.store().transaction() as connection:
            rows = connection.execute("SELECT path FROM content_index").fetchall()
        self.assertEqual([os.fsdecode(bytes(row[0])) for row in rows], ["b.MP4"])


class ImportAdoptionCase(BaseCase):
    def store(self) -> StateStore:
        return StateStore(os.path.join(self.root, "state-home", "mdma", "state.sqlite3"))

    def environment(self) -> dict[str, str]:
        runtime = self.path("runtime")
        os.makedirs(runtime, mode=0o700, exist_ok=True)
        return {
            "XDG_STATE_HOME": self.path("state-home"),
            "XDG_RUNTIME_DIR": runtime,
        }

    def index_cli(self, target: str) -> tuple[int, dict, str]:
        with patch.dict(os.environ, self.environment()):
            code, out, err = self.run_cli(
                "index-target",
                "--profile",
                "test",
                "--config",
                self.write_config(self.local_profile(target)),
                "--json",
            )
        payload = json.loads(out) if out.strip() else {}
        return code, payload, err

    def make_target(self) -> str:
        target = self.path("target")
        os.makedirs(target)
        initialize_local_target(target)
        return target

    def config(self, target: str) -> str:
        return self.write_config(
            self.local_profile(
                target,
                extra=(
                    "[[profiles.test.time.overrides]]\n"
                    r"match = '[^/]+\.ARW'" + "\n"
                    'taken = "2026-10-07 14:23:51"\n'
                    'offset = "+02:00"\n'
                ),
            )
        )

    def import_source(self, src: str, cfg: str) -> dict:
        with patch.dict(os.environ, self.environment()):
            code, out, err = self.run_cli(
                "import", src, "--profile", "test", "--config", cfg, "--json"
            )
        self.assertEqual(err, "")
        result = json.loads(out)
        self.assertEqual(result["status"], "completed", out)
        return result

    def receipt_payloads(self, target: str) -> list[dict]:
        receipts = []
        receipt_root = os.path.join(target, ".mdma", "receipts")
        for directory, _subdirs, names in os.walk(receipt_root):
            for name in sorted(names):
                with open(os.path.join(directory, name), "rb") as stream:
                    receipts.append(json.loads(stream.read()))
        return receipts

    def test_legacy_archive_is_indexed_then_adopted_by_normal_import(self) -> None:
        target = self.make_target()
        # An existing archive written by the shell importer, keeping its
        # historical names; no capture receipt exists for it yet.
        write(os.path.join(target.encode(), b"legacy/DSC0001.ARW"), MEDIA)
        code, result, err = self.index_cli(target)
        self.assertEqual(code, 0)
        self.assertEqual(result["counts"]["media"], 1)

        src = self.make_source({"card/DSC0001.ARW": MEDIA})
        cfg = self.config(target)
        import_result = self.import_source(src, cfg)
        adopted_events = [
            event
            for event in import_result["progress_events"]
            if event["phase"] == "file-adopted"
        ]
        self.assertEqual(len(adopted_events), 1)

        # The planned fresh name was never created; the legacy name holds the
        # content, byte for byte, and a normal import receipt covers it.
        self.assertFalse(os.path.exists(os.path.join(target, "2026")))
        with open(os.path.join(target, "legacy", "DSC0001.ARW"), "rb") as stream:
            self.assertEqual(stream.read(), MEDIA)
        receipts = self.receipt_payloads(target)
        self.assertEqual(len(receipts), 1)
        member = receipts[0]["members"][0]
        self.assertEqual(member["destination_path"]["display"], "legacy/DSC0001.ARW")
        self.assertEqual(member["sha256"], hashlib.sha256(MEDIA).hexdigest())

    def test_stale_index_candidate_is_rejected_by_fresh_comparison(self) -> None:
        target = self.make_target()
        archive_file = os.path.join(target.encode(), b"legacy/DSC0001.ARW")
        write(archive_file, MEDIA)
        with patch.dict(os.environ, self.environment()):
            self.run_cli(
                "index-target",
                "--profile",
                "test",
                "--config",
                self.write_config(self.local_profile(target)),
                "--json",
            )
        # Corrupt the archive content while keeping size and mtime: the
        # index now maps the source hash to changed bytes.
        entry_before = os.stat(archive_file)
        with open(archive_file, "r+b") as stream:
            stream.seek(0)
            stream.write(b"X" * len(MEDIA))
        os.utime(archive_file, ns=(entry_before.st_atime_ns, entry_before.st_mtime_ns))

        src = self.make_source({"card/DSC0001.ARW": MEDIA})
        cfg = self.config(target)
        import_result = self.import_source(src, cfg)
        adopted = [
            event
            for event in import_result["progress_events"]
            if event["phase"] == "file-adopted"
        ]
        self.assertEqual(adopted, [])
        # The importer copied to its planned destination instead of trusting
        # the stale candidate, and the corrupt archive file is untouched.
        with open(archive_file, "rb") as stream:
            self.assertEqual(stream.read(), b"X" * len(MEDIA))
        receipts = self.receipt_payloads(target)
        destinations = [
            member["destination_path"]["display"] for member in receipts[0]["members"]
        ]
        self.assertTrue(all(not dest.startswith("legacy/") for dest in destinations))

    def test_identical_content_at_planned_path_is_preferred_over_index(self) -> None:
        target = self.make_target()
        # Content already exists at the exact planned destination; the index
        # also knows an unrelated copy under a legacy name.
        legacy = os.path.join(target.encode(), b"legacy/DSC0001.ARW")
        write(legacy, MEDIA)
        planned_dir = os.path.join(target.encode(), b"2026/10/07")
        os.makedirs(planned_dir)
        planned = os.path.join(planned_dir, b"2026-10-07T14-23-51_DSC0001.arw")
        write(planned, MEDIA)
        code, _result, _err = self.index_cli(target)
        self.assertEqual(code, 0)

        src = self.make_source({"card/DSC0001.ARW": MEDIA})
        cfg = self.config(target)
        import_result = self.import_source(src, cfg)
        adopted = [
            event
            for event in import_result["progress_events"]
            if event["phase"] == "file-adopted"
        ]
        self.assertEqual(adopted, [])
        receipts = self.receipt_payloads(target)
        self.assertEqual(
            receipts[0]["members"][0]["destination_path"]["display"],
            "2026/10/07/2026-10-07T14-23-51_DSC0001.arw",
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
