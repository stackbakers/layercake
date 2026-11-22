"""The public CLI isolates disposable test resources from persistent operator VMs."""
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "template/.agents/skills/provision-vm/scripts/provision-vm.py"
spec = importlib.util.spec_from_file_location("provision_vm", SCRIPT)
vm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vm)


class ProvisionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, {"COMPOSE_PROJECT_NAME": "team",
                                                  "DEVENV_PROJECT_ROOT": tmp.name}, clear=True))
        self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(redirect_stderr(io.StringIO()))
        self.enterContext(patch.object(vm, "ensure_daemon"))
        self.guard = self.enterContext(patch.object(vm, "ensure_resources"))
        self.enterContext(patch.object(vm, "docker", return_value=subprocess.CompletedProcess([], 0, "127.0.0.1:4096\n")))
        self.running = set()
        self.seen = []
        self.cleaned = []
        self.test_status = 0
        self.fail_start = False
        self.fail_cleanup = False
        self.interrupt = False
        self.enterContext(patch.object(vm.subprocess, "run", side_effect=self.run_command))

    def run_command(self, command, **kwargs):
        if command[0] == "docker":
            project = command[command.index("-p") + 1]
            filename = command[command.index("-f") + 1]
            config = json.loads(kwargs["input"] if filename == "-" else Path(filename).read_text())
            self.assertEqual(config["name"], project)
            if command[-2:] == ["up", "-d"]:
                self.running.add(project)
                if self.fail_start:
                    raise subprocess.CalledProcessError(1, command)
            elif command[-2:] == ["down", "--volumes"]:
                if self.fail_cleanup:
                    raise subprocess.CalledProcessError(1, command)
                self.assertEqual(config["volumes"]["storage"]["name"], project + "_storage")
                self.cleaned.append(project)
                self.running.remove(project)
            else:
                self.fail(command)
            return subprocess.CompletedProcess(command, 0)
        self.assertEqual(command, ["guest-test", "--check"])
        env = kwargs["env"]
        self.assertIn(env["PROVISION_VM_CONTAINER"], self.running)
        self.assertEqual(env["PROVISION_VM_CONSOLE"], "http://127.0.0.1:4096/")
        config = json.loads(Path(env["PROVISION_VM_COMPOSE_FILE"]).read_text())
        self.assertEqual(config["services"]["qemu"]["ports"], ["127.0.0.1::8006"])
        self.seen.append(config["name"])
        config["volumes"]["storage"]["name"] = "team-vm-work_storage"
        Path(env["PROVISION_VM_COMPOSE_FILE"]).write_text(json.dumps(config))
        if self.interrupt:
            raise KeyboardInterrupt
        return subprocess.CompletedProcess(command, self.test_status)

    def test_presets_and_other_guests_use_qemu_boot_sources(self):
        for args, boot in [(["fedora"], "fedora"),
                           (["custom", "--boot-url", "https://example.org/release.raw.gz"], "https://example.org/release.raw.gz"),
                           (["custom", "--boot-url", "https://example.org/system.qcow2"], "https://example.org/system.qcow2"),
                           (["custom", "--iso", "https://example.org/install.iso"], "https://example.org/install.iso")]:
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(vm.main([*args, "--dry-run"]), 0)
            model = json.JSONDecoder().raw_decode(output.getvalue())[0]
            self.assertEqual(model["services"]["qemu"]["environment"]["BOOT"], boot)
        self.assertEqual(list(self.root.iterdir()), [])

    def fixture(self):
        return vm.main(["fedora", "--name", "work", "--test-command", "guest-test", "--check"])

    def test_test_status_is_propagated_and_operator_data_survives(self):
        self.assertEqual(vm.main(["fedora", "--name", "work"]), 0)
        operator = self.root / ".local/vms/work/compose.json"
        saved = operator.read_bytes()
        for self.test_status in (0, 7):
            self.assertEqual(self.fixture(), self.test_status)
        self.assertEqual(self.cleaned, self.seen)
        self.assertEqual(len(set(self.cleaned)), 2)
        self.assertEqual(self.running, {"team-vm-work"})
        self.assertEqual(operator.read_bytes(), saved)
        self.assertEqual(list((self.root / ".local/vm-tests").iterdir()), [])

    def test_interrupted_test_and_partial_start_are_cleaned(self):
        self.interrupt = True
        with self.assertRaises(KeyboardInterrupt):
            self.fixture()
        self.fail_start = True
        self.assertEqual(self.fixture(), 1)
        self.assertEqual(len(self.cleaned), 2)
        self.assertFalse(self.running)

    def test_cleanup_failure_preserves_config_for_retry(self):
        self.fail_cleanup = True
        self.assertEqual(self.fixture(), 1)
        configs = list(self.root.glob(".local/vm-tests/*/compose.json"))
        self.assertEqual(len(configs), 1)
        config = json.loads(configs[0].read_text())
        self.assertIn(config["name"], self.running)
        self.assertEqual(config["volumes"]["storage"]["name"], config["name"] + "_storage")

    def test_collision_never_triggers_teardown(self):
        self.guard.side_effect = ValueError("belegt")
        self.assertEqual(self.fixture(), 1)
        self.assertFalse(self.cleaned)
        self.assertEqual(list(self.root.iterdir()), [])
