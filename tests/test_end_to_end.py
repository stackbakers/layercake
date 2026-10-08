"""End-to-end planning behaviors (tasks 3.4, 3.3, 2.3 integration)."""

from __future__ import annotations

import json
import os

from tests.helpers import BaseCase, write


def plan_of(out: str) -> dict:
    return json.loads(out)


class EndToEndCase(BaseCase):
    def config(self, target: str, taken: str = "2026-10-07 14:23:51") -> str:
        return self.write_config(
            self.local_profile(
                target,
                extra=(
                    "[[profiles.test.time.overrides]]\n"
                    r"match = '[^/]+\.(ARW|JPG)'" + "\n"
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

    def test_member_level_target_conflict_suffixes_whole_group(self) -> None:
        """Regression: allocation must check every member path, not only the
        primary's. A colliding JPEG destination suffixes the whole group."""
        src = self.make_source({"a/DSC0001.ARW": b"raw", "a/DSC0001.JPG": b"jpg"})
        target = self.path("target")
        conflict = os.path.join(
            target, "2026", "10", "07", "2026-10-07T14-23-51_DSC0001.jpg"
        )
        os.makedirs(os.path.dirname(conflict))
        with open(conflict, "wb") as fh:
            fh.write(b"totally different jpeg content")
        cfg = self.config(target)
        code, plan, _ = self.run_json(src, cfg)
        by_src = {m["source"]["display"]: m for m in plan["mappings"]}
        arw = by_src["a/DSC0001.ARW"]["destination"]["display"]
        jpg = by_src["a/DSC0001.JPG"]["destination"]["display"]
        # Both members share the resolved (suffixed) group base.
        self.assertRegex(arw, r"2026/10/07/2026-10-07T14-23-51_DSC0001_[0-9a-f]{12}\.arw$")
        self.assertTrue(jpg.endswith(".jpg"))
        self.assertEqual(arw.rsplit("_DSC0001", 1)[0], jpg.rsplit("_DSC0001", 1)[0])
        self.assertEqual(by_src["a/DSC0001.ARW"]["status"], "collision-suffixed")
        self.assertTrue(any(i["code"] == "name-conflict-distinct-content" for i in plan["issues"]))

    def test_suffix_candidates_validated_against_target(self) -> None:
        """Every suffix candidate must stay free at the observed target."""
        src = self.make_source({"a/DSC0001.ARW": b"raw", "a/DSC0001.JPG": b"jpg"})
        target = self.path("target")
        from mdma.naming import group_hash as gh

        member_hashes = {
            b"a/DSC0001.ARW": __import__("hashlib").sha256(b"raw").hexdigest(),
            b"a/DSC0001.JPG": __import__("hashlib").sha256(b"jpg").hexdigest(),
        }
        ghash = gh([b"a/DSC0001.ARW", b"a/DSC0001.JPG"], member_hashes)
        base_dir = os.path.join(target, "2026", "10", "07")
        os.makedirs(base_dir)
        # Block the base JPG member and the first 12-char suffix candidate.
        for name in (
            "2026-10-07T14-23-51_DSC0001.jpg",
            f"2026-10-07T14-23-51_DSC0001_{ghash[:12]}.jpg",
        ):
            with open(os.path.join(base_dir, name), "wb") as fh:
                fh.write(b"blocking content")
        cfg = self.config(target)
        code, plan, _ = self.run_json(src, cfg)
        by_src = {m["source"]["display"]: m for m in plan["mappings"]}
        jpg = by_src["a/DSC0001.JPG"]["destination"]["display"]
        self.assertNotEqual(jpg, "2026/10/07/2026-10-07T14-23-51_DSC0001.jpg")
        self.assertNotEqual(jpg, f"2026/10/07/2026-10-07T14-23-51_DSC0001_{ghash[:12]}.jpg")
        self.assertRegex(jpg, r"_DSC0001_[0-9a-f]{13,}\.jpg$")

    def test_compound_sidecar_keeps_associated_media_ext(self) -> None:
        """Regression: IMG.JPG.xmp must stay <body>.jpg.xmp even when the
        group's primary member is the ARW."""
        src = self.make_source(
            {"d/IMG.ARW": b"raw", "d/IMG.JPG": b"jpg", "d/IMG.JPG.xmp": b"x"}
        )
        cfg = self.config(self.path("target"))
        code, plan, _ = self.run_json(src, cfg)
        by_src = {m["source"]["display"]: m for m in plan["mappings"]}
        arw = by_src["d/IMG.ARW"]["destination"]["display"]
        xmp = by_src["d/IMG.JPG.xmp"]["destination"]["display"]
        self.assertTrue(arw.endswith("_IMG.arw"))
        self.assertEqual(
            xmp, arw[: -len(".arw")] + ".jpg.xmp"
        )

    def test_hashes_persisted_in_inventory_entries(self) -> None:
        """Regression: computed source hashes must appear in the plan."""
        src = self.make_source({"a/DSC0001.ARW": b"hash me"})
        cfg = self.config(self.path("target"))
        _, plan, _ = self.run_json(src, cfg)
        entry = next(
            e for e in plan["inventory"] if e["relative_path"]["display"] == "a/DSC0001.ARW"
        )
        import hashlib

        self.assertEqual(
            entry["sha256"], hashlib.sha256(b"hash me").hexdigest()
        )

    def test_plan_json_is_valid_utf8_with_undecodable_names(self) -> None:
        src = self.make_source({})
        try:
            write(os.path.join(src.encode(), b"ba\xffd.ARW"), b"x")
        except OSError as exc:
            self.skipTest(
                "filesystem rejects non-UTF-8 filenames "
                f"({exc}); covered at model level instead"
            )
        cfg = self.config(self.path("target"))
        _, plan, _ = self.run_json(src, cfg)
        import json as _json

        text = _json.dumps(plan, ensure_ascii=False)
        text.encode("utf-8")  # must not raise on lone surrogates
        revived = _json.loads(text)
        group = revived["groups"][0]
        self.assertTrue(group["key"].isascii())

    def test_missing_target_below_symlink_ancestor_rejected(self) -> None:
        """Regression: symlink ancestors are unsafe even when the target
        root itself does not exist yet."""
        real = self.path("real-target")
        os.makedirs(real)
        link = self.path("link-target")
        os.symlink(real, link)
        missing = os.path.join(link, "does-not-exist")
        cfg = self.config(missing)
        code, _, err = self.run_cli(
            "scan", self.make_source({"a/DSC0001.ARW": b"x"}), "--profile", "test",
            "--config", cfg,
        )
        self.assertEqual(code, 2)
        self.assertIn("symlink", err)

    def test_sidecar_target_conflict_resolved_by_group_suffix(self) -> None:
        """Regression (P1): an existing, differing sidecar destination must
        re-allocate the whole group, not leave the colliding address."""
        src = self.make_source({"d/IMG.ARW": b"raw", "d/IMG.xmp": b"xmp"})
        target = self.path("target")
        conflict = os.path.join(target, "2026", "10", "07", "2026-10-07T14-23-51_IMG.xmp")
        os.makedirs(os.path.dirname(conflict))
        with open(conflict, "wb") as fh:
            fh.write(b"pre-existing other sidecar content")
        cfg = self.config(target)
        code, plan, _ = self.run_json(src, cfg)
        by_src = {m["source"]["display"]: m for m in plan["mappings"]}
        arw = by_src["d/IMG.ARW"]["destination"]["display"]
        xmp = by_src["d/IMG.xmp"]["destination"]["display"]
        self.assertNotEqual(xmp, "2026/10/07/2026-10-07T14-23-51_IMG.xmp")
        self.assertRegex(arw, r"_IMG_[0-9a-f]{12}\.arw$")
        self.assertRegex(xmp, r"_IMG_[0-9a-f]{12}\.xmp$")
        # Group members and sidecar share the resolved base.
        self.assertEqual(arw.rsplit("_IMG", 1)[0], xmp.rsplit("_IMG", 1)[0])
        # Every mapping moved to a conflict-free, distinct address.
        dests = {m["destination"]["display"] for m in plan["mappings"]}
        self.assertNotIn("2026/10/07/2026-10-07T14-23-51_IMG.xmp", dests)
        self.assertEqual(len(dests), len(plan["mappings"]))
        self.assertTrue(any(i["code"] == "name-conflict-distinct-content" for i in plan["issues"]))

    def test_undated_conflict_gets_conflict_free_suffix(self) -> None:
        """Regression (P1): undated media must receive a conflict-free
        destination when the fallback path is occupied by other content."""
        src = self.make_source({"a/NODATE.ARW": b"undated content"})
        target = self.path("target")
        # No time override: without ExifTool the file stays undated.
        cfg = self.write_config(self.local_profile(target))
        code, plan, _ = self.run_json(src, cfg)
        mapping = plan["mappings"][0]
        base_dest = mapping["destination"]["display"]
        self.assertTrue(base_dest.startswith("_undated/"))
        conflict = os.path.join(target, *base_dest.split("/"))
        os.makedirs(os.path.dirname(conflict))
        with open(conflict, "wb") as fh:
            fh.write(b"completely different bytes")
        code2, plan2, _ = self.run_json(src, cfg)
        resolved = plan2["mappings"][0]["destination"]["display"]
        self.assertNotEqual(resolved, base_dest)
        self.assertRegex(resolved, r"NODATE_[0-9a-f]{12}\.ARW$")
        self.assertEqual(plan2["mappings"][0]["status"], "collision-suffixed")
        self.assertTrue(
            any(i["code"] == "name-conflict-distinct-content" for i in plan2["issues"])
        )

    def test_directory_at_target_is_not_a_free_destination(self) -> None:
        """Regression (P1): a directory on a planned path must not be
        reported as a free file destination."""
        src = self.make_source({"a/DSC0001.ARW": b"raw"})
        target = self.path("target")
        blocked = os.path.join(
            target, "2026", "10", "07", "2026-10-07T14-23-51_DSC0001.arw"
        )
        os.makedirs(blocked)  # a *directory* exactly at the planned path
        cfg = self.config(target)
        code, plan, _ = self.run_json(src, cfg)
        mapping = plan["mappings"][0]
        self.assertNotEqual(
            mapping["destination"]["display"],
            "2026/10/07/2026-10-07T14-23-51_DSC0001.arw",
        )
        self.assertRegex(mapping["destination"]["display"], r"_DSC0001_[0-9a-f]{12}\.arw$")
        self.assertTrue(
            any(i["code"] == "name-conflict-distinct-content" for i in plan["issues"])
        )

    def test_unreadable_target_entry_is_not_free(self) -> None:
        """Regression (P1): an existing but unreadable target entry must not
        be treated as a missing file."""
        if os.geteuid() == 0:
            self.skipTest("running as root: chmod 000 does not block root")
        src = self.make_source({"a/DSC0001.ARW": b"raw"})
        target = self.path("target")
        blocked = os.path.join(
            target, "2026", "10", "07", "2026-10-07T14-23-51_DSC0001.arw"
        )
        os.makedirs(os.path.dirname(blocked))
        with open(blocked, "wb") as fh:
            fh.write(b"secret unreadable content")
        os.chmod(blocked, 0o000)
        try:
            cfg = self.config(target)
            code, plan, _ = self.run_json(src, cfg)
        finally:
            os.chmod(blocked, 0o644)
        mapping = plan["mappings"][0]
        self.assertNotEqual(
            mapping["destination"]["display"],
            "2026/10/07/2026-10-07T14-23-51_DSC0001.arw",
        )

    def test_multi_dot_sidecars_keep_full_names(self) -> None:
        """Regression (P2): sidecars of multi-dot media derive from the full
        resolved media name, not only the last extension."""
        src = self.make_source(
            {
                "d/shoot.v2.ARW": b"raw",
                "d/shoot.v2.ARW.xmp": b"compound",
                "d/shoot.v2.xmp": b"plain",
            }
        )
        cfg = self.config(self.path("target"))
        code, plan, _ = self.run_json(src, cfg)
        by_src = {m["source"]["display"]: m for m in plan["mappings"]}
        arw = by_src["d/shoot.v2.ARW"]["destination"]["display"]
        compound = by_src["d/shoot.v2.ARW.xmp"]["destination"]["display"]
        plain = by_src["d/shoot.v2.xmp"]["destination"]["display"]
        self.assertTrue(arw.endswith("_shoot.v2.arw"))
        self.assertEqual(compound, arw + ".xmp")
        self.assertEqual(plain, arw[: -len(".arw")] + ".xmp")

    def test_suffix_paths_are_length_validated(self) -> None:
        """Regression (P2): collision suffixes must not bypass the path
        length check; oversized final components are explicit errors."""
        stem = "s" * 245  # base component 249 bytes (".arw" appended)
        src = self.make_source(
            {f"a/{stem}.ARW": b"one", f"b/{stem}.ARW": b"two"}
        )
        target = self.path("target")
        os.makedirs(target)
        # Time override makes the template apply, so both groups resolve to
        # the same base body and the second one needs a collision suffix.
        cfg = self.config(target)
        code, out, err = self.run_cli(
            "scan", src, "--profile", "test", "--config", cfg, "--json",
            "--template", "{original_stem}.{ext}",
        )
        self.assertEqual(err, "")
        plan = json.loads(out)
        by_src = {m["source"]["display"]: m for m in plan["mappings"]}
        first = by_src[f"a/{stem}.ARW"]
        second = by_src[f"b/{stem}.ARW"]
        self.assertEqual(first["status"], "planned")
        self.assertEqual(second["status"], "error")
        self.assertIsNone(second["destination"])
        self.assertTrue(
            any(i["code"] == "destination-path-invalid" for i in plan["issues"])
        )
        self.assertEqual(code, 3)

    def test_undated_symlinked_fallback_component_is_an_error(self) -> None:
        """Regression (P1): `_undated/<key>` as a symlink escaping the target
        tree must never yield a planned mapping."""
        src = self.make_source({"DCIM/NODATE.ARW": b"undated content"})
        target = self.path("target")
        os.makedirs(target)
        outside = self.path("outside")
        os.makedirs(outside)
        os.symlink(outside, os.path.join(target, "_undated"))
        cfg = self.write_config(self.local_profile(target))
        code, plan, _ = self.run_json(src, cfg)
        mapping = plan["mappings"][0]
        self.assertEqual(mapping["status"], "error")
        self.assertIsNone(mapping["destination"])
        self.assertTrue(any(i["code"] == "destination-symlink" for i in plan["issues"]))
        self.assertEqual(code, 3)
        self.assertEqual(os.listdir(outside), [])

    def test_fallback_sidecar_symlinked_component_is_an_error(self) -> None:
        """Regression (P1): `_sidecars/<key>` as a symlink must be rejected
        for fallback sidecars as well."""
        src = self.make_source({"MISC/THM/DSC0001.SRT": b"lonely sidecar"})
        target = self.path("target")
        os.makedirs(target)
        outside = self.path("outside")
        os.makedirs(outside)
        os.symlink(outside, os.path.join(target, "_sidecars"))
        cfg = self.write_config(self.local_profile(target))
        code, plan, _ = self.run_json(src, cfg)
        mapping = plan["mappings"][0]
        self.assertEqual(mapping["role"], "fallback")
        self.assertEqual(mapping["status"], "error")
        self.assertIsNone(mapping["destination"])
        self.assertTrue(any(i["code"] == "destination-symlink" for i in plan["issues"]))
        self.assertEqual(code, 3)

    def test_in_plan_collision_respects_target_occupancy(self) -> None:
        """Regression (P1): the final in-plan collision pass must not emit a
        suffix path that is already occupied by different content."""
        import hashlib

        src = self.make_source({"a/IMG.ARW": b"upper", "a/IMG.arw": b"lower"})
        target = self.path("target")
        # Both members render the same lowercased destination; the second
        # mapping (a/IMG.arw) receives a source-derived suffix, whose first
        # 12-character candidate is blocked below.
        digest = hashlib.sha256(b"a/IMG.arw").hexdigest()[:12]
        blocked = os.path.join(
            target, "2026", "10", "07", f"2026-10-07T14-23-51_IMG_{digest}.arw"
        )
        os.makedirs(os.path.dirname(blocked))
        with open(blocked, "wb") as fh:
            fh.write(b"already occupied")
        cfg = self.config(target)
        code, plan, _ = self.run_json(src, cfg)
        dup = [m for m in plan["mappings"] if m["source"]["display"] == "a/IMG.arw"][0]
        dest = dup["destination"]["display"]
        self.assertNotEqual(dest, f"2026/10/07/2026-10-07T14-23-51_IMG_{digest}.arw")
        self.assertRegex(dest, r"^2026/10/07/2026-10-07T14-23-51_IMG_[0-9a-f]{13,}\.arw$")
        self.assertEqual(dup["status"], "collision-suffixed")

    def test_in_plan_collision_validates_path_limits(self) -> None:
        """Regression (P1): suffix paths created by the final collision pass
        must respect the path length limits (no 262-byte components)."""
        stem = "s" * 245
        src = self.make_source({f"a/{stem}.ARW": b"upper", f"a/{stem}.arw": b"lower"})
        target = self.path("target")
        os.makedirs(target)
        cfg = self.config(target)
        code, out, err = self.run_cli(
            "scan", src, "--profile", "test", "--config", cfg, "--json",
            "--template", "{original_stem}.{ext}",
        )
        self.assertEqual(err, "")
        plan = json.loads(out)
        statuses = {m["source"]["display"]: m["status"] for m in plan["mappings"]}
        self.assertIn("error", statuses.values())
        self.assertTrue(
            any(i["code"] == "destination-path-invalid" for i in plan["issues"])
        )
        for mapping in plan["mappings"]:
            for component in (mapping["destination"] or {}).get("display", "").split("/"):
                self.assertLessEqual(len(component.encode()), 255)
        self.assertEqual(code, 3)

    def test_undated_group_keeps_shared_suffix_for_sidecars(self) -> None:
        """Regression (P2): when an undated group's destination is occupied,
        members and sidecars must receive the same suffix."""
        src = self.make_source(
            {
                "IMG.ARW": b"raw undated",
                "IMG.ARW.xmp": b"compound sidecar",
                "IMG.xmp": b"plain sidecar",
            }
        )
        target = self.path("target")
        os.makedirs(target)
        cfg = self.write_config(self.local_profile(target))
        code, plan, _ = self.run_json(src, cfg)
        by_src = {m["source"]["display"]: m for m in plan["mappings"]}
        base_dest = by_src["IMG.ARW"]["destination"]["display"]
        self.assertTrue(base_dest.startswith("_undated/"))
        # Occupy the RAW destination with different content.
        conflict = os.path.join(target, *base_dest.split("/"))
        os.makedirs(os.path.dirname(conflict))
        with open(conflict, "wb") as fh:
            fh.write(b"other content")
        code2, plan2, _ = self.run_json(src, cfg)
        by_src2 = {m["source"]["display"]: m for m in plan2["mappings"]}
        raw = by_src2["IMG.ARW"]["destination"]["display"]
        compound = by_src2["IMG.ARW.xmp"]["destination"]["display"]
        plain = by_src2["IMG.xmp"]["destination"]["display"]
        self.assertRegex(raw, r"IMG_[0-9a-f]{12}\.ARW$")
        self.assertEqual(compound, raw + ".xmp")
        self.assertEqual(plain, raw[: -len(".ARW")] + ".xmp")
        self.assertEqual(code2, 4)

    def test_hidden_undated_file_keeps_plain_sidecar_name(self) -> None:
        """Regression (P2): `.IMG.ARW` + `.IMG.xmp` must plan `.IMG.ARW` and
        `.IMG.xmp`, not `.IMG.ARW.xmp` (the leading dot is not an extension)."""
        src = self.make_source({".IMG.ARW": b"raw", ".IMG.xmp": b"sidecar"})
        target = self.path("target")
        os.makedirs(target)
        cfg = self.write_config(self.local_profile(target))
        code, plan, _ = self.run_json(src, cfg)
        by_src = {m["source"]["display"]: m for m in plan["mappings"]}
        raw = by_src[".IMG.ARW"]["destination"]["display"]
        sidecar = by_src[".IMG.xmp"]["destination"]["display"]
        self.assertTrue(raw.endswith("/.IMG.ARW"))
        self.assertTrue(sidecar.endswith("/.IMG.xmp"))
        self.assertNotIn(".IMG.ARW.xmp", sidecar)

    def test_in_plan_collision_keeps_media_and_sidecar_together(self) -> None:
        """Regression (P2): the in-plan pass must move a media file and its
        compound sidecar with the *same* suffix instead of splitting them."""
        from mdma.models import ROLE_MEDIA, ROLE_SIDECAR, STATUS_PLANNED, Mapping

        group_hash_value = "ab" * 32
        mappings = [
            Mapping(b"a/one.ARW", b"X.arw", "g", ROLE_MEDIA, STATUS_PLANNED),
            Mapping(b"b/two.ARW", b"X.arw", "g", ROLE_MEDIA, STATUS_PLANNED),
            Mapping(b"b/two.ARW.xmp", b"X.arw.xmp", "g", ROLE_SIDECAR, STATUS_PLANNED),
        ]
        import hashlib

        from mdma.planner import _resolve_in_plan_collisions

        issues = []
        _resolve_in_plan_collisions(
            mappings,
            issues,
            target_root=self.path("target").encode(),
            target_available=False,
            hashes={},
            ordered_groups=[("g", group_hash_value, {b"b/two.ARW.xmp": b"b/two.ARW"})],
        )
        by_src = {m.source_rel: m for m in mappings}
        self.assertEqual(by_src[b"a/one.ARW"].dest_rel, b"X.arw")  # keeps the name
        digest = hashlib.sha256(b"b/two.ARW").hexdigest()[:12].encode()
        expected = b"X_" + digest + b".arw"
        self.assertEqual(by_src[b"b/two.ARW"].dest_rel, expected)
        # The compound sidecar follows its own media file, not the other one.
        self.assertEqual(by_src[b"b/two.ARW.xmp"].dest_rel, expected + b".xmp")
        self.assertNotEqual(
            by_src[b"b/two.ARW.xmp"].dest_rel,
            b"X_" + hashlib.sha256(b"b/two.ARW.xmp").hexdigest()[:12].encode() + b".arw.xmp",
        )
        self.assertTrue(any(i.code == "in-plan-name-collision" for i in issues))

    def test_plan_round_trips_through_json(self) -> None:
        src = self.make_source({"a/DSC0001.ARW": b"x", "a/DSC0001.xmp": b"s"})
        cfg = self.config(self.path("target"))
        _, plan, _ = self.run_json(src, cfg)
        from mdma.models import ImportPlan

        revived = ImportPlan.from_json(plan)
        self.assertEqual(revived.to_json(), plan)
