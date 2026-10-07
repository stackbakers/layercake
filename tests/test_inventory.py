"""Inventory traversal rules (task 2.3)."""

from __future__ import annotations

import os
import stat
from types import SimpleNamespace
from unittest import mock

from mdma.inventory import check_overlap, check_target_ancestors, scan_tree
from tests.helpers import BaseCase, write


class OverlapCase(BaseCase):
    def test_overlap_rejected(self) -> None:
        with self.assertRaises(ValueError):
            check_overlap(b"/srv/media", b"/srv/media/DCIM")
        with self.assertRaises(ValueError):
            check_overlap(b"/srv/media/DCIM", b"/srv/media")
        with self.assertRaises(ValueError):
            check_overlap(b"/srv/media", b"/srv/media/")
        check_overlap(b"/srv/media-a", b"/srv/media-b")  # siblings are fine


class TargetAncestorCase(BaseCase):
    def test_symlinked_target_is_unsafe(self) -> None:
        real = self.path("real")
        os.makedirs(real)
        link = self.path("link")
        os.symlink(real, link)
        issues = check_target_ancestors(os.fsencode(link))
        self.assertTrue(any(i.code == "unsafe-target-symlink" for i in issues))

    def test_missing_target_is_plannable(self) -> None:
        self.assertEqual(check_target_ancestors(b"/nonexistent/target-xyz"), [])


class ScanCase(BaseCase):
    def test_hidden_entries_are_inventoried(self) -> None:
        src = self.make_source({".hidden.ARW": b"x", "DCIM/a.JPG": b"y"})
        result = scan_tree(os.fsencode(src), [])
        rels = {e.rel_path for e in result.entries}
        self.assertIn(b".hidden.ARW", rels)
        self.assertIn(b"DCIM/a.JPG", rels)
        self.assertTrue(result.complete)

    def test_exclude_rules_keep_entries_visible(self) -> None:
        src = self.make_source({"a.ARW": b"x", "skip.bin": b"y"})
        result = scan_tree(os.fsencode(src), ["*.bin"])
        by_rel = {e.rel_path: e for e in result.entries}
        self.assertEqual(by_rel[b"skip.bin"].classification, "excluded")
        self.assertIn(b"skip.bin", by_rel)

    def test_symlinks_are_reported_not_followed(self) -> None:
        src = self.make_source({"a.ARW": b"x"})
        os.symlink(self.path("nowhere"), os.path.join(src, "link"))
        result = scan_tree(os.fsencode(src), [])
        by_rel = {e.rel_path: e for e in result.entries}
        self.assertEqual(by_rel[b"link"].classification, "symlink")
        self.assertTrue(any(i.code == "symlink-not-followed" for i in result.issues))

    def test_unreadable_directory_marks_inventory_incomplete(self) -> None:
        if os.geteuid() == 0:
            self.skipTest("running as root: chmod-based unreadable dir not effective")
        src = self.make_source({"a.ARW": b"x"})
        locked = os.path.join(src, "locked")
        os.makedirs(locked)
        write(os.path.join(locked.encode(), b"b.ARW"), b"y")
        os.chmod(locked, 0o000)
        try:
            result = scan_tree(os.fsencode(src), [])
        finally:
            os.chmod(locked, 0o755)
        self.assertFalse(result.complete)
        self.assertTrue(any(i.code == "unreadable-directory" for i in result.issues))

    def test_nested_mount_is_reported_not_traversed(self) -> None:
        src = self.make_source({"a.ARW": b"x"})

        real_stat = os.lstat

        # Simulate a nested mount by giving the subdirectory a foreign st_dev.
        class DevSwap:
            def __init__(self, st, dev):
                self._st = st
                self.st_dev = dev

            def __getattr__(self, name):
                return getattr(self._st, name)

        src_bytes = os.fsencode(src)
        other = os.path.join(src, "otherfs")
        os.makedirs(other)
        write(os.path.join(other.encode(), b"b.ARW"), b"y")

        with mock.patch(
            "mdma.inventory.os.lstat",
            side_effect=lambda p, *a, **k: DevSwap(real_stat(p, *a, **k), 999)
            if os.fsencode(p).endswith(b"otherfs")
            else real_stat(p, *a, **k),
        ):
            result = scan_tree(src_bytes, [])
        by_rel = {e.rel_path: e for e in result.entries}
        self.assertEqual(by_rel[b"otherfs"].classification, "mount")
        self.assertNotIn(b"otherfs/b.ARW", by_rel)
        self.assertTrue(any(i.code == "mount-boundary" for i in result.issues))

    def test_deterministic_order(self) -> None:
        src = self.make_source({f"{chr(97 + i)}.ARW": b"x" for i in range(5)})
        first = [e.rel_path for e in scan_tree(os.fsencode(src), []).entries]
        second = [e.rel_path for e in scan_tree(os.fsencode(src), []).entries]
        self.assertEqual(first, second)
        self.assertEqual(first, sorted(first))
