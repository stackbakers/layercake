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
        kind, associated = group.sidecars[b"d/DSC0001.arw.xmp"]
        self.assertEqual(kind, "compound")
        self.assertEqual(associated, b"d/DSC0001.ARW")
        self.assertEqual(group.sidecars[b"d/DSC0001.xmp"], ("plain", None))
        self.assertEqual(fallback, [])
        self.assertEqual(issues, [])

    def test_known_sidecar_without_media_goes_to_fallback(self) -> None:
        cls = classify_files({b"MISC/THM/DSC0001.SRT": None})
        groups, fallback, issues = group_media(cls, list(cls))
        self.assertEqual(groups, [])
        self.assertEqual(fallback, [b"MISC/THM/DSC0001.SRT"])
        self.assertTrue(any(i.code == "unresolved-sidecar-association" for i in issues))

    def test_plain_sidecar_does_not_cross_directories(self) -> None:
        # A same-stem media group in a subdirectory must not capture a plain
        # sidecar from the parent directory (exact parent-directory match).
        cls = classify_files({b"a/sub/IMG.ARW": "ARW", b"a/IMG.xmp": None})
        groups, fallback, issues = group_media(cls, list(cls))
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0].sidecars, {})
        self.assertEqual(fallback, [b"a/IMG.xmp"])
        self.assertTrue(any(i.code == "unresolved-sidecar-association" for i in issues))

    def test_case_variant_stems_form_separate_exact_groups(self) -> None:
        # Only the *exact* stem unites media; abc and ABC stay separate.
        cls = classify_files({b"d/abc.ARW": "ARW", b"d/ABC.JPG": "JPEG"})
        groups, fallback, _ = group_media(cls, list(cls))
        self.assertEqual(len(groups), 2)
        self.assertEqual([sorted(g.members) for g in groups], [[b"d/ABC.JPG"], [b"d/abc.ARW"]])
        self.assertEqual(fallback, [])

    def test_case_insensitive_plain_match_across_two_groups_is_ambiguous(self) -> None:
        # The plain sidecar matches both exact-stem groups; never guessed.
        cls = classify_files({b"d/abc.ARW": "ARW", b"d/ABC.JPG": "JPEG", b"d/abc.xmp": None})
        groups, fallback, issues = group_media(cls, list(cls))
        self.assertEqual(len(groups), 2)
        self.assertEqual(fallback, [b"d/abc.xmp"])
        self.assertTrue(any(i.code == "ambiguous-sidecar-association" for i in issues))

    def test_compound_sidecar_with_two_case_variants_is_ambiguous(self) -> None:
        cls = classify_files(
            {
                b"d/dsc0001.ARW": "ARW",
                b"d/DSC0001.ARW": "ARW",
                b"d/DSC0001.ARW.xmp": None,
            }
        )
        groups, fallback, issues = group_media(cls, list(cls))
        # Exact stems differ -> two groups; the compound sidecar matches both
        # case-insensitively and must not be guessed onto either.
        self.assertEqual(len(groups), 2)
        self.assertEqual(fallback, [b"d/DSC0001.ARW.xmp"])
        self.assertTrue(any(i.code == "ambiguous-sidecar-association" for i in issues))

    def test_group_keys_are_json_safe_and_deterministic(self) -> None:
        cls = classify_files({b"d/DSC0001.ARW": "ARW"})
        first, _, _ = group_media(cls, list(cls))
        second, _, _ = group_media(cls, list(cls))
        key = first[0].key
        self.assertEqual(key, second[0].key)
        self.assertTrue(key.startswith("g"))
        # Keys never embed raw path text (undecodable bytes stay out of JSON).
        self.assertTrue(key.isascii())
        self.assertEqual(first[0].label, b"d/DSC0001")

    def test_group_label_preserves_undecodable_bytes(self) -> None:
        cls = classify_files({b"d/ba\xffd.ARW": "ARW"})
        groups, _, _ = group_media(cls, list(cls))
        self.assertEqual(groups[0].label, b"d/ba\xffd")
        self.assertTrue(groups[0].key.isascii())

    def test_xml_is_not_a_sidecar(self) -> None:
        cls = classify_files({b"d/DSC0001.ARW": "ARW", b"d/DSC0001.xml": None})
        self.assertEqual(cls[b"d/DSC0001.xml"].classification, "unknown")
        groups, fallback, _ = group_media(cls, list(cls))
        self.assertEqual(groups[0].sidecars, {})
        self.assertEqual(fallback, [])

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
