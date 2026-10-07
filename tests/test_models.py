"""Plan model round trips with lossless byte paths (task 2.2)."""

from __future__ import annotations

from mdma.models import ImportPlan, InventoryEntry, Mapping, decode_path, encode_path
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
                    rel_path="shoot.v2.DNG\n".encode("utf-8"),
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
                    dest_rel="ünïcoded.jpg".encode("utf-8"),
                    group_key="g",
                    role="media",
                    status="planned",
                    warnings=["w"],
                )
            ],
        )
        revived = ImportPlan.from_json(plan.to_json())
        self.assertEqual(revived.entries[0].rel_path, "shoot.v2.DNG\n".encode())
        self.assertEqual(revived.mappings[0].source_rel, b"bad\xff.ARW")
        self.assertEqual(revived.mappings[0].dest_rel, "ünïcoded.jpg".encode())
        self.assertEqual(revived.to_json(), plan.to_json())

    def test_unknown_schema_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            ImportPlan.from_json({"schema": "other", "version": 1})


def _source():
    from mdma.models import SourceDescriptor

    return SourceDescriptor(
        root=b"/src",
        identity_method="root-path",
        filesystem_uuid=None,
        source_key="abc",
    )
