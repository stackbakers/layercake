"""CLI behavior: read-only commands, exit codes, legacy rejection (tasks 1.2, 4.1)."""

from __future__ import annotations

import json
import os
from unittest.mock import patch

from mdma.local_target import initialize_local_target
from mdma.source_claim import claim_source
from tests.helpers import BaseCase


class CliCase(BaseCase):
    def test_daemon_concurrency_reaches_service_config(self):
        import sys
        from types import ModuleType, SimpleNamespace
        from unittest.mock import MagicMock

        gi = ModuleType('gi')
        gi.require_version = lambda *_: None
        repository = ModuleType('gi.repository')
        bus = MagicMock()
        bus.call_sync.return_value.unpack.return_value = (1,)
        repository.Gio = SimpleNamespace(bus_get_sync=lambda *_: bus,
            BusType=SimpleNamespace(SESSION=1), DBusCallFlags=SimpleNamespace(NONE=0))
        repository.GLib = SimpleNamespace(Variant=lambda *args: args,
            VariantType=SimpleNamespace(new=lambda x: x))
        class StopAfterConfig(Exception):
            pass
        with (patch.dict(sys.modules, {'gi': gi, 'gi.repository': repository}),
              patch('mdma.removable.UDisks'), patch('mdma.state.StateStore'),
              patch('mdma.service_controller.ServiceController', side_effect=StopAfterConfig) as controller):
            for arguments, expected in ((('daemon',), 1),
                                        (('daemon', '--config', '/tmp/profile', '--concurrency', '2'), 2)):
                with self.subTest(arguments=arguments), self.assertRaises(StopAfterConfig):
                    self.run_cli(*arguments)
                config = controller.call_args.args[0]
                self.assertEqual(config.concurrency, expected)
                self.assertEqual(config.config_path, '/tmp/profile' if expected == 2 else None)

    def test_daemon_rejects_invalid_concurrency_before_startup(self):
        from mdma.service_dbus import run_daemon
        for value in ('0', '-1', 'abc'):
            with self.subTest(value=value), patch('mdma.service_dbus.run_daemon') as daemon:
                code, _, _ = self.run_cli('daemon', '--concurrency', value)
                self.assertEqual(code, 2)
                daemon.assert_not_called()
        for value in (0, -1, '2', True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                run_daemon(concurrency=value)

    def source(self) -> str:
        return self.make_source(
            {
                "DCIM/DSC0001.ARW": b"raw",
                "DCIM/DSC0001.JPG": b"jpg",
            }
        )

    def config_with_time(self, target: str) -> str:
        return self.write_config(
            self.local_profile(
                target,
                extra=(
                    "[[profiles.test.time.overrides]]\n"
                    "match = 'DSC0001\\.(ARW|JPG)'\n"
                    'taken = "2026-10-07 14:23:51"\n'
                    'offset = "+02:00"\n'
                ),
            )
        )

    def test_scan_json_on_fixture_tree(self) -> None:
        src = self.source()
        cfg = self.config_with_time(self.path("target"))
        code, out, err = self.run_cli(
            "scan", src, "--profile", "test", "--config", cfg, "--json"
        )
        self.assertEqual(err, "")
        plan = json.loads(out)
        dests = {m["source"]["display"]: m["destination"]["display"] for m in plan["mappings"]}
        self.assertEqual(
            dests["DCIM/DSC0001.ARW"], "2026/10/07/2026-10-07T14-23-51_DSC0001.arw"
        )
        self.assertEqual(
            dests["DCIM/DSC0001.JPG"], "2026/10/07/2026-10-07T14-23-51_DSC0001.jpg"
        )
        self.assertEqual(code, 4)  # exiftool unavailable -> unresolved coverage

    def test_scan_human_output_distinguishes_coverage(self) -> None:
        src = self.source()
        with open(os.path.join(src, "DCIM", "README.TXT"), "wb") as fh:
            fh.write(b"?")
        cfg = self.config_with_time(self.path("target"))
        code, out, _ = self.run_cli("scan", src, "--profile", "test", "--config", cfg)
        self.assertIn("selected-media coverage: 2 file(s)", out)
        self.assertIn("whole-card coverage: NOT claimable", out)  # README.TXT unknown
        self.assertEqual(code, 4)

    def test_import_dry_run_matches_scan(self) -> None:
        src = self.source()
        cfg = self.config_with_time(self.path("target"))
        code_scan, out_scan, _ = self.run_cli(
            "scan", src, "--profile", "test", "--config", cfg, "--json"
        )
        code_import, out_import, _ = self.run_cli(
            "import", src, "--profile", "test", "--config", cfg, "--dry-run", "--json"
        )
        self.assertEqual(code_scan, code_import)
        self.assertEqual(out_scan, out_import)

    def test_import_status_and_resume_cli_lifecycle(self) -> None:
        src = self.source()

        def source_manifest() -> dict[str, bytes]:
            manifest = {}
            for directory, _subdirs, names in os.walk(src):
                for name in names:
                    path = os.path.join(directory, name)
                    with open(path, "rb") as stream:
                        manifest[os.path.relpath(path, src)] = stream.read()
            return manifest

        source_before = source_manifest()
        target = self.path("target")
        os.mkdir(target)
        initialize_local_target(target)
        cfg = self.config_with_time(target)
        runtime = self.path("runtime")
        os.mkdir(runtime, 0o700)
        environment = {
            "XDG_STATE_HOME": self.path("state-home"),
            "XDG_RUNTIME_DIR": runtime,
        }
        with patch.dict(os.environ, environment):
            code, out, err = self.run_cli(
                "import", src, "--profile", "test", "--config", cfg, "--json"
            )
            self.assertEqual(err, "")
            result = json.loads(out)
            self.assertEqual(result["schema"], "mdma.import-result")
            self.assertEqual(result["status"], "completed")
            self.assertEqual(result["selected_media"]["confirmed"], 2)
            events = result["progress_events"]
            self.assertTrue(events)
            self.assertEqual([event["sequence"] for event in events], list(range(len(events))))
            self.assertTrue(all(event["schema"] == "mdma.progress-event" for event in events))
            self.assertIn(code, (0, 4))

            job_id = result["job_id"]
            code, status_out, status_err = self.run_cli("status", job_id, "--json")
            self.assertEqual(code, 0)
            self.assertEqual(status_err, "")
            status = json.loads(status_out)
            self.assertTrue(status["historical"])
            self.assertEqual(status["status"], "completed")

            code, resume_out, resume_err = self.run_cli("resume", job_id, "--json")
            self.assertEqual(resume_err, "")
            resumed = json.loads(resume_out)
            self.assertEqual(resumed["status"], "completed")
            self.assertIn(code, (0, 4))
        source_after = source_manifest()
        self.assertEqual(source_after, source_before)

    def test_import_interrupt_releases_source_claim_and_returns_130(self) -> None:
        src = self.source()
        target = self.path("target")
        os.mkdir(target)
        initialize_local_target(target)
        cfg = self.config_with_time(target)
        runtime = self.path("runtime")
        os.mkdir(runtime, 0o700)
        with patch.dict(
            os.environ,
            {
                "XDG_STATE_HOME": self.path("state-home"),
                "XDG_RUNTIME_DIR": runtime,
            },
        ):
            with patch("mdma.cli.resume_job", side_effect=KeyboardInterrupt):
                code, _out, err = self.run_cli(
                    "import", src, "--profile", "test", "--config", cfg
                )
            self.assertEqual(code, 130)
            self.assertIn("interrupted", err)
            with claim_source(os.fsencode(src)):
                pass

    def test_legacy_forms_rejected_with_usage(self) -> None:
        src = self.source()
        for legacy in (
            ["import", "--photos", src, self.path("target")],
            ["import", "--videos", src, self.path("target")],
        ):
            code, out, err = self.run_cli(*legacy)
            self.assertEqual(code, 2, legacy)
            self.assertIn("usage:", err.lower())
            self.assertIn("--profile", err)

    def test_empty_uninitialized_target_creates_nothing(self) -> None:
        src = self.source()
        cfg = self.config_with_time(self.path("target"))
        before = sorted(os.listdir(self.root))
        code, out, _ = self.run_cli(
            "scan", src, "--profile", "test", "--config", cfg, "--json"
        )
        after = sorted(os.listdir(self.root))
        self.assertEqual(before, after)
        plan = json.loads(out)
        codes = [(i["severity"], i["code"]) for i in plan["issues"]]
        self.assertIn(("pending", "target-uninitialized"), codes)
        statuses = {m["status"] for m in plan["mappings"]}
        self.assertIn("pending-target-check", statuses)
        self.assertEqual(code, 4)

    def test_unknown_file_blocks_whole_card_claim(self) -> None:
        src = self.source()
        with open(os.path.join(src, "DCIM", "README.TXT"), "wb") as fh:
            fh.write(b"?")
        cfg = self.config_with_time(self.path("target"))
        code, out, _ = self.run_cli(
            "scan", src, "--profile", "test", "--config", cfg, "--json"
        )
        plan = json.loads(out)
        rels = [e["relative_path"]["display"] for e in plan["inventory"]]
        self.assertIn("DCIM/README.TXT", rels)
        classes = {e["relative_path"]["display"]: e["classification"] for e in plan["inventory"]}
        # With ExifTool the file type is detected (unsupported), without it
        # the entry stays unknown; both keep it visible and unselected.
        self.assertIn(classes["DCIM/README.TXT"], ("unknown", "unsupported"))
        self.assertEqual(code, 4)

    def test_bad_profile_exits_2(self) -> None:
        src = self.source()
        cfg = self.write_config("version = 1\nnonsense = 1\n")
        code, _, err = self.run_cli("scan", src, "--profile", "test", "--config", cfg)
        self.assertEqual(code, 2)
        self.assertIn("nonsense", err)

    def test_missing_source_exits_2(self) -> None:
        cfg = self.config_with_time(self.path("target"))
        code, _, err = self.run_cli(
            "scan", self.path("nope"), "--profile", "test", "--config", cfg
        )
        self.assertEqual(code, 2)
        self.assertIn("cannot be inspected", err)

    def test_source_inside_target_rejected(self) -> None:
        target = self.path("target")
        os.makedirs(os.path.join(target, "card"), exist_ok=True)
        cfg = self.config_with_time(target)
        code, _, err = self.run_cli(
            "scan", os.path.join(target, "card"), "--profile", "test", "--config", cfg
        )
        self.assertEqual(code, 2)
        self.assertIn("overlap", err)

    def test_symlinked_target_ancestor_rejected(self) -> None:
        real = self.path("real-target")
        os.makedirs(real)
        link = self.path("link-target")
        os.symlink(real, link)
        cfg = self.config_with_time(link)
        code, _, err = self.run_cli(
            "scan", self.source(), "--profile", "test", "--config", cfg
        )
        self.assertEqual(code, 2)
        self.assertIn("symlink", err)

    def test_only_excluded_files_block_whole_card_claim(self) -> None:
        """Regression: excluded entries must block the whole-card claim."""
        src = self.make_source({"skip.bin": b"x"})
        cfg = self.write_config(
            self.local_profile(
                self.path("target"), extra='[profiles.test.rules]\nexclude_globs = ["*.bin"]\n'
            )
        )
        code, out, _ = self.run_cli("scan", src, "--profile", "test", "--config", cfg)
        self.assertIn("whole-card coverage: NOT claimable", out)
        self.assertEqual(code, 4)

    def test_symlink_entry_blocks_whole_card_claim(self) -> None:
        src = self.source()
        os.symlink(self.path("nowhere"), os.path.join(src, "dangling"))
        cfg = self.config_with_time(self.path("target"))
        code, out, _ = self.run_cli("scan", src, "--profile", "test", "--config", cfg)
        self.assertIn("whole-card coverage: NOT claimable", out)
        self.assertEqual(code, 4)

    def test_journals_and_target_unchanged_by_planning(self) -> None:
        src = self.source()
        target = self.path("target")
        os.makedirs(target)
        with open(os.path.join(target, "journal.mdma"), "wb") as fh:
            fh.write(b"keep")
        cfg = self.config_with_time(target)
        before = {
            dirpath: sorted(os.listdir(dirpath))
            for dirpath, _, _ in os.walk(self.root)
        }
        self.run_cli("scan", src, "--profile", "test", "--config", cfg, "--json")
        after = {
            dirpath: sorted(os.listdir(dirpath))
            for dirpath, _, _ in os.walk(self.root)
        }
        self.assertEqual(before, after)

    def test_eligible_reports_a_missing_source_instead_of_raising(self) -> None:
        cfg = self.write_config(self.local_profile(self.path("target")))
        missing = self.path("removed-card")
        code, _out, err = self.run_cli("eligible", missing, "--profile", "test", "--config", cfg)
        self.assertEqual(code, 2)
        self.assertIn("eligibility error", err)
        self.assertIn("cannot be inspected", err)

    def test_import_reports_a_missing_source_instead_of_raising(self) -> None:
        cfg = self.write_config(self.local_profile(self.path("target")))
        missing = self.path("removed-card")
        code, _out, err = self.run_cli("import", missing, "--profile", "test", "--config", cfg)
        self.assertEqual(code, 2)
        self.assertIn("import error", err)
        self.assertIn("cannot be inspected", err)
