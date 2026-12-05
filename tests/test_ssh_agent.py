"""Exercise the host relay with Unix streams, OpenSSH and workspace entry points."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
from threading import Thread
import time
import unittest
from unittest.mock import Mock, patch


RUNTIME = Path(__file__).resolve().parents[1] / "template/.devenv"
sys.path.insert(0, str(RUNTIME))
from ssh_agent import AgentSocket, Relay
sys.path.pop(0)


@contextmanager
def upstream(path, greeting):
    def handle(connection):
        with connection:
            try:
                connection.sendall(greeting)
                while data := connection.recv(65536):
                    connection.sendall(data)
                connection.sendall(b"finished")
            except OSError:
                pass

    def serve():
        while True:
            try:
                connection, _ = server.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            Thread(target=handle, args=(connection,), daemon=True).start()

    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(path))
        server.listen()
        server.settimeout(0.1)
        thread = Thread(target=serve, daemon=True)
        thread.start()
        try:
            yield path
        finally:
            server.close()
            thread.join(timeout=1)


@unittest.skipIf(os.getuid() == 0, "Host preparation requires a non-root user")
class SSHAgentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="relay-fixture-", dir="/tmp")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = self.root / "checkout"
        self.project.mkdir()
        runtime = patch.dict(os.environ, DEVENV_SSH_AGENT_RUNTIME_DIR=str(self.root))
        runtime.start()
        self.addCleanup(runtime.stop)
        self.relay = self.relay_for(self.project)

    def relay_for(self, project):
        relay = Relay.for_checkout(project)

        def cleanup():
            relay.clear()
            self.wait_for(lambda: not relay.listener.exists(), "Relay did not retire after cleanup")

        self.addCleanup(cleanup)
        return relay

    def wait_for(self, predicate, message, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.05)
        self.fail(message)

    def refresh(self, candidate="", *, relay=None, check=True):
        relay = relay or self.relay
        args = [sys.executable, "-B", "-c",
                "from pathlib import Path; import sys; sys.path.insert(0, sys.argv[1]); "
                "from ssh_agent import Relay; Relay(Path(sys.argv[2])).refresh(sys.argv[3])",
                str(RUNTIME), str(relay.directory), str(candidate)]
        result = subprocess.run(args, text=True, capture_output=True, timeout=10)
        if check:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    @contextmanager
    def connect(self, relay=None):
        relay = relay or self.relay
        fd = os.open(relay.sockets, os.O_DIRECTORY)
        try:
            with socket.socket(socket.AF_UNIX) as stream:
                stream.settimeout(3)
                stream.connect(f"/proc/self/fd/{fd}/{relay.listener.name}")
                with stream.makefile("rb") as reader:
                    yield stream, reader
        finally:
            os.close(fd)

    def test_runtime_directory_rejects_unsafe_paths(self):
        parent = self.root / "unsafe"
        parent.mkdir(mode=0o700)
        parent.chmod(0o777)
        symlink = self.root / "linked"
        symlink.symlink_to(self.root, target_is_directory=True)
        for path in ("relative", self.project, parent, symlink):
            with (self.subTest(path=path), patch.dict(os.environ, DEVENV_SSH_AGENT_RUNTIME_DIR=str(path)),
                  self.assertRaises((OSError, ValueError))):
                Relay.for_checkout(self.project)
        self.relay.sockets.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "Unsafe SSH agent runtime directory"):
            Relay.for_checkout(self.project)
        self.relay.sockets.chmod(0o700)
        self.relay.sockets.rmdir()
        self.relay.sockets.symlink_to(self.root, target_is_directory=True)
        try:
            with self.assertRaisesRegex(ValueError, "Unsafe SSH agent runtime directory"):
                Relay.for_checkout(self.project)
        finally:
            self.relay.sockets.unlink()
            self.relay.sockets.mkdir(mode=0o700)

    def test_runtime_directory_rejects_double_slash_paths_inside_checkout(self):
        child = self.project / "runtime"
        child.mkdir()
        for path in (self.project, child):
            with (self.subTest(path=path), patch.dict(os.environ, DEVENV_SSH_AGENT_RUNTIME_DIR=f"/{path}"),
                  self.assertRaisesRegex(ValueError, "The SSH agent runtime directory must be outside the checkout")):
                Relay.for_checkout(self.project)
        self.assertEqual(list(self.project.iterdir()), [child])
        self.assertEqual(list(child.iterdir()), [])

    def test_switch_keeps_streams_open_and_forwards_concurrent_binary_traffic(self):
        long_parent = self.root / ("long-runtime" * 10)
        long_parent.mkdir(mode=0o700)
        with patch.dict(os.environ, DEVENV_SSH_AGENT_RUNTIME_DIR=str(long_parent)):
            relay = self.relay_for(self.project)
        self.assertGreater(len(os.fsencode(relay.listener)), 107)
        with upstream(self.root / "a.sock", b"A") as old, upstream(self.root / "b.sock", b"B") as new:
            self.refresh(old, relay=relay)
            identity = relay.listener.stat().st_ino
            with self.connect(relay) as (existing, reader):
                self.assertEqual(reader.read(1), b"A")
                self.refresh(new, relay=relay)
                self.assertEqual(relay.listener.stat().st_ino, identity)
                self.assertEqual(relay.listener.stat().st_mode & 0o777, 0o600)
                self.assertEqual(relay.target.stat().st_mode & 0o777, 0o600)

                def exchange(client):
                    payload = (bytes(range(256)) + bytes([client])) * 128
                    with self.connect(relay) as (stream, response):
                        self.assertEqual(response.read(1), b"B")
                        stream.sendall(payload)
                        stream.shutdown(socket.SHUT_WR)
                        self.assertEqual(response.read(), payload + b"finished")

                with ThreadPoolExecutor(max_workers=8) as clients:
                    list(clients.map(exchange, range(8)))
                existing.sendall(b"\x00\xffA\x00")
                existing.shutdown(socket.SHUT_WR)
                self.assertEqual(reader.read(), b"\x00\xffA\x00finished")

    def test_empty_openssh_agent_is_valid_and_relay_cannot_select_itself(self):
        path = self.root / "empty.sock"
        with subprocess.Popen(["ssh-agent", "-D", "-a", str(path)], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as agent:
            try:
                self.wait_for(path.is_socket, "OpenSSH agent did not start")
                self.refresh(path)
                generation = self.relay.read_target()
                alias = self.root / "alias.sock"
                alias.symlink_to(self.relay.listener)
                hardlink = self.root / "hardlink.sock"
                os.link(self.relay.listener, hardlink)
                for target in (self.relay.listener, alias, hardlink, "", self.root / "missing.sock"):
                    self.refresh(target)
                    self.assertEqual(self.relay.read_target(), generation)
                result = subprocess.run(["ssh-add", "-l"], text=True, capture_output=True, timeout=5,
                                        env={**os.environ, "SSH_AUTH_SOCK": str(self.relay.listener)})
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("has no identities", result.stdout)
            finally:
                agent.terminate()

    def test_rebound_socket_requires_explicit_selection_and_retains_existing_stream(self):
        path = self.root / "rebound.sock"
        with upstream(path, b"A"):
            self.refresh(path)
            before = self.relay.read_target()
            with self.connect() as (existing, reader):
                self.assertEqual(reader.read(1), b"A")
                path.unlink()
                with upstream(path, b"B"):
                    with self.connect() as (_, blocked):
                        self.assertEqual(blocked.read(1), b"")
                    self.refresh()
                    self.assertEqual(self.relay.read_target(), before)
                    with self.connect() as (_, blocked):
                        self.assertEqual(blocked.read(1), b"")
                    self.refresh(path)
                    self.assertNotEqual(self.relay.read_target()[0].identity, before[0].identity)
                    with self.connect() as (_, switched):
                        self.assertEqual(switched.read(1), b"B")
                    existing.sendall(b"original")
                    existing.shutdown(socket.SHUT_WR)
                    self.assertEqual(reader.read(), b"originalfinished")

    def test_startup_recovers_stale_listeners_and_serializes_launches(self):
        with (upstream(self.root / "new.sock", b"N") as new,
              upstream(self.root / "preserved.sock", b"P") as preserved):
            self.relay.publish(AgentSocket.observe(preserved))
            self.relay.listener.touch()
            try:
                result = self.refresh(new, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Unsafe SSH agent relay socket", result.stderr)
                self.assertTrue(self.relay.listener.is_file())
                self.assertEqual(self.relay.read_target()[0].path, preserved)
            finally:
                self.relay.listener.unlink()
            with socket.socket(socket.AF_UNIX) as stale:
                stale.bind(str(self.relay.listener))
                self.relay.listener.chmod(0o600)

            def start(_):
                self.refresh(new)
                return self.relay.listener.stat().st_ino

            with ThreadPoolExecutor(max_workers=8) as callers:
                self.assertEqual(len(set(callers.map(start, range(8)))), 1)
            self.assertEqual(self.relay.read_target()[0].path, new)
            with self.connect() as (_, reader):
                self.assertEqual(reader.read(1), b"N")

    def test_retirement_rechecks_the_target_and_restart_keeps_the_directory(self):
        directory = self.relay.sockets.stat().st_ino
        with upstream(self.root / "before.sock", b"A") as old:
            self.refresh(old)
        # A dead upstream must survive the first failed reachability probe.
        time.sleep(1)
        self.assertTrue(self.relay.listener.is_socket())
        selected = self.relay.read_target()
        next_path = self.root / "after.sock"
        with upstream(next_path, b"B") as new:
            self.refresh(new)
            original = self.relay.listener.stat().st_ino
            server = Mock()
            self.assertFalse(self.relay.retire(selected, set(), server, -1))
            server.close.assert_not_called()
            self.assertEqual(self.relay.listener.stat().st_ino, original)
            selection = self.relay.read_target()
            self.assertEqual(selection[0].path, new)
        self.wait_for(lambda: not self.relay.listener.exists(), "Relay with an unreachable target did not retire", 23)
        next_path.unlink()
        with upstream(next_path, b"C") as later:
            self.refresh()
            self.assertFalse(self.relay.listener.exists())
            self.assertEqual(self.relay.read_target(), selection)
            self.refresh(later)
            self.assertEqual(self.relay.sockets.stat().st_ino, directory)
            with self.connect() as (_, reader):
                self.assertEqual(reader.read(1), b"C")

    def test_make_switches_agents_only_on_successful_runtime_entry_and_shutdown(self):
        real_docker = shutil.which("docker")
        shim = self.root / "docker"
        shim.write_text(f"#!{sys.executable}\n"
                        "import os, sys\nfrom pathlib import Path\n"
                        "args = sys.argv[1:]\n"
                        "if args[0] == 'compose' and 'config' in args:\n"
                        "    if Path('workspace.yaml').is_file():\n"
                        "        os.execv(os.environ['TEST_DOCKER'], [os.environ['TEST_DOCKER'], *args])\n"
                        "    if '--images' in args:\n"
                        "        print('fixture-image')\n"
                        "if args[0] == 'ps':\n"
                        "    print('dev')\n"
                        "if any(action in args for action in ('stop', 'down', 'up')):\n"
                        "    sys.exit(int(os.environ['TEST_DOCKER_STATUS']))\n")
        shim.chmod(0o700)

        def make(project, action, agent="", status=0):
            env = {**os.environ, "PATH": f"{self.root}:{os.environ['PATH']}", "DISPLAY": "",
                   "DEVENV_SANDBOX": "off", "DEVENV_DOCKER_SOCKET": "", "SSH_AUTH_SOCK": str(agent),
                   "TEST_DOCKER": real_docker, "TEST_DOCKER_STATUS": str(status)}
            cmd = ["make", "--no-print-directory"] + ([action] if action else [])
            result = subprocess.run(cmd, cwd=project, env=env, text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode == 0, status == 0, result.stdout + result.stderr)
            if status == 0:
                self.assertNotIn("Cannot refresh SSH agent", result.stderr)

        other = self.root / "profile"
        other.mkdir()
        profile_relay = self.relay_for(other)
        self.assertNotEqual(self.relay.directory, profile_relay.directory)
        subprocess.run(["git", "init", "-q", other], check=True)
        (other / ".copier-answers.yml").write_text("project_name: ssh-test\n")
        (other / "workspace.yaml").write_text("version: 1\n")
        (other / "workspace.lock").write_text("version: 1\nlayers: {}\n")
        (self.project / "compose.yaml").write_text("services: {dev: {image: scratch}}\n")
        for project in (self.project, other):
            shutil.copytree(RUNTIME, project / ".devenv", ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copyfile(RUNTIME.parent / "Makefile", project / "Makefile")
        with upstream(self.root / "entry-a.sock", b"A") as first, upstream(self.root / "entry-b.sock", b"B") as second:
            make(other, "prepare")
            self.refresh(first, relay=profile_relay)
            for project, relay, isolated in ((self.project, self.relay, profile_relay), (other, profile_relay, self.relay)):
                with self.subTest(project=project):
                    if project == other:
                        make(project, "down")
                        self.wait_for(lambda: not relay.listener.exists(), "Profile relay did not retire after make down")
                    make(project, "up")
                    self.assertIsNone(relay.read_target())
                    self.assertFalse(relay.listener.exists())
                    for action, target in (("mux", first), ("tmux", second), ("", first),
                                           ("shell", second), ("editor", first), ("up", second)):
                        make(project, action, target)
                        self.assertEqual(relay.read_target()[0].path, target)
                    chosen = relay.read_target()
                    for action in ("prepare", "config", "build", "rebuild"):
                        make(project, action, first)
                        self.assertEqual(relay.read_target(), chosen)
                    make(project, "up", first, status=19)
                    self.assertEqual(relay.read_target(), chosen)
                    make(project, "mux")
                    self.assertEqual(relay.read_target(), chosen)
                    untouched = isolated.read_target()
                    self.assertIsNotNone(untouched)
                    for action in ("stop", "down"):
                        make(project, action, first, status=19)
                        self.assertEqual(relay.read_target()[0].path, second)
                        make(project, action)
                        make(project, action)
                        self.assertIsNone(relay.read_target())
                        self.assertEqual(isolated.read_target(), untouched)
                        make(project, "mux", first)
                        self.assertEqual(relay.read_target()[0].path, first)
                        make(project, "up", second)
