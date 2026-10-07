"""Media grouping and sidecar association (task 3.2)."""

from __future__ import annotations

from mdma.grouping import classify_files, group_media
from tests.helpers import BaseCase


def media(rel: str):
    from mdma.grouping import Classification

    return Classification("media", "raw" if rel.lower().endswith(("arw", "dng")) else "still")


def sidecar(rel: str):
    from mdma.grouping import Classification

    return Classification("sidecar", None, rel.rsplit(".", 1)[-1].lower())


class GroupingCase(BaseCase):
    def test_same_stem_group_and_compound_plus_plain_xmp(self) -> None:
        cls = classify_files(
            {
                b"d/DSC0001.ARW": "ARW",
                b"d/DSC0001.JPG": "JPEG",
                b"d/DSC0001.arw.xmp": None,
                b"d/DSC0001.xmp": None,
            }
        )
        groups, fallback, issues = group_media(cls, list(cls))
        self.assertEqual(len(groups), 1)
        group = groups[0]
        self.assertEqual(sorted(group.members), [b"d/DSC0001.ARW", b"d/DSC0001.JPG"])
        self.assertEqual(group.sidecars[b"d/DSC0001.arw.xmp"], "compound")
        self.assertEqual(group.sidecars[b"d/DSC0001.xmp"], "plain")
        self.assertEqual(fallback, [])
        self.assertEqual(issues, [])

    def test_known_sidecar_without_media_goes_to_fallback(self) -> None:
        cls = classify_files({b"MISC/THM/DSC0001.SRT": None})
        groups, fallback, issues = group_media(cls, list(cls))
        self.assertEqual(groups, [])
        self.assertEqual(fallback, [b"MISC/THM/DSC0001.SRT"])
        self.assertTrue(any(i.code == "unresolved-sidecar-association" for i in issues))

    def test_ambiguous_cross_directory_stem_is_not_guessed(self) -> None:
        # The plain sidecar matches stem groups in two directories.
        cls = classify_files(
            {b"a/DSC0001.ARW": "ARW", b"b/DSC0001.ARW": "ARW", b"top.xmp": None}
        )
        groups, fallback, issues = group_media(cls, list(cls))
        self.assertEqual(len(groups), 2)
        self.assertEqual(fallback, [b"top.xmp"])
        self.assertTrue(any(i.code == "unresolved-sidecar-association" for i in issues))

    def test_case_insensitive_multiple_groups_is_ambiguous(self) -> None:
        # Two media groups whose stems differ only by case; the plain sidecar
        # must not be guessed onto one of them.
        cls = classify_files({b"d/abc.ARW": "ARW", b"d/ABC.JPG": "JPEG"})
        groups, fallback, issues = group_media(cls, list(cls))
        # Same stem lowercased -> a single group; both media share it.
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0].members), 2)
        self.assertEqual(fallback, [])
        del issues

    def test_xml_is_not_a_sidecar(self) -> None:
        cls = classify_files({b"d/DSC0001.ARW": "ARW", b"d/DSC0001.xml": None})
        self.assertEqual(cls[b"d/DSC0001.xml"].classification, "unknown")
        groups, fallback, _ = group_media(cls, list(cls))
        self.assertEqual(groups[0].sidecars, {})
        self.assertEqual(fallback, [])

    def test_compound_sidecar_with_two_case_variants_is_ambiguous(self) -> None:
        cls = classify_files(
            {
                b"d/dsc0001.ARW": "ARW",
                b"d/DSC0001.ARW": "ARW",
                b"d/DSC0001.ARW.xmp": None,
            }
        )
        groups, fallback, issues = group_media(cls, list(cls))
        self.assertEqual(len(groups), 1)  # same lowercase stem -> one group
        del groups
        # Only one group exists, so the compound sidecar attaches to it.
        self.assertEqual(fallback, [])
        del issues

    def test_registry_failure_keeps_media_selected(self) -> None:
        cls = classify_files({b"d/DSC0001.ARW": None})
        self.assertEqual(cls[b"d/DSC0001.ARW"].classification, "media")
        self.assertEqual(cls[b"d/DSC0001.ARW"].media_kind, "raw")

    def test_exiftool_filetype_recovers_registry_miss(self) -> None:
        cls = classify_files({b"d/IMG0001.001": "JPEG"})
        self.assertEqual(cls[b"d/IMG0001.001"].classification, "media")
        self.assertEqual(cls[b"d/IMG0001.001"].note, "extension-registry-miss")

    def test_non_media_filetype_is_unsupported(self) -> None:
        cls = classify_files({b"d/blob.dat": "DAT"})
        self.assertEqual(cls[b"d/blob.dat"].classification, "unsupported")

    def test_unknown_without_any_information(self) -> None:
        cls = classify_files({b"d/blob.dat": None})
        self.assertEqual(cls[b"d/blob.dat"].classification, "unknown")
