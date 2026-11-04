"""Exercise session lifecycle without sudo or changing system files/users.

The socket listener and privilege drop are stand-ins. Real permissions and
forwarding still require the Docker-host integration checks in README.md.
"""
import os
from pathlib import Path
import shlex
import socket
import subprocess
import tempfile
import time
import unittest


SOURCE = Path(__file__).resolve().parents[1] / "template/infra/docker-session.sh"


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="docker-session-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source_socket = self.root / "host.sock"
        self.target_socket = self.root / "proxy.sock"
        self.listener = socket.socket(socket.AF_UNIX)
        self.listener.bind(str(self.source_socket))
        self.addCleanup(self.listener.close)
        user_file = self.root / "user"
        import pwd
        user_file.write_text(pwd.getpwuid(os.getuid()).pw_name)
        script = SOURCE.read_text().replace("/var/run/docker-host.sock", str(self.source_socket))
        script = script.replace("/var/run/docker.sock", str(self.target_socket))
        script = script.replace("/etc/dev-user", str(user_file))
        self.script = self.root / "session.sh"
        self.script.write_text(script)
        self.fake_tool("setpriv", "import os,sys\nos.execvp(sys.argv[4],sys.argv[4:])\n")
        self.fake_tool("socat", "import os,socket,sys,time\n"
                       "path=sys.argv[1].split(':',1)[1].split(',')[0]\n"
                       "listener=socket.socket(socket.AF_UNIX); listener.bind(path)\n"
                       "time.sleep(float(os.environ.get('FAKE_PROXY_LIFETIME','30')))\n")
        self.env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}")

    def fake_tool(self, name, body):
        import sys
        path = self.root / name
        path.write_text(f"#!{sys.executable}\n" + body)
        path.chmod(0o755)

    def start(self, command):
        process = subprocess.Popen(["sh", str(self.script), "sh", "-c", command],
                                   env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(self.stop_if_running, process)
        return process

    @staticmethod
    def stop_if_running(process):
        if process.poll() is None:
            process.terminate()
            try:
                process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()

    def wait_for_socket(self, process):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if self.target_socket.exists():
                return
            if process.poll() is not None:
                self.fail(process.communicate()[1].decode())
            time.sleep(0.02)
        self.fail("Proxy did not start")

    def test_command_exit_status_and_socket_cleanup(self):
        process = self.start("exit 7")
        process.communicate(timeout=5)
        self.assertEqual(process.returncode, 7)
        self.assertFalse(self.target_socket.exists())
        self.assertTrue(self.source_socket.exists())

    def test_shutdown_terminates_command_and_proxy(self):
        pid_file = self.root / "child.pid"
        process = self.start(f"echo $$ > {shlex.quote(str(pid_file))}; exec sleep 30")
        self.wait_for_socket(process)
        deadline = time.monotonic() + 3
        while not pid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        child_pid = int(pid_file.read_text())
        process.terminate()
        process.communicate(timeout=5)
        self.assertEqual(process.returncode, 143)
        self.assertFalse(self.target_socket.exists())
        with self.assertRaises(ProcessLookupError):
            os.kill(child_pid, 0)

    def test_proxy_failure_terminates_session(self):
        self.env["FAKE_PROXY_LIFETIME"] = "0.4"
        process = self.start("sleep 30")
        _, stderr = process.communicate(timeout=5)
        self.assertEqual(process.returncode, 143)
        self.assertIn(b"unerwartet beendet", stderr)
        self.assertFalse(self.target_socket.exists())

    def test_missing_host_socket_fails_before_command(self):
        self.listener.close()
        self.source_socket.unlink()
        marker = self.root / "command-ran"
        process = self.start(f"touch {shlex.quote(str(marker))}")
        _, stderr = process.communicate(timeout=5)
        self.assertEqual(process.returncode, 1)
        self.assertIn(b"Docker-Host-Socket fehlt", stderr)
        self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
