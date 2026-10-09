"""NFS mount parsing, export validation and profile binding (no privileges needed)."""

from __future__ import annotations

import unittest

from mdma.nfs_target import (
    NfsMountBinding,
    NfsTargetProfile,
    find_mount,
    parse_mountinfo,
    unescape_mount_field,
)
from mdma.targets import TargetError

MOUNTINFO = b"\n".join(
    [
        b"36 28 0:31 / / rw,relatime shared:1 - overlay overlay rw,lowerdir=/x",
        b"110 36 0:52 / /mnt rw,relatime shared:1 - ext4 /dev/sda1 rw",
        b"200 36 0:64 / /mnt/archive rw,relatime - nfs4 nfs-server:/srv/archive rw,addr=10.0.0.5",
        b"210 36 0:65 / /mnt/space\\040archive rw,relatime - nfs nfs2:/srv/a\\040b rw",
        b"220 36 0:66 /sub /mnt/archive/sub rw,relatime - nfs4 nfs-server:/srv/archive rw",
        b"230 36 0:67 / /mnt/soft rw,relatime - nfs4 nfs-server:/srv/soft rw,soft",
        b"240 36 0:68 / /mnt/softerr ro,relatime - nfs nfs-server:/srv/softerr ro,softerr",
    ]
)


class UnescapeCase(unittest.TestCase):
    def test_decodes_documented_escapes(self) -> None:
        self.assertEqual(unescape_mount_field(b"a\\040b"), b"a b")
        self.assertEqual(unescape_mount_field(b"a\\011b"), b"a\tb")
        self.assertEqual(unescape_mount_field(b"a\\012b"), b"a\nb")
        self.assertEqual(unescape_mount_field(b"a\\134b"), b"a\\b")

    def test_leaves_other_backslashes_verbatim(self) -> None:
        self.assertEqual(unescape_mount_field(b"a\\b"), b"a\\b")
        self.assertEqual(unescape_mount_field(b"a\\08"), b"a\\08")


class MountParseCase(unittest.TestCase):
    def setUp(self) -> None:
        self.records = parse_mountinfo(MOUNTINFO)

    def test_parses_all_records(self) -> None:
        self.assertEqual(len(self.records), 7)
        nfs = next(record for record in self.records if record.mount_id == 200)
        self.assertEqual(nfs.filesystem_type, "nfs4")
        self.assertEqual(nfs.source, b"nfs-server:/srv/archive")
        self.assertEqual(nfs.mount_point, b"/mnt/archive")
        self.assertIn("relatime", nfs.mount_options)
        self.assertIn("addr=10.0.0.5", nfs.super_options)

    def test_decodes_escaped_mount_names(self) -> None:
        escaped = next(record for record in self.records if record.mount_id == 210)
        self.assertEqual(escaped.mount_point, b"/mnt/space archive")
        self.assertEqual(escaped.source, b"nfs2:/srv/a b")

    def test_malformed_line_is_an_error(self) -> None:
        with self.assertRaises(TargetError):
            parse_mountinfo(b"1 2 3:4 / /mnt rw\n")

    def test_find_mount_prefers_the_most_specific_match(self) -> None:
        top = find_mount(self.records, b"/mnt/archive/file.bin")
        self.assertIsNotNone(top)
        self.assertEqual(top.mount_id, 200)
        nested = find_mount(self.records, b"/mnt/archive/sub/file.bin")
        self.assertEqual(nested.mount_id, 220)

    def test_find_mount_returns_none_outside_every_mount(self) -> None:
        self.assertIsNone(find_mount(self.records, b"/no/such/path"))


STACKED = b"\n".join(
    [
        b"36 28 0:31 / / rw,relatime shared:1 - overlay overlay rw,lowerdir=/x",
        b"110 36 0:52 / /mnt rw,relatime shared:1 - ext4 /dev/sda1 rw",
        b"200 36 0:64 / /mnt/archive rw,relatime - nfs4 nfs-server:/srv/archive rw",
        # The same path mounted over again: the older entry is hidden and must
        # never be selected over the actually visible one.
        b"300 36 0:70 / /mnt/archive rw,relatime - nfs4 old-server:/srv/hidden rw",
        b"301 36 0:71 / /mnt/archive rw,relatime - nfs4 nfs-server:/srv/visible rw",
    ]
)


class StackedMountCase(unittest.TestCase):
    """An over-mounted path must resolve to the visible, newest mount."""

    def records(self) -> list:
        return parse_mountinfo(STACKED)

    def test_the_visible_mount_wins_over_the_hidden_entry(self) -> None:
        chosen = find_mount(self.records(), b"/mnt/archive/photo.bin")
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen.mount_id, 301)
        self.assertEqual(chosen.source, b"nfs-server:/srv/visible")

    def test_hidden_and_older_entries_are_never_selected(self) -> None:
        chosen = find_mount(self.records(), b"/mnt/archive")
        self.assertEqual(chosen.mount_id, 301)
        self.assertNotEqual(chosen.mount_id, 200)
        self.assertNotEqual(chosen.mount_id, 300)

    def test_the_visible_mount_validates_against_its_own_export(self) -> None:
        record = find_mount(self.records(), b"/mnt/archive/photo.bin")
        NfsMountBinding(
            record=record, expected_export="nfs-server:/srv/visible"
        ).require_supported()
        with self.assertRaisesRegex(TargetError, "does not match"):
            NfsMountBinding(
                record=record, expected_export="old-server:/srv/hidden"
            ).require_supported()


class BindingCase(unittest.TestCase):
    def setUp(self) -> None:
        self.records = parse_mountinfo(MOUNTINFO)

    def binding(self, mount_id: int, export: str) -> NfsMountBinding:
        record = next(record for record in self.records if record.mount_id == mount_id)
        return NfsMountBinding(record=record, expected_export=export)

    def test_valid_nfs_mount_passes(self) -> None:
        self.binding(200, "nfs-server:/srv/archive").require_supported()

    def test_wrong_filesystem_type_is_rejected(self) -> None:
        with self.assertRaisesRegex(TargetError, "not an NFS mount"):
            self.binding(110, "nfs-server:/srv/archive").require_supported()

    def test_wrong_export_is_rejected(self) -> None:
        with self.assertRaisesRegex(TargetError, "does not match"):
            self.binding(200, "nfs-server:/other").require_supported()

    def test_soft_mount_is_rejected(self) -> None:
        with self.assertRaisesRegex(TargetError, "soft"):
            self.binding(230, "nfs-server:/srv/soft").require_supported()

    def test_softerr_mount_is_rejected(self) -> None:
        with self.assertRaisesRegex(TargetError, "softerr"):
            self.binding(240, "nfs-server:/srv/softerr").require_supported()


class ProfileCase(unittest.TestCase):
    def test_relative_root_is_normalized(self) -> None:
        profile = NfsTargetProfile.from_values(
            "/mnt/archive",
            "srv:/export",
            "/srv/archive",
            "archive-host",
            relative_root="photos/2026",
        )
        self.assertEqual(profile.relative_root, b"photos/2026")
        self.assertEqual(profile.client_root(), b"/mnt/archive/photos/2026")
        self.assertEqual(profile.server_path(), b"/srv/archive/photos/2026")
        self.assertEqual(
            profile.client_path(b".mdma/staging"), b"/mnt/archive/photos/2026/.mdma/staging"
        )

    def test_relative_root_rejects_traversal(self) -> None:
        with self.assertRaisesRegex(TargetError, "relative_root"):
            NfsTargetProfile.from_values(
                "/mnt/archive", "srv:/export", "/srv/archive", "h", relative_root="../x"
            )

    def test_absolute_and_export_requirements(self) -> None:
        with self.assertRaisesRegex(TargetError, "absolute client path"):
            NfsTargetProfile.from_values("relative", "srv:/export", "/srv/archive", "h")
        with self.assertRaisesRegex(TargetError, "host:/path"):
            NfsTargetProfile.from_values("/mnt/a", "no-colon", "/srv/a", "h")
        with self.assertRaisesRegex(TargetError, "absolute server path"):
            NfsTargetProfile.from_values("/mnt/a", "srv:/export", "relative", "h")


if __name__ == "__main__":
    unittest.main()
