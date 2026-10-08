"""Verification against real ExifTool output (skipped when unavailable).

These tests run the actual ``exiftool`` executable against a tiny synthetic
JPEG fixture whose EXIF is written by ExifTool itself. They verify the
integration layer end-to-end; they are still NOT camera acceptance -- the
fixture is a generated 1x1 JPEG, not camera material. Camera acceptance
remains covered by the private-fixture policy in fixtures/README.md.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import unittest

from tests.helpers import BaseCase

HAVE_EXIFTOOL = shutil.which("exiftool") is not None

# A real minimal JPEG (2x2 pixels) so ExifTool can write EXIF into it.
MINIMAL_JPEG = bytes.fromhex(
    "ffd8ffe000104a46494600010100000100010000ffdb00430006040506050406060506070706080a"
    "100a0a09090a140e0f0c1017141818171416161a1d251f1a1b231c1616202c20232627292a29191f"
    "2d302d283025282928ffdb0043010707070a080a130a0a13281a161a282828282828282828282828"
    "28282828282828282828282828282828282828282828282828282828282828282828ffc0"
    "0011080002000203012200021101031101ffc4001f00000105010101010101000000000000000001"
    "02030405060708090a0bffc400b5100002010303020403050504040000017d010203000411051221"
    "31410613516107227114328191a1082342b1c11552d1f02433627282090a161718191a2526272829"
    "2a3435363738393a434445464748494a535455565758595a636465666768696a737475767778797a"
    "838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6"
    "c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffc4001f010003"
    "0101010101010101010000000000000102030405060708090a0bffc400b511000201020404030407"
    "05040400010277000102031104052131061241510761711322328108144291a1b1c109233352f015"
    "6272d10a162434e125f11718191a262728292a35363738393a434445464748494a53545556575859"
    "5a636465666768696a737475767778797a82838485868788898a92939495969798999aa2a3a4a5a6"
    "a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae2e3e4e5e6e7e8e9ea"
    "f2f3f4f5f6f7f8f9faffda000c03010002110311003f00f98a8a28a00fffd9"
)


@unittest.skipUnless(HAVE_EXIFTOOL, "exiftool is not installed")
class RealExifToolCase(BaseCase):
    def plan(self, source: str, target: str) -> dict:
        cfg = self.write_config(self.local_profile(target))
        code, out, err = self.run_cli(
            "scan", source, "--profile", "test", "--config", cfg, "--json"
        )
        self.assertEqual(err, "")
        plan = json.loads(out)
        return code, plan

    def test_real_metadata_drives_destination(self) -> None:
        src = self.path("source")
        os.makedirs(os.path.join(src, "DCIM"))
        jpg = os.path.join(src, "DCIM", "IMG0001.JPG")
        with open(jpg, "wb") as fh:
            fh.write(MINIMAL_JPEG)
        import subprocess

        subprocess.run(
            [
                "exiftool",
                "-overwrite_original",
                "-DateTimeOriginal=2026:05:17 09:30:00",
                "-OffsetTimeOriginal=+02:00",
                jpg,
            ],
            check=True,
            capture_output=True,
        )
        # Confirm the tag round-trips through the real executable.
        probe = subprocess.run(
            ["exiftool", "-json", "-DateTimeOriginal", jpg],
            check=True,
            capture_output=True,
        )
        tags = json.loads(probe.stdout)[0]
        self.assertEqual(tags["DateTimeOriginal"], "2026:05:17 09:30:00")

        code, plan = self.plan(src, self.path("target"))
        time = plan["groups"][0]["base_time"]
        self.assertEqual(time["tag"], "DateTimeOriginal")
        self.assertEqual(time["offset"], "+02:00")
        self.assertEqual(time["certainty"], "exact")
        dest = base64.b64decode(plan["mappings"][0]["destination"]["b64"]).decode()
        # original_stem is preserved verbatim; only ext is lowercased.
        self.assertEqual(dest, "2026/05/17/2026-05-17T09-30-00_IMG0001.jpg")
        codes = [i["code"] for i in plan["issues"]]
        self.assertNotIn("exiftool-unavailable", codes)
        self.assertNotIn("time-unresolved", codes)
        self.assertEqual(plan["inventory"][0]["classification"], "media")

    def test_planning_never_modifies_sources(self) -> None:
        """Regression (critical): option injection through filenames.

        A filename containing a newline used to split into multiple ExifTool
        argfile lines, letting trailing lines act as write options. With
        real ExifTool, planning a JPEG with such a name must leave the file
        byte-identical.
        """
        src = self.path("source")
        os.makedirs(os.path.join(src, "DCIM"))
        jpg = os.path.join(src, "DCIM", "IMG\n-overwrite_original\n-delete_original!")
        with open(jpg, "wb") as fh:
            fh.write(MINIMAL_JPEG)
        before = open(jpg, "rb").read()
        import hashlib

        digest_before = hashlib.sha256(before).hexdigest()

        code, plan = self.plan(src, self.path("target"))
        self.assertNotEqual(code, 0)
        after = open(jpg, "rb").read()
        self.assertEqual(hashlib.sha256(after).hexdigest(), digest_before)
        # The file is still inventoried and classified as media.
        self.assertEqual(plan["inventory"][0]["classification"], "media")

    def test_broken_media_with_known_extension_stays_selected(self) -> None:
        src = self.path("source")
        os.makedirs(os.path.join(src, "DCIM"))
        with open(os.path.join(src, "DCIM", "BROKEN1.JPG"), "wb") as fh:
            fh.write(b"\xff\xd8\xffnot really a jpeg")
        code, plan = self.plan(src, self.path("target"))
        entry = plan["inventory"][0]
        self.assertEqual(entry["classification"], "media")
        mapping = plan["mappings"][0]
        dest = base64.b64decode(mapping["destination"]["b64"]).decode()
        self.assertTrue(dest.startswith("_undated/"))
        codes = [i["code"] for i in plan["issues"]]
        self.assertTrue(
            {"exiftool-file-error", "time-unresolved"} & set(codes),
            f"expected metadata failure warnings, got {codes}",
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
