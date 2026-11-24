"""Exercise policy selection and Compose Engine traffic without a Docker daemon."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import socket
from socketserver import ThreadingMixIn, UnixStreamServer
import stat
import subprocess
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "template/.devenv"))
import workspace_sandbox as sandbox
sys.path.pop(0)


class UnixHTTPConnection(HTTPConnection):
    def __init__(self, endpoint):
        super().__init__("docker", timeout=5)
        self.endpoint = endpoint

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.endpoint)


class EngineStub(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def do_GET(self):
        self.send_response_only(200)
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Connection", self.headers.get("Connection", ""))
        self.end_headers()
        self.wfile.write(b"5\r\ncheck\r\n2\r\nok\r\n0\r\n\r\n")

    def do_POST(self):
        if self.headers.get("Upgrade") == "h2c":
            self.send_response_only(101)
            self.send_header("Connection", self.headers["Connection"])
            self.send_header("Upgrade", "h2c")
            self.end_headers()
            self.wfile.write(self.rfile.read(4).upper())
            self.close_connection = True
            return
        request = self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response_only(201)
        self.send_header("Content-Length", str(len(request)))
        self.send_header("Connection", self.headers.get("Connection", ""))
        self.end_headers()
        self.wfile.write(request)


class StubServer(ThreadingMixIn, UnixStreamServer):
    daemon_threads = True


@contextmanager
def engine():
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        path = str(Path(directory, "daemon.sock"))
        with StubServer(path, EngineStub) as server:
            worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
            worker.start()
            try:
                yield path
            finally:
                server.shutdown()
                worker.join()


class WorkspaceSandboxTests(unittest.TestCase):
    def test_selects_only_supported_engine_with_explicit_or_observable_profile(self):
        with (engine() as endpoint, tempfile.TemporaryDirectory() as directory,
              patch.object(sandbox.platform, "system", return_value="Linux"),
              patch.object(sandbox.platform, "machine", return_value="x86_64"),
              patch.object(sandbox, "loaded_profile", return_value=None) as loaded,
              patch.object(sandbox, "installed_profile", return_value=False) as installed,
              patch.object(sandbox, "docker_output") as docker,
              patch.dict(os.environ, clear=True)):
            local = Path(directory)
            self.assertIsNone(sandbox.select("docker", local))
            docker.assert_not_called()
            settings = {"OSType": "linux", "Architecture": "x86_64", "OperatingSystem": "Ubuntu",
                        "SecurityOptions": ["name=apparmor", "name=seccomp,profile=builtin"]}
            docker.side_effect = lambda _, cmd, *_args: "unix://" + endpoint if cmd == "context" else json.dumps(settings)
            (local / "sandbox").write_text("on\n")
            self.assertEqual(sandbox.select("docker", local), sandbox.Sandbox("docker", endpoint))
            os.environ["DEVENV_SANDBOX"] = "off"
            self.assertIsNone(sandbox.select("docker", local))
            os.environ["DEVENV_SANDBOX"] = "auto"
            installed.return_value = True
            self.assertEqual(sandbox.select("docker", local), sandbox.Sandbox("docker", endpoint))
            settings["SecurityOptions"].append("name=rootless")
            self.assertIsNone(sandbox.select("docker", local))
            os.environ["DEVENV_SANDBOX"] = "on"
            with self.assertRaisesRegex(ValueError, "rootful Docker"):
                sandbox.select("docker", local)
            loaded.return_value = False
            with self.assertRaisesRegex(ValueError, "Enforce-Modus laden"):
                sandbox.select("docker", local)

    def test_validates_workspace_security_and_preserves_existing_harmless_options(self):
        selected = sandbox.Sandbox("docker", "/tmp/docker.sock")
        conf = {"security_opt": ["no-new-privileges:true"], "labels": {"project": "keep"}}
        selected.configure(conf)
        self.assertIn("no-new-privileges:true", conf["security_opt"])
        self.assertIn("apparmor=" + sandbox.PROFILE, conf["security_opt"])
        self.assertTrue(conf["security_opt"][-1].endswith("/sandbox/seccomp.json"))
        self.assertIn(sandbox.LABEL, conf["labels"])
        self.assertEqual(conf["environment"]["DEVENV_SANDBOX_PROFILE"], sandbox.PROFILE)
        self.assertEqual(conf["labels"]["project"], "keep")
        for options in ({"pid": "host"}, {"privileged": True}, {"cap_add": ["CAP_SYS_ADMIN"]},
                        {"security_opt": ["systempaths=unconfined"]}, {"security_opt": ["seccomp:custom.json"]}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                selected.configure(options)

    def test_preserves_every_non_proc_mask_including_host_dependent_paths(self):
        defaults = {"MaskedPaths": ["/proc/kcore", "/sys/firmware", "/sys/devices/system/cpu/cpu8/thermal_throttle"],
                    "ReadonlyPaths": ["/proc/sys", "/proc", "/other", "/proc-elsewhere"]}
        self.assertEqual(sandbox.scoped_masks(defaults), {
            "MaskedPaths": defaults["MaskedPaths"][1:], "ReadonlyPaths": ["/other", "/proc-elsewhere"],
        })
        with self.assertRaisesRegex(ValueError, "außerhalb"):
            sandbox.scoped_masks(defaults | {"MaskedPaths": ["/proc/kcore"]})

    def test_adapter_scopes_parallel_creates_and_keeps_other_http_traffic_intact(self):
        with engine() as endpoint:
            selected = sandbox.Sandbox("docker", endpoint)
            masks = {"MaskedPaths": ["/sys/firmware"], "ReadonlyPaths": []}
            policy = (sandbox.POLICY / "seccomp.json").read_text()
            standard = {
                "Image": "dev:fixture",
                "Labels": {"com.docker.compose.project": "test", "com.docker.compose.service": "dev",
                           "com.docker.compose.oneoff": "False", sandbox.LABEL: "value"},
                "HostConfig": {"SecurityOpt": ["apparmor=" + sandbox.PROFILE, "seccomp=" + policy],
                               "Mounts": [{"Source": "/somewhere", "Target": "/workspace", "Type": "bind"}]},
                "NetworkingConfig": {"EndpointsConfig": {"test_default": {"Aliases": ["dev"]}}},
            }
            with (patch.object(sandbox.Sandbox, "default_masks", return_value=masks) as defaults,
                  selected.engine_command(["docker", "compose"], "test",
                                          {"labels": {sandbox.LABEL: "value"}}) as command):
                path = command[2].removeprefix("unix://")
                self.assertEqual(stat.S_IMODE(Path(path).parent.stat().st_mode), 0o700)

                def request_create(document):
                    connection = UnixHTTPConnection(path)
                    try:
                        connection.request("GET", "/v1.47/images/create")
                        response = connection.getresponse()
                        self.assertEqual(response.read(), b"checkok")
                        self.assertEqual(response.getheader("Connection"), "close")
                        connection.request("POST", "/v1.47/containers/create?name=test", json.dumps(document))
                        response = connection.getresponse()
                        return response.status, json.loads(response.read())
                    finally:
                        connection.close()

                with ThreadPoolExecutor(max_workers=2) as pool:
                    for status, forwarded in pool.map(request_create, [standard, standard]):
                        self.assertEqual(status, 201)
                        self.assertEqual(forwarded, standard | {"HostConfig": standard["HostConfig"] | masks})
                defaults.assert_called_once_with("dev:fixture")

                for key, value in (("com.docker.compose.service", "helper"),
                                   ("com.docker.compose.project", "other"),
                                   ("com.docker.compose.oneoff", "True")):
                    other = standard | {"Labels": standard["Labels"] | {key: value}}
                    self.assertEqual(request_create(other), (201, other))
                mismatched = standard | {"Labels": standard["Labels"] | {sandbox.LABEL: "unexpected"},
                                         "Env": ["SECRET=never-log-this"]}
                status, response = request_create(mismatched)
                self.assertEqual(status, 500)
                self.assertNotIn("never-log-this", response["message"])

                with socket.socket(socket.AF_UNIX) as stream:
                    stream.settimeout(5)
                    stream.connect(path)
                    stream.sendall(b"POST /session HTTP/1.1\r\nHost: docker\r\nConnection: Upgrade\r\n"
                                   b"Upgrade: h2c\r\nContent-Length: 0\r\n\r\nlive")
                    with stream.makefile("rb") as wire:
                        response = wire.read()
                self.assertIn(b"101 Switching Protocols", response)
                self.assertTrue(response.endswith(b"LIVE"))
            self.assertFalse(Path(path).exists())

    def test_compose_sees_docker_client_variables_with_the_private_endpoint(self):
        env = {"DOCKER_HOST": "unix:///original.sock", "DOCKER_CONTEXT": "original",
               "DOCKER_TLS": "1", "DOCKER_TLS_VERIFY": "1", "DOCKER_CERT_PATH": "/nonexistent"}
        with engine() as endpoint, tempfile.TemporaryDirectory() as directory:
            compose = Path(directory, "compose.json")
            compose.write_text(json.dumps({"services": {"dev": {
                "image": "scratch", "environment": {key: "${" + key + "}" for key in env},
            }}}))
            args = ["docker", "compose", "-f", str(compose), "config", "--format", "json"]
            selected = sandbox.Sandbox("docker", endpoint)
            with (patch.dict(os.environ, env),
                  selected.engine_command(args, "test", {"labels": {sandbox.LABEL: "value"}}) as command):
                # Docker must select this endpoint without reading the fake
                # client certificate directory in the shared environment.
                actual = subprocess.check_output(
                    [*command[:6], "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], text=True)
                self.assertEqual(actual.strip(), command[2])
                model = json.loads(subprocess.check_output(command, text=True))
                self.assertEqual(model["services"]["dev"]["environment"], env)

    def test_host_verification_uses_dev_even_when_the_container_user_is_overridden(self):
        with patch.object(sandbox.subprocess, "run") as run:
            run.return_value.returncode = 0
            selected = sandbox.Sandbox("docker", "/tmp/docker.sock")
            selected.verify(["docker", "compose"])
        run.assert_called_once_with([
            "docker", "compose", "exec", "-T", "--user", "dev", "dev", sandbox.CHECK, sandbox.PROFILE,
        ])

    def test_editor_checks_the_running_container_and_keeps_portable_mode(self):
        adapter = json.loads((sandbox.POLICY.parent.parent / ".devcontainer/devcontainer.json").read_text())
        self.assertEqual(adapter["remoteUser"], "dev")
        self.assertEqual(adapter["waitFor"], "postStartCommand")
        self.assertEqual(adapter["postStartCommand"], [sandbox.CHECK])
        self.assertEqual(adapter["postAttachCommand"], [sandbox.CHECK])
        self.assertEqual(subprocess.run(["/bin/sh", str(sandbox.POLICY / "check.sh")], env={}).returncode, 0)
