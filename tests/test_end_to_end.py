"""End-to-end planning behaviors (tasks 3.4, 3.3, 2.3 integration)."""

from __future__ import annotations

import json
import os

from tests.helpers import BaseCase


def plan_of(out: str) -> dict:
    return json.loads(out)


class EndToEndCase(BaseCase):
    def config(self, target: str, taken: str = "2026-10-07 14:23:51") -> str:
        return self.write_config(
            self.local_profile(
                target,
                extra=(
                    "[[profiles.test.time.overrides]]\n"
                    r"match = 'DSC\d+\.ARW'" + "\n"
                    f'taken = "{taken}"\n'
                    'offset = "+02:00"\n'
                ),
            )
        )

    def run_json(self, src: str, cfg: str):
        code, out, err = self.run_cli(
            "scan", src, "--profile", "test", "--config", cfg, "--json"
        )
        return code, plan_of(out), err

    def test_same_second_distinct_groups_get_stable_suffixes(self) -> None:
        src = self.make_source(
            {
                "a/DSC0001.ARW": b"content-one",
                "b/DSC0001.ARW": b"content-two",
            }
        )
        cfg = self.config(self.path("target"))
        code, plan, err = self.run_json(src, cfg)
        self.assertEqual(err, "")
        bodies = sorted(
            m["destination"]["display"] for m in plan["mappings"]
        )
        self.assertEqual(len(bodies), 2)
        self.assertTrue(bodies[0].endswith("2026-10-07T14-23-51_DSC0001.arw"))
        self.assertRegex(bodies[1], r"2026-10-07T14-23-51_DSC0001_[0-9a-f]{12}\.arw")
        # Repeat planning produces identical mappings.
        code2, plan2, _ = self.run_json(src, cfg)
        self.assertEqual(code, code2)

        def strip(p):
            return [
                {k: m[k] for k in ("source", "destination", "status")}
                for m in p["mappings"]
            ]

        self.assertEqual(strip(plan), strip(plan2))

    def test_suffix_allocation_follows_group_byte_order(self) -> None:
        src = self.make_source(
            {
                "b/DSC0001.ARW": b"second",
                "a/DSC0001.ARW": b"first",
            }
        )
        cfg = self.config(self.path("target"))
        _, plan, _ = self.run_json(src, cfg)
        by_src = {m["source"]["display"]: m for m in plan["mappings"]}
        unsuffixed = by_src["a/DSC0001.ARW"]["destination"]["display"]
        self.assertTrue(unsuffixed.endswith("2026-10-07T14-23-51_DSC0001.arw"))
        suffixed = by_src["b/DSC0001.ARW"]["destination"]["display"]
        self.assertNotEqual(suffixed, unsuffixed)

    def test_target_conflict_reported_not_overwritten(self) -> None:
        src = self.make_source({"a/DSC0001.ARW": b"card content"})
        target = self.path("target")
        conflict = os.path.join(
            target, "2026", "10", "07", "2026-10-07T14-23-51_DSC0001.arw"
        )
        os.makedirs(os.path.dirname(conflict))
        with open(conflict, "wb") as fh:
            fh.write(b"different content already there")
        cfg = self.config(target)
        code, plan, _ = self.run_json(src, cfg)
        mapping = plan["mappings"][0]
        self.assertEqual(mapping["status"], "collision-suffixed")
        self.assertTrue(any(i["code"] == "name-conflict-distinct-content" for i in plan["issues"]))
        self.assertEqual(code, 4)
        # dry run wrote nothing
        with open(conflict, "rb") as fh:
            self.assertEqual(fh.read(), b"different content already there")

    def test_identical_content_at_target_flagged(self) -> None:
        src = self.make_source({"a/DSC0001.ARW": b"same bytes"})
        target = self.path("target")
        existing = os.path.join(
            target, "2026", "10", "07", "2026-10-07T14-23-51_DSC0001.arw"
        )
        os.makedirs(os.path.dirname(existing))
        with open(existing, "wb") as fh:
            fh.write(b"same bytes")
        cfg = self.config(target)
        _, plan, _ = self.run_json(src, cfg)
        self.assertEqual(plan["mappings"][0]["status"], "identical-exists")

    def test_broken_metadata_keeps_media_selected_undated(self) -> None:
        # Without ExifTool, a known-extension ARW stays selected and undated.
        src = self.make_source({"DCIM/DSC09999.DNG": b"dng without dates"})
        cfg = self.config(self.path("target"))
        code, plan, _ = self.run_json(src, cfg)
        mapping = plan["mappings"][0]
        self.assertEqual(mapping["role"], "fallback")
        self.assertTrue(mapping["destination"]["display"].startswith("_undated/"))
        self.assertTrue(mapping["destination"]["display"].endswith("DCIM/DSC09999.DNG"))
        # The undated fallback must report its reason, whether metadata is
        # absent entirely (no ExifTool) or present but unusable.
        self.assertTrue(
            any(i["code"] in ("time-unresolved", "exiftool-unavailable") for i in plan["issues"])
        )
        self.assertEqual(code, 4)

    def test_destination_symlink_component_is_an_error(self) -> None:
        src = self.make_source({"a/DSC0001.ARW": b"x"})
        target = self.path("target")
        os.makedirs(os.path.join(target, "2026"))
        os.symlink(self.path("elsewhere"), os.path.join(target, "2026", "10"))
        cfg = self.config(target)
        code, plan, _ = self.run_json(src, cfg)
        self.assertEqual(code, 3)
        self.assertTrue(any(i["code"] == "destination-symlink" for i in plan["issues"]))
        self.assertEqual(plan["mappings"][0]["status"], "error")

    def test_source_key_stable_across_repeat_planning(self) -> None:
        src = self.make_source({"a/DSC0001.ARW": b"x"})
        cfg = self.config(self.path("target"))
        _, plan1, _ = self.run_json(src, cfg)
        _, plan2, _ = self.run_json(src, cfg)
        self.assertEqual(plan1["source"]["source_key"], plan2["source"]["source_key"])
        self.assertEqual(plan1["source"]["identity_method"], "root-path")

    def test_plan_round_trips_through_json(self) -> None:
        src = self.make_source({"a/DSC0001.ARW": b"x", "a/DSC0001.xmp": b"s"})
        cfg = self.config(self.path("target"))
        _, plan, _ = self.run_json(src, cfg)
        from mdma.models import ImportPlan

        revived = ImportPlan.from_json(plan)
        self.assertEqual(revived.to_json(), plan)
