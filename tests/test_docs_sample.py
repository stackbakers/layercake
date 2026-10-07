"""The documented sample plan verified against the fixture tree (task 4.2)."""

from __future__ import annotations

import json
import os

from tests.helpers import BaseCase, write

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = os.path.join(REPO, "fixtures", "sample-plan")

# From docs/mdma-cli.md, "Sample plan":
#   DCIM/100MSDCF/DSC01234.ARW      -> 2026/10/07/2026-10-07T14-23-51_DSC01234.arw
#   DCIM/100MSDCF/DSC01234.JPG      -> 2026/10/07/2026-10-07T14-23-51_DSC01234.jpg
#   DCIM/100MSDCF/DSC01234.ARW.xmp  -> 2026/10/07/2026-10-07T14-23-51_DSC01234.arw.xmp
#   MISC/THM/DSC01234.SRT           -> _sidecars/<key>/MISC/THM/DSC01234.SRT
#   README.TXT                      -> not selected, inventoried as unknown
EXPECTED = {
    "DCIM/100MSDCF/DSC01234.ARW": "2026/10/07/2026-10-07T14-23-51_DSC01234.arw",
    "DCIM/100MSDCF/DSC01234.JPG": "2026/10/07/2026-10-07T14-23-51_DSC01234.jpg",
    "DCIM/100MSDCF/DSC01234.ARW.xmp": "2026/10/07/2026-10-07T14-23-51_DSC01234.arw.xmp",
}


class DocsSampleCase(BaseCase):
    def test_fixture_matches_manifest(self) -> None:
        with open(os.path.join(SAMPLE, "manifest.txt"), encoding="utf-8") as fh:
            manifest = dict(
                line.split("=", 1) for line in fh.read().splitlines() if line.strip()
            )
        for rel, content in manifest.items():
            path = os.path.join(SAMPLE, "sample", rel)
            self.assertTrue(os.path.exists(path), rel)
            with open(path, "rb") as fh:
                self.assertEqual(fh.read().decode(), content, rel)

    def test_documented_sample_plan(self) -> None:
        src = os.path.join(SAMPLE, "sample")
        target = self.path("target")
        os.makedirs(target)
        cfg_path = self.path("config.toml")
        with open(os.path.join(SAMPLE, "config.toml"), encoding="utf-8") as fh:
            body = fh.read()
        with open(cfg_path, "w", encoding="utf-8") as fh:
            fh.write(body.replace("REPLACED-BY-TEST/target", target))

        from mdma.cli import main

        code, out, err = self.run_cli(
            "scan", src, "--profile", "sample", "--config", cfg_path, "--json"
        )
        self.assertEqual(err, "")
        plan = json.loads(out)
        dests = {
            m["source"]["display"]: m["destination"]["display"] for m in plan["mappings"]
        }
        for source_rel, dest_rel in EXPECTED.items():
            self.assertEqual(dests[source_rel], dest_rel, source_rel)

        sidecar = next(
            m for m in plan["mappings"] if m["source"]["display"] == "MISC/THM/DSC01234.SRT"
        )
        self.assertTrue(sidecar["destination"]["display"].startswith("_sidecars/"))
        self.assertTrue(sidecar["destination"]["display"].endswith("MISC/THM/DSC01234.SRT"))
        self.assertEqual(sidecar["role"], "fallback")

        selected = {m["source"]["display"] for m in plan["mappings"]}
        self.assertNotIn("README.TXT", selected)
        classes = {e["relative_path"]["display"]: e["classification"] for e in plan["inventory"]}
        self.assertIn(classes["README.TXT"], ("unknown", "unsupported"))

        codes = {(i["severity"], i["code"]) for i in plan["issues"]}
        self.assertIn(("warning", "unresolved-sidecar-association"), codes)
        self.assertEqual(code, 4)
