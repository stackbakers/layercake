"""Plan model round trips with lossless byte paths (task 2.2)."""

from __future__ import annotations

from mdma.models import (
    Group,
    ImportPlan,
    InventoryEntry,
    Mapping,
    decode_path,
    encode_path,
)
from tests.helpers import BaseCase

CASES = {
    "unicode": "DCIM/100MSDCF/DSC01234-ünïcodé.ARW",
    "newline": "weird/name\nwith newline.ARW",
    "multiple_dots": "shoot.v2.DNG",
    "spaces_quotes": "my \"photo\" #1 (2026).JPG",
}


class PathEncodingCase(BaseCase):
    def test_encode_decode_round_trip(self) -> None:
        for label, name in CASES.items():
            raw = name.encode("utf-8")
            self.assertEqual(decode_path(encode_path(raw)), raw, label)

    def test_undecodable_bytes_round_trip(self) -> None:
        raw = b"bad\xff\xfename.ARW"
        self.assertEqual(decode_path(encode_path(raw)), raw)

    def test_display_form_is_terminal_safe(self) -> None:
        display = encode_path(b"a\nb\x01c")["display"]
        self.assertNotIn("\n", display)
        self.assertIn("\\x0a", display)
        self.assertIn("\\x01", display)

    def test_plan_json_round_trip_full(self) -> None:
        plan = ImportPlan(
            effective_configuration={"profile": "test"},
            source=_source(),
            entries=[
                InventoryEntry(
                    rel_path=b"shoot.v2.DNG\n",
                    classification="media",
                    media_kind="raw",
                    size=3,
                    mtime_ns=1,
                    mode=0o644,
                )
            ],
            mappings=[
                Mapping(
                    source_rel=b"bad\xff.ARW",
                    dest_rel="ünïcoded.jpg".encode(),
                    group_key="g",
                    role="media",
                    status="planned",
                    warnings=["w"],
                )
            ],
        )
        revived = ImportPlan.from_json(plan.to_json())
        self.assertEqual(revived.entries[0].rel_path, b"shoot.v2.DNG\n")
        self.assertEqual(revived.mappings[0].source_rel, b"bad\xff.ARW")
        self.assertEqual(revived.mappings[0].dest_rel, "ünïcoded.jpg".encode())
        self.assertEqual(revived.to_json(), plan.to_json())

    def test_unknown_schema_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            ImportPlan.from_json({"schema": "other", "version": 1})

    def test_group_json_stays_valid_utf8_for_undecodable_labels(self) -> None:
        """Regression: group identifiers must never leak raw path bytes as
        lone surrogates into the JSON text."""
        group = Group(key="g0123456789abcdef", label=b"d/ba\xffd")
        group.members = [b"d/ba\xffd.ARW"]
        group.sidecars = {b"d/ba\xffd.ARW.xmp": ("compound", b"d/ba\xffd.ARW")}
        payload = group.to_json()
        import json

        text = json.dumps(payload, ensure_ascii=False)
        text.encode("utf-8")  # must not raise
        revived = Group.from_json(json.loads(text))
        self.assertEqual(revived.label, b"d/ba\xffd")
        self.assertEqual(revived.sidecars[b"d/ba\xffd.ARW.xmp"], ("compound", b"d/ba\xffd.ARW"))


def _source():
    from mdma.models import SourceDescriptor

    return SourceDescriptor(
        root=b"/src",
        identity_method="root-path",
        filesystem_uuid=None,
        source_key="abc",
    )
