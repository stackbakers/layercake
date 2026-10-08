"""Template expansion, path safety and collision allocation (task 3.4)."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime

from mdma.naming import (
    DEFAULT_TEMPLATE,
    TemplateError,
    allocate_suffix,
    compile_template,
    ext_of,
    group_hash,
    render_template,
    safe_relative_path,
    split_body_ext,
    stem_of,
)


class TemplateCase(unittest.TestCase):
    TAKEN = datetime(2026, 10, 7, 14, 23, 51, tzinfo=UTC)


class TestSpecExample(TemplateCase):
    def test_sony_filename_default_template(self) -> None:
        tokens = compile_template(DEFAULT_TEMPLATE)
        out = render_template(tokens, self.TAKEN, "DSC01234", "arw", "key", None)
        self.assertEqual(out, "2026/10/07/2026-10-07T14-23-51_DSC01234.arw")

    def test_original_stem_removes_only_final_extension(self) -> None:
        self.assertEqual(stem_of("shoot.v2.DNG"), "shoot.v2")
        self.assertEqual(ext_of("shoot.v2.DNG"), "dng")
        self.assertEqual(ext_of("DSC01234.ARW"), "arw")
        self.assertEqual(ext_of("noext"), "")
        self.assertEqual(stem_of(".hidden"), ".hidden")


class TestGrammar(TemplateCase):
    def test_unknown_field_rejected(self) -> None:
        with self.assertRaises(TemplateError):
            compile_template("{evil}/{original_stem}.{ext}")

    def test_attribute_access_rejected(self) -> None:
        with self.assertRaises(TemplateError):
            compile_template("{taken.__class__}")

    def test_format_only_on_taken(self) -> None:
        with self.assertRaises(TemplateError):
            compile_template("{original_stem:%Y}")

    def test_locale_dependent_directives_rejected(self) -> None:
        with self.assertRaises(TemplateError):
            compile_template("{taken:%B}")

    def test_unbalanced_braces_rejected(self) -> None:
        with self.assertRaises(TemplateError):
            compile_template("{taken/%Y")


class TestPathSafety(TemplateCase):
    def test_traversal_rejected(self) -> None:
        with self.assertRaises(ValueError):
            safe_relative_path("2026/../../etc/passwd")

    def test_absolute_rejected(self) -> None:
        with self.assertRaises(ValueError):
            safe_relative_path("/etc/passwd")

    def test_empty_component_rejected(self) -> None:
        with self.assertRaises(ValueError):
            safe_relative_path("a//b")

    def test_names_with_metacharacters_stay_data(self) -> None:
        raw = safe_relative_path('dir/my "photo" #1 $(rm -rf).jpg;`x`')
        self.assertEqual(raw.decode(), 'dir/my "photo" #1 $(rm -rf).jpg;`x`')


class TestCollision(TemplateCase):
    def test_group_hash_is_canonical_and_ordered(self) -> None:
        members = [b"a/x.ARW", b"b/y.ARW"]
        hashes = {b"a/x.ARW": "11" * 32, b"b/y.ARW": "22" * 32}
        h1 = group_hash(members, hashes)
        h2 = group_hash(list(reversed(members)), hashes)
        self.assertEqual(h1, h2)
        h3 = group_hash(members, {b"a/x.ARW": "33" * 32, b"b/y.ARW": "22" * 32})
        self.assertNotEqual(h1, h3)

    def test_first_free_base_unsuffixed_then_12_char_suffix(self) -> None:
        ghash = "abcdef0123456789" * 4
        body, suffixed = allocate_suffix(b"2026/x", b".arw", set(), set(), ghash)
        self.assertEqual(body, b"2026/x")
        self.assertFalse(suffixed)
        body, suffixed = allocate_suffix(
            b"2026/x", b".arw", {b"2026/x"}, set(), ghash
        )
        self.assertEqual(body, b"2026/x_abcdef012345")
        self.assertTrue(suffixed)

    def test_suffix_extends_through_digest(self) -> None:
        ghash = "ab" * 32
        taken = {b"x"} | {b"x_" + ghash[:n].encode() for n in range(12, 65)}
        with self.assertRaises(ValueError):
            allocate_suffix(b"x", b".arw", set(), taken, ghash)

    def test_split_body_ext_uses_final_extension(self) -> None:
        self.assertEqual(split_body_ext(b"2026/10/a.b.arw"), (b"2026/10/a.b", b".arw"))
        self.assertEqual(split_body_ext(b"noext"), (b"noext", b""))
        # Hidden files keep their stem; a leading dot alone is no extension.
        self.assertEqual(split_body_ext(b"d/.IMG.ARW"), (b"d/.IMG", b".ARW"))
        self.assertEqual(split_body_ext(b".hidden"), (b".hidden", b""))
