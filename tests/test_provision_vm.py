import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "template/.agents/skills/provision-vm/scripts/provision-vm.py"
spec = importlib.util.spec_from_file_location("provision_vm", SCRIPT)
vm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vm)


class ProvisionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.calls = []
        self.host = {"OSType": "linux", "Architecture": "x86_64"}
        self.containers = []
        self.volumes = []
        self.up_status = 0
        self.connection_error = False
        self.labels = {}
        self.endpoint = "unix:///var/run/docker.sock"

    def fake_run(self, command, **kwargs):
        self.calls.append(command)
        args = command[1:]
        output = ""
        if args == ["context", "inspect"]:
            output = json.dumps([{"Endpoints": {"docker": {"Host": self.endpoint}}}])
        elif args[:1] == ["info"]:
            if self.connection_error:
                return subprocess.CompletedProcess(command, 1, "", "daemon unavailable")
            output = json.dumps(self.host)
        elif args[:2] == ["container", "ls"]:
            output = "\n".join(json.dumps({"Names": item}) for item in self.containers)
        elif args[:2] == ["container", "inspect"]:
            output = json.dumps([{"Config": {"Labels": self.labels}}])
        elif args[:2] == ["volume", "ls"]:
            output = "\n".join(self.volumes)
        elif args[:2] == ["volume", "inspect"]:
            output = json.dumps([{"Labels": self.labels}])
        elif args[-2:] == ["up", "-d"]:
            path = Path(args[args.index("-f") + 1])
            self.assertTrue(path.is_file())
            config = json.loads(path.read_text())
            service = config["services"]["qemu"]
            self.assertEqual(service["ports"], ["127.0.0.1:8006:8006"])
            self.assertEqual(service["volumes"], ["storage:/storage"])
            self.assertNotIn("privileged", service)
            return subprocess.CompletedProcess(command, self.up_status, "", "")
        elif args not in (["compose", "version"], ["network", "ls", "--format", "{{.Name}}"]):
            raise AssertionError(f"Unexpected Docker call: {command}")
        return subprocess.CompletedProcess(command, 0, output, "")

    def run_vm(self, *args, project="test"):
        self.stderr = io.StringIO()
        with patch.object(vm, "__file__", str(self.root / ".agents/skills/provision-vm/scripts/provision-vm.py")), \
                patch.dict(vm.os.environ, {} if project is None else {"COMPOSE_PROJECT_NAME": project}, clear=True), \
                patch.object(vm.subprocess, "run", side_effect=self.fake_run), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(self.stderr):
            return vm.main(list(args))

    def test_explicit_iso_is_persisted_and_cannot_replace_existing_vm(self):
        url = "https://releases.ubuntu.com/26.04.1/ubuntu-26.04.1-desktop-amd64.iso"
        self.assertEqual(self.run_vm("ubuntu", "--iso", url), 0)
        path = self.root / ".local/vms/ubuntu/compose.json"
        self.assertEqual(json.loads(path.read_text())["services"]["qemu"]["environment"]["BOOT"], url)
        self.assertEqual(self.run_vm("ubuntu"), 1)
        self.assertEqual(json.loads(path.read_text())["services"]["qemu"]["environment"]["BOOT"], url)

    def test_iso_rejects_credentials_and_non_https_sources(self):
        for value in ("http://example.org/os.iso", "https://user:secret@example.org/os.iso",
                      "https://example.org/os.iso?token=secret", "file:///tmp/os.iso"):
            with self.subTest(value=value), self.assertRaises(SystemExit):
                self.run_vm("ubuntu", "--iso", value, "--dry-run")
        self.assertEqual(self.calls, [])

    def test_dry_run_has_no_side_effects_or_docker_requirement(self):
        self.assertEqual(self.run_vm("ubuntu", "--dry-run"), 0)
        self.assertEqual(self.calls, [])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_repeated_provision_preserves_saved_configuration(self):
        self.assertEqual(self.run_vm("ubuntu"), 0)
        path = self.root / ".local/vms/ubuntu/compose.json"
        first = path.stat().st_mtime_ns
        self.assertEqual(self.run_vm("ubuntu"), 0)
        self.assertEqual(path.stat().st_mtime_ns, first)
        self.assertEqual(len([call for call in self.calls if call[-2:] == ["up", "-d"]]), 2)

    def test_changed_configuration_is_rejected_without_docker_actions(self):
        self.assertEqual(self.run_vm("ubuntu"), 0)
        self.calls.clear()
        self.assertEqual(self.run_vm("ubuntu", "--ram", "8G"), 1)
        self.assertEqual(self.calls, [])

    def test_foreign_container_is_not_replaced(self):
        self.containers = ["test-vm-ubuntu"]
        self.assertEqual(self.run_vm("ubuntu"), 1)
        self.assertFalse((self.root / ".local/vms/ubuntu/compose.json").exists())

    def test_orphan_volume_is_not_adopted(self):
        self.volumes = ["test-vm-ubuntu_storage"]
        self.assertEqual(self.run_vm("ubuntu"), 1)
        self.assertFalse((self.root / ".local/vms/ubuntu/compose.json").exists())

    def test_foreign_volume_is_rejected_even_with_saved_configuration(self):
        self.assertEqual(self.run_vm("ubuntu"), 0)
        self.volumes = ["test-vm-ubuntu_storage"]
        self.calls.clear()
        self.assertEqual(self.run_vm("ubuntu"), 1)
        self.assertFalse(any(call[-2:] == ["up", "-d"] for call in self.calls))

    def test_missing_daemon_and_unsupported_architecture_do_not_write_config(self):
        self.connection_error = True
        self.assertEqual(self.run_vm("ubuntu"), 1)
        self.connection_error = False
        self.host["Architecture"] = "aarch64"
        self.assertEqual(self.run_vm("ubuntu"), 1)
        self.assertFalse((self.root / ".local").exists())

    def test_remote_daemon_is_rejected_before_provisioning(self):
        self.endpoint = "ssh://remote.example"
        self.assertEqual(self.run_vm("ubuntu"), 1)
        self.assertFalse((self.root / ".local").exists())

    def test_owned_resources_are_reused(self):
        self.assertEqual(self.run_vm("ubuntu"), 0)
        self.containers = ["test-vm-ubuntu"]
        self.volumes = ["test-vm-ubuntu_storage"]
        self.labels = {"com.docker.compose.project": "test-vm-ubuntu",
                       "com.docker.compose.service": "qemu",
                       "com.docker.compose.volume": "storage"}
        self.assertEqual(self.run_vm("ubuntu"), 0)

    def test_device_or_port_failure_keeps_configuration_for_retry(self):
        self.up_status = 1
        self.assertEqual(self.run_vm("ubuntu"), 1)
        self.assertTrue((self.root / ".local/vms/ubuntu/compose.json").exists())
        self.assertFalse(any("rm" in call or "down" in call for call in self.calls))
        self.up_status = 0
        self.assertEqual(self.run_vm("ubuntu"), 0)

    def test_invalid_inputs_fail_before_side_effects(self):
        for args in (("ubuntu", "--name", "../bad"), ("ubuntu", "--port", "65536"),
                     ("ubuntu", "--cpus", "0"), ("ubuntu", "--disk", "bad"), ("not-an-os",)):
            with self.subTest(args=args), self.assertRaises(SystemExit):
                self.run_vm(*args)
        self.assertEqual(self.calls, [])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_long_project_names_from_environment_and_env_file_are_accepted(self):
        long_name = "a" * 64
        self.assertEqual(self.run_vm("ubuntu", "--dry-run", project=long_name), 0)
        (self.root / ".env").write_text(f"COMPOSE_PROJECT_NAME={long_name}\n")
        self.assertEqual(self.run_vm("ubuntu", "--dry-run", project=None), 0)
        self.assertEqual(self.calls, [])
        self.assertFalse((self.root / ".local").exists())

    def test_invalid_project_names_are_reported_without_traceback(self):
        for project in ("", "../bad", "UPPER", "-invalid"):
            with self.subTest(project=project):
                self.assertEqual(self.run_vm("ubuntu", "--dry-run", project=project), 1)
                self.assertTrue(self.stderr.getvalue().startswith("Fehler:"))
                self.assertNotIn("Traceback", self.stderr.getvalue())
        self.assertEqual(self.calls, [])
        self.assertEqual(list(self.root.iterdir()), [])

    def concurrent_provision(self, second_os, wait_for_completion=False):
        first_checked = threading.Event()
        second_checked = threading.Event()
        first_started = threading.Event()
        release_first = threading.Event()
        first_finished = threading.Event()
        statuses = {}
        errors = []

        def daemon_check():
            # Both calls have checked the previously nonexistent config before
            # either is allowed to save it, reproducing the original race.
            if threading.current_thread().name == "first":
                first_checked.set()
                if not second_checked.wait(5):
                    raise AssertionError("Second invocation did not reach daemon check")
            else:
                second_checked.set()
                ready = first_finished if wait_for_completion else first_started
                if not ready.wait(5):
                    raise AssertionError("First invocation did not reach expected state")

        def run(command, **kwargs):
            first_started.set()
            if not release_first.wait(5):
                raise AssertionError("Compose invocation was not released")
            return self.fake_run(command, **kwargs)

        def invoke(os_name):
            role = threading.current_thread().name
            try:
                statuses[role] = vm.main([os_name, "--name", "shared"])
            except Exception as error:
                errors.append(error)
            finally:
                if role == "first":
                    first_finished.set()

        with patch.object(vm, "__file__", str(self.root / ".agents/skills/provision-vm/scripts/provision-vm.py")), \
                patch.dict(vm.os.environ, {"COMPOSE_PROJECT_NAME": "test"}, clear=True), \
                patch.object(vm, "ensure_daemon", side_effect=daemon_check), \
                patch.object(vm, "ensure_resources"), \
                patch.object(vm.subprocess, "run", side_effect=run), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            first = threading.Thread(target=invoke, args=("ubuntu",), name="first", daemon=True)
            second = threading.Thread(target=invoke, args=(second_os,), name="second", daemon=True)
            first.start()
            try:
                self.assertTrue(first_checked.wait(5))
                second.start()
                self.assertTrue(first_started.wait(5))
                if wait_for_completion:
                    release_first.set()
                second.join(5)
                self.assertFalse(second.is_alive())
                self.assertEqual(statuses.get("second"), 1)
            finally:
                release_first.set()
                first.join(5)
                if second.ident is not None:
                    second.join(5)
            self.assertFalse(first.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(statuses, {"first": 0, "second": 1})
        config = json.loads((self.root / ".local/vms/shared/compose.json").read_text())
        self.assertEqual(config["services"]["qemu"]["environment"]["BOOT"], "ubuntu")
        self.assertEqual(len(self.calls), 1)

    def test_concurrent_conflicting_request_cannot_overwrite_active_start(self):
        self.concurrent_provision("debian")

    def test_concurrent_identical_request_cannot_start_same_vm_twice(self):
        self.concurrent_provision("ubuntu")

    def test_config_is_rechecked_when_other_request_finishes_before_lock(self):
        self.concurrent_provision("debian", wait_for_completion=True)


if __name__ == "__main__":
    unittest.main()
