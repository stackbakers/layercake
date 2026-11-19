"""Exercise desktop setup and cleanup without a graphical session or Docker."""
from contextlib import ExitStack
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import yaml


spec = importlib.util.spec_from_file_location(
    "prepare", Path(__file__).resolve().parents[1] / "template/.devenv/prepare.py"
)
prepare = importlib.util.module_from_spec(spec)
runtime = Path(spec.origin).parent
with patch.object(sys, "path", [str(runtime), *sys.path]):
    spec.loader.exec_module(prepare)


run_subprocess = subprocess.run
XAUTH_RECORD = b"0100 0004 686f7374 0002 3130 0003 4d4954 0004 74657374\n"


def xauth_fixture(command, **kwargs):
    if command[0] != "xauth":
        return run_subprocess(command, **kwargs)
    if command[1] == "nlist":
        return subprocess.CompletedProcess(command, 0, stdout=XAUTH_RECORD)
    Path(command[2]).write_bytes(kwargs["input"])
    return subprocess.CompletedProcess(command, 0)


@unittest.skipIf(os.getuid() == 0, "Host preparation requires a non-root user")
class DesktopPreparationTests(unittest.TestCase):
    def wait_for_relay_cleanup(self, relay):
        socket_path = relay / "X0"
        deadline = time.monotonic() + 5
        while (socket_path.exists() or (relay / "Xauthority").exists()) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(socket_path.exists())
        self.assertFalse((relay / "Xauthority").exists())

    def test_legacy_cookie_path_is_masked_by_compose_before_entrypoint(self):
        config = yaml.safe_load((runtime / "compose.yaml").read_text())
        volumes = config["services"]["dev"]["volumes"]
        self.assertIn({"type": "tmpfs", "target": "/workspace/.local/desktop",
                       "read_only": True}, volumes)

    def test_prepare_mounts_available_ssh_agent_automatically(self):
        with tempfile.TemporaryDirectory() as temporary, socket.socket(socket.AF_UNIX) as agent:
            local = Path(temporary)
            agent_path = local / "agent.sock"
            agent.bind(str(agent_path))
            agent.listen()
            with patch.dict(os.environ, {"SSH_AUTH_SOCK": str(agent_path)}, clear=True):
                prepare.prepare(local)
                dev = json.loads((local / "compose.json").read_text())["services"]["dev"]
                self.assertEqual(dev["environment"], {"SSH_AUTH_SOCK": "/run/host-ssh-agent"})
                self.assertEqual(dev["volumes"], [prepare.bind(agent_path, "/run/host-ssh-agent")])

            with patch.dict(os.environ, {"SSH_AUTH_SOCK": str(local / "missing.sock")}, clear=True):
                prepare.prepare(local)
                dev = json.loads((local / "compose.json").read_text())["services"]["dev"]
                self.assertEqual(dev["environment"], {})
                self.assertEqual(dev["volumes"], [])

    def test_forwarded_x11_relay_bridges_the_ssh_listener(self):
        with tempfile.TemporaryDirectory() as temporary:
            local = Path(temporary)
            override = local / "compose.json"
            with socket.socket(socket.AF_INET) as upstream:
                upstream.bind(("127.0.0.1", 0))
                upstream.listen()
                upstream.settimeout(5)
                number = upstream.getsockname()[1] - 6000
                with (
                    patch.object(prepare.Path, "cwd", return_value=local),
                    patch.dict(os.environ, {"DISPLAY": f"localhost:{number}.1"}, clear=True),
                    patch.object(prepare.subprocess, "run", side_effect=xauth_fixture) as xauth,
                ):
                    prepare.prepare(local)
                    dev = json.loads(override.read_text())["services"]["dev"]
                    mounts = {mount["target"]: mount for mount in dev["volumes"]}
                    relay = Path(mounts["/tmp/.X11-unix"]["source"])
                    self.assertFalse(relay.exists())
                    self.assertEqual(dev["environment"], {
                        "DISPLAY": ":0.1", "XAUTHORITY": "/run/devenv-x11/Xauthority"})
                    self.assertTrue(mounts["/tmp/.X11-unix"]["read_only"])
                    self.assertEqual(mounts["/run/devenv-x11"]["source"], str(relay))
                    xauth.assert_called_once_with(["xauth", "nlist", f"unix:{number}.1"],
                                                  capture_output=True, check=True)
                    prepare.prepare(local, start_relay=True)
                    self.addCleanup(relay.parent.rmdir)
                    self.addCleanup(shutil.rmtree, relay)
                    self.addCleanup(self.wait_for_relay_cleanup, relay)
                    self.assertEqual((relay / "Xauthority").read_bytes(), bytes.fromhex(
                        "ffff 0004 686f7374 0001 30 0003 4d4954 0004 74657374"))
                    with socket.socket(socket.AF_UNIX) as client:
                        client.settimeout(5)
                        client.connect(str(relay / "X0"))
                        client.sendall(b"x11 request")
                        server, _ = upstream.accept()
                        with server:
                            server.settimeout(5)
                            self.assertEqual(server.recv(32), b"x11 request")
                            server.sendall(b"x11 response")
                            self.assertEqual(client.recv(32), b"x11 response")

            self.wait_for_relay_cleanup(relay)

    def test_ssh_reconnect_replaces_the_relay_without_changing_compose(self):
        with tempfile.TemporaryDirectory() as temporary:
            local = Path(temporary)
            self.addCleanup(os.umask, os.umask(0o077))
            with (
                socket.create_server(("127.0.0.1", 0)) as first,
                socket.create_server(("127.0.0.1", 0)) as second,
                patch.object(prepare.Path, "cwd", return_value=local),
                patch.dict(os.environ, {}, clear=True),
                patch.object(prepare.subprocess, "run", side_effect=xauth_fixture) as xauth,
            ):
                first.settimeout(5)
                second.settimeout(5)
                os.environ["DISPLAY"] = f"localhost:{first.getsockname()[1] - 6000}.0"
                prepare.prepare(local, start_relay=True)
                override = local / "compose.json"
                before = override.read_bytes()
                relay = prepare.desktop_directory(os.getuid()) / "ssh"
                self.addCleanup(relay.parent.rmdir)
                self.addCleanup(shutil.rmtree, relay)
                self.addCleanup(self.wait_for_relay_cleanup, relay)
                path = relay / "X0"
                directory_inode = relay.stat().st_ino
                socket_inode = path.stat().st_ino
                prepare.prepare(local, start_relay=True)
                self.assertEqual(path.stat().st_ino, socket_inode)

                with socket.socket(socket.AF_UNIX) as old_client:
                    old_client.settimeout(5)
                    old_client.connect(str(path))
                    old_client.sendall(b"first")
                    old_server, _ = first.accept()
                    with old_server:
                        old_server.settimeout(5)
                        self.assertEqual(old_server.recv(32), b"first")
                        os.environ["DISPLAY"] = f"localhost:{second.getsockname()[1] - 6000}.0"
                        new_record = XAUTH_RECORD.replace(b"74657374", b"6e657874")
                        xauth.side_effect = lambda command, **kwargs: (
                            subprocess.CompletedProcess(command, 0, stdout=new_record)
                            if command[0] == "xauth" else run_subprocess(command, **kwargs))
                        prepare.prepare(local, start_relay=True)
                        self.assertEqual(override.read_bytes(), before)
                        self.assertEqual(relay.stat().st_ino, directory_inode)
                        self.assertNotEqual(path.stat().st_ino, socket_inode)
                        self.assertEqual(old_server.recv(1), b"")
                        self.assertEqual(old_client.recv(1), b"")

                with socket.socket(socket.AF_UNIX) as new_client:
                    new_client.settimeout(5)
                    new_client.connect(str(path))
                    new_client.sendall(b"second")
                    new_server, _ = second.accept()
                    with new_server:
                        new_server.settimeout(5)
                        self.assertEqual(new_server.recv(32), b"second")
                self.assertTrue((relay / "Xauthority").read_bytes().endswith(b"next"))

            self.wait_for_relay_cleanup(relay)
            self.assertEqual(relay.stat().st_ino, directory_inode)

    def test_relay_limits_pending_clients_and_releases_idle_slots(self):
        with tempfile.TemporaryDirectory() as temporary:
            local = Path(temporary)
            relay = local / "ssh"
            relay.mkdir(mode=0o700)
            path = relay / "X0"
            forward = prepare.x11_forward
            with socket.create_server(("127.0.0.1", 0)) as upstream:
                upstream.settimeout(10)
                address, port = upstream.getsockname()
                with forward.lock(relay):
                    forward.start(relay, address, port, forward.listener_inode(address, port))
                with ExitStack() as clients:
                    def connect():
                        client = clients.enter_context(socket.socket(socket.AF_UNIX))
                        client.settimeout(10)
                        client.connect(str(path))
                        return client

                    pending = [connect() for _ in range(forward.MAX_CONNECTIONS)]
                    overflow = connect()
                    overflow.settimeout(forward.CLIENT_TIMEOUT / 2)
                    self.assertEqual(overflow.recv(1), b"")
                    self.assertEqual(pending[-1].recv(1), b"")

                    active = connect()
                    active.sendall(b"after timeout")
                    server, _ = upstream.accept()
                    with server:
                        server.settimeout(5)
                        self.assertEqual(server.recv(32), b"after timeout")
            self.wait_for_relay_cleanup(relay)

    def test_compose_targets_run_project_prepare_prerequisites(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            shutil.copytree(runtime, project / ".devenv")
            shutil.copyfile(runtime.parent / "Makefile", project / "Makefile")
            (project / "project.mk").write_text(
                "prepare: generated.conf\n"
                "generated.conf:\n"
                "\t@printf 'generated\\n' > $@\n"
            )
            docker = project / "docker"
            docker.write_text(
                '#!/bin/sh\n'
                'test -s generated.conf || exit 1\n'
                'case " $* " in\n'
                '  *" config --images "*) echo dev-image ;;\n'
                'esac\n'
            )
            docker.chmod(0o700)
            env = dict(os.environ, DISPLAY="", SSH_AUTH_SOCK="",
                       DEVENV_DOCKER_SOCKET="", PATH=f"{project}:{os.environ['PATH']}")
            for target in ("up", "build", "rebuild", "config"):
                with self.subTest(target=target):
                    (project / "generated.conf").unlink(missing_ok=True)
                    result = subprocess.run(["make", target], cwd=project, env=env,
                                            capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_cleanup_follows_running_mounts_instead_of_the_prepared_override(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            legacy_desktop = project / ".local/desktop"
            legacy_desktop.mkdir(parents=True)
            legacy_cookie = legacy_desktop / "Xauthority"
            legacy_cookie.write_bytes(b"old-cookie")
            self.addCleanup(os.chdir, Path.cwd())
            self.addCleanup(os.umask, os.umask(0o077))
            os.chdir(project)

            override = project / ".local/compose.json"
            with (
                patch.dict(os.environ, {"DISPLAY": ":99"}, clear=True),
                patch.object(prepare.Path, "is_socket", return_value=True),
                patch.object(prepare.subprocess, "run", side_effect=xauth_fixture),
                patch.object(prepare.x11_forward, "listener_inode", return_value=None),
            ):
                prepare.run("prepare", [])
                dev = json.loads(override.read_text())["services"]["dev"]
                desktop_mount = next(mount for mount in dev["volumes"]
                                     if mount["target"] == "/run/devenv-x11")
                credentials = Path(desktop_mount["source"])
                cookie = credentials / "Xauthority"
                self.addCleanup(credentials.rmdir)
                self.addCleanup(cookie.unlink, missing_ok=True)
                self.assertFalse(credentials.is_relative_to(project))
                self.assertEqual(credentials.stat().st_mode & 0o777, 0o700)
                self.assertEqual(cookie.read_bytes(), b"ffff" + XAUTH_RECORD[4:])
                self.assertTrue(legacy_cookie.is_file())
                self.assertTrue(desktop_mount["read_only"])

                for display in ("", "localhost:10.0"):
                    with self.subTest(display=display):
                        prepare.run("prepare", [])
                        self.assertTrue(cookie.is_file())
                        legacy_cookie.write_bytes(b"old-cookie")
                        with patch.dict(os.environ, {"DISPLAY": display}):
                            prepare.run("prepare", [])
                        self.assertTrue(legacy_cookie.is_file())
                        self.assertTrue(cookie.is_file())
                        dev = json.loads(override.read_text())["services"]["dev"]
                        self.assertEqual(dev["volumes"], [])
                        self.assertNotIn("XAUTHORITY", dev["environment"])

                        for mounted in (legacy_desktop, credentials, None):
                            mounts = ([{"Type": "bind", "Source": str(mounted)}] if mounted else [])
                            legacy_cookie.write_bytes(b"old-cookie")
                            cookie.write_bytes(b"new-cookie")
                            with patch.object(prepare.subprocess, "check_output",
                                              side_effect=["dev-id\n", json.dumps(mounts)]):
                                prepare.cleanup_x11(["docker", "compose"])
                            self.assertEqual(legacy_cookie.exists(), mounted == legacy_desktop)
                            self.assertEqual(cookie.exists(), mounted == credentials)

    def test_make_cleans_up_only_after_successful_up(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            shutil.copytree(runtime, project / ".devenv")
            legacy_cookie = project / ".local/desktop/Xauthority"
            legacy_cookie.parent.mkdir(parents=True)
            legacy_cookie.write_bytes(b"old-cookie")
            docker = project / "docker"
            docker.write_text(
                '#!/bin/sh\n'
                'case " $* " in\n'
                '  *" config --images "*) echo dev-image ;;\n'
                '  *" up "*) echo "$UP_ID" >> starts; exit "$UP_STATUS" ;;\n'
                '  *" ps --quiet dev "*) echo dev-id ;;\n'
                '  *" inspect --format "*)\n'
                '    if [ "$UP_ID" = first ]; then\n'
                '      touch cleanup-started\n'
                '      while [ ! -e cleanup-release ]; do sleep 0.02; done\n'
                '    fi\n'
                '    echo "[]" ;;\n'
                'esac\n'
            )
            docker.chmod(0o700)
            env = dict(os.environ, DISPLAY="", SSH_AUTH_SOCK="",
                       DEVENV_DOCKER_SOCKET="", UP_STATUS="0", UP_ID="",
                       PATH=f"{project}:{os.environ['PATH']}")
            make = ["make", "-f", ".devenv/devenv.mk"]
            subprocess.run([*make, "config", "build"], cwd=project, env=env, check=True)
            self.assertTrue(legacy_cookie.is_file())
            failed = subprocess.run([*make, "up"], cwd=project, env=dict(env, UP_STATUS="1"),
                                    capture_output=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertTrue(legacy_cookie.is_file())
            starts = project / "starts"
            starts.write_text("")
            release = project / "cleanup-release"
            with subprocess.Popen([*make, "up"], cwd=project, env=dict(env, UP_ID="first")) as first:
                try:
                    deadline = time.monotonic() + 5
                    while not (project / "cleanup-started").exists():
                        if first.poll() is not None or time.monotonic() >= deadline:
                            self.fail("The first start did not reach cookie cleanup")
                        time.sleep(0.02)
                    # Starting a second invocation while cleanup is in flight must
                    # leave the first process in control of the project files.
                    with (project / ".local/compose.lock").open("r+") as lock:
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    with subprocess.Popen([*make, "up"], cwd=project,
                                          env=dict(env, UP_ID="second")) as second:
                        try:
                            with self.assertRaises(subprocess.TimeoutExpired):
                                second.wait(timeout=0.2)
                            self.assertEqual(starts.read_text().splitlines(), ["first"])
                        finally:
                            release.touch()
                        self.assertEqual(second.wait(timeout=10), 0)
                    self.assertEqual(first.wait(timeout=10), 0)
                finally:
                    release.touch()
            self.assertFalse(legacy_cookie.exists())
            self.assertEqual(starts.read_text().splitlines(), ["first", "second"])
