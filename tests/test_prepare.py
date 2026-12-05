"""Exercise desktop setup and cleanup without a graphical session or Docker."""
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
spec.loader.exec_module(prepare)
runtime = Path(spec.origin).parent
sys.path.insert(0, str(runtime))
from ssh_agent import MOUNT, SOCKET, Relay
sys.path.pop(0)


@unittest.skipIf(os.getuid() == 0, "Host preparation requires a non-root user")
class DesktopPreparationTests(unittest.TestCase):
    def test_legacy_cookie_path_is_masked_by_compose_before_entrypoint(self):
        config = yaml.safe_load((runtime / "compose.yaml").read_text())
        volumes = config["services"]["dev"]["volumes"]
        self.assertIn({"type": "tmpfs", "target": "/workspace/.local/desktop",
                       "read_only": True}, volumes)
        self.assertIn({"type": "tmpfs", "target": "/run/devenv-ssh-x11",
                       "tmpfs": {"mode": 0o1777}}, volumes)

    def test_cookie_extraction_ignores_tempdir_inside_workspace(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)

            def xauth(command, **kwargs):
                if command[1] == "nlist":
                    return subprocess.CompletedProcess(command, 0, stdout=b"0100 fixture\n")
                cookie = Path(command[2])
                self.assertFalse(cookie.is_relative_to(project))
                self.assertEqual(cookie.parent.stat().st_mode & 0o777, 0o700)
                cookie.write_bytes(kwargs["input"])
                return subprocess.CompletedProcess(command, 0)

            with (
                patch.dict(os.environ, TMPDIR=str(project)),
                patch.object(tempfile, "tempdir", str(project)),
                patch.object(prepare.Path, "cwd", return_value=project),
                patch.object(prepare.subprocess, "run", side_effect=xauth),
            ):
                self.assertEqual(prepare.x11_cookie(":0"), b"ffff fixture\n")

    def test_prepare_keeps_the_ssh_agent_mount_stable_without_activating_a_relay(self):
        with tempfile.TemporaryDirectory() as temporary, socket.socket(socket.AF_UNIX) as agent:
            parent = Path(temporary)
            project = parent / ("much-longer-checkout-" * 10)
            project.mkdir()
            agent_path = parent / "fixture.sock"
            agent.bind(str(agent_path))
            agent.listen()
            with (patch.dict(os.environ, {"DEVENV_DOCKER_SOCKET": "", "DEVENV_SSH_AGENT_RUNTIME_DIR": str(parent)},
                             clear=True), patch.object(Path, "cwd", return_value=project)):
                relay = Relay.for_checkout(project)
                self.assertEqual(relay.directory.stat().st_mode & 0o777, 0o700)
                self.assertEqual(relay.sockets.stat().st_mode & 0o777, 0o700)
                self.assertLess(len(os.fsencode(relay.listener)), 108)
                for agent in ("", agent_path, parent / "missing.sock"):
                    with patch.dict(os.environ, SSH_AUTH_SOCK=str(agent)):
                        prepare.prepare(project)
                    dev = json.loads((project / "compose.json").read_text())["services"]["dev"]
                    self.assertEqual(dev["environment"], {"SSH_AUTH_SOCK": str(MOUNT / SOCKET)})
                    self.assertEqual(dev["volumes"], [prepare.bind(relay.sockets, str(MOUNT))])
                self.assertEqual(list(relay.directory.iterdir()), [relay.sockets])
                self.assertEqual(list(relay.sockets.iterdir()), [])

    def test_standard_runtime_maps_socket_and_kvm_with_supplementary_groups(self):
        with tempfile.TemporaryDirectory() as directory, socket.socket(socket.AF_UNIX) as sock:
            path = Path(directory, "docker.sock")
            sock.bind(str(path))
            with (patch.dict(os.environ, {"DOCKER_HOST": "unix://" + str(path)}, clear=True),
                  patch.object(Path, "is_char_device", return_value=True),
                  patch.object(prepare, "KVM_DEVICE", path)):
                settings = prepare.host_settings()
            self.assertIn(prepare.bind(path, "/var/run/docker.sock", read_only=False), settings["volumes"])
            self.assertEqual(settings["devices"], ["/dev/kvm:/dev/kvm"])
            self.assertEqual(settings["group_add"], [str(path.stat().st_gid)])

    def test_prepare_uses_selected_docker_context(self):
        with tempfile.TemporaryDirectory() as directory, socket.socket(socket.AF_UNIX) as sock:
            endpoint = Path(directory, "selected.sock")
            sock.bind(str(endpoint))
            for variables in ({}, {"DOCKER_CONTEXT": "selected", "DOCKER_HOST": "tcp://unused"}):
                with (self.subTest(variables=variables),
                      patch.dict(os.environ, variables, clear=True),
                      patch.object(prepare.subprocess, "check_output",
                                   return_value=f"unix://{endpoint}\n") as inspect):
                    settings = prepare.host_settings("docker-wrapper")
                    inspect.assert_called_once_with(
                        ["docker-wrapper", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
                        text=True)
                    self.assertIn(prepare.bind(endpoint, "/var/run/docker.sock", read_only=False),
                                  settings["volumes"])

    def test_project_compose_command_and_generated_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            shutil.copytree(runtime, project / ".devenv")
            shutil.copyfile(runtime.parent / "Makefile", project / "Makefile")
            (project / "compose.yaml").touch()
            (project / "project.mk").write_text(
                "COMPOSE += -f generated.yaml\n"
                "config export: generated.yaml\n"
                "generated.yaml: prepare\n"
                "\ttest -s .local/compose.json && touch $@\n"
                "export: prepare\n"
                "\tprintf payload | $(COMPOSE) config --no-interpolate\n"
                "down: COMPOSE += -p isolated\n"
            )
            docker = project / "docker"
            docker.write_text(
                '#!/bin/sh\n'
                'case "$*" in\n'
                '  *"config --no-interpolate") test -f generated.yaml && test "$(cat)" = payload ;;\n'
                '  *"config --quiet") test -f generated.yaml ;;\n'
                '  *"-p isolated down") ;;\n'
                '  *) exit 1 ;;\n'
                'esac\n'
            )
            docker.chmod(0o700)
            env = dict(os.environ, DISPLAY="localhost:10.0", SSH_AUTH_SOCK="",
                       DEVENV_DOCKER_SOCKET="", PATH=f"{project}:{os.environ['PATH']}")
            subprocess.run(["make", "-j2", "config", "export", "down"], cwd=project,
                           env=env, check=True)

    def test_legacy_start_uses_up_prerequisites_compose_options_and_environment(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            project = parent / "checkout"
            project.mkdir()
            shutil.copytree(runtime, project / ".devenv")
            shutil.copyfile(runtime.parent / "Makefile", project / "Makefile")
            (project / "compose.yaml").touch()
            (project / "start-only.yaml").touch()
            generated = project / "generated.yaml"
            launches = project / "launches"
            entries = project / "entries"
            (project / "project.mk").write_text(
                "COMPOSE += -f generated.yaml\n"
                "up: COMPOSE += -f start-only.yaml\n"
                "up: export SSH_AUTH_SOCK := /tmp/start-only.sock\n"
                "up: generated.yaml\n"
                "generated.yaml: prepare\n"
                "\ttest -s .local/compose.json && touch $@\n"
            )
            docker = parent / "docker"
            docker.write_text(
                '#!/bin/sh\nset -eu\n'
                'case " $* " in\n'
                '  *" config --images "*) test -f generated.yaml; echo fixture-image ;;\n'
                '  *" up "*) test -f generated.yaml; printf "%s|%s\\n" "$*" "$SSH_AUTH_SOCK" >> launches ;;\n'
                '  *" exec "*) printf "%s|%s\\n" "$*" "$SSH_AUTH_SOCK" >> entries ;;\n'
                'esac\n'
            )
            docker.chmod(0o700)
            env = dict(os.environ, PATH=f"{parent}:{os.environ['PATH']}", DISPLAY="", SSH_AUTH_SOCK="",
                       DEVENV_DOCKER_SOCKET="", DEVENV_SSH_AGENT_RUNTIME_DIR=str(parent))
            for entry in ([], ["mux"], ["tmux"], ["shell"], ["up"], ["editor"]):
                with self.subTest(entry=entry):
                    generated.unlink(missing_ok=True)
                    launches.unlink(missing_ok=True)
                    entries.unlink(missing_ok=True)
                    result = subprocess.run(["make", "--no-print-directory", *entry], cwd=project,
                                            env=env, capture_output=True, text=True, timeout=10)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertTrue(generated.is_file())
                    startup, = launches.read_text().splitlines()
                    self.assertIn("-f start-only.yaml", startup)
                    self.assertTrue(startup.endswith("|/tmp/start-only.sock"), startup)
                    interactive = entry not in (["up"], ["editor"])
                    self.assertEqual("--no-recreate" in startup, interactive)
                    if interactive:
                        terminal, = entries.read_text().splitlines()
                        self.assertNotIn("start-only.yaml", terminal)
                        self.assertTrue(terminal.endswith("|"), terminal)
                    else:
                        self.assertFalse(entries.exists())

            launches.unlink()
            for entry in ("mux", "tmux", "shell"):
                subprocess.run([sys.executable, ".devenv/prepare.py", entry, "docker", "compose", "-f", "compose.yaml"],
                               cwd=project, env=env, check=True, timeout=10)
            self.assertFalse(launches.exists())
            self.assertEqual(len(entries.read_text().splitlines()), 3)

    def test_forwarding_paths_are_literal_and_allow_project_exports(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            (project / ".devenv").mkdir()
            shutil.copyfile(runtime / "devenv.mk", project / ".devenv/devenv.mk")
            shutil.copyfile(runtime.parent / "Makefile", project / "Makefile")
            variables = "SSH_AUTH_SOCK", "DEVENV_SSH_AGENT_RUNTIME_DIR"
            paths = ["/tmp/agent-$literal", "/tmp/runtime-$literal"]
            unset = {name: value for name, value in os.environ.items() if name not in variables}
            env = {**unset, **dict(zip(variables, paths))}
            makefile = project / "project.mk"
            probe = "inspect:\n\t@printenv " + " ".join(variables) + "\n"
            makefile.write_text(probe)

            def inspect(*args, environment=env):
                return subprocess.check_output(["make", "--no-print-directory", "inspect", *args],
                                               cwd=project, env=environment, text=True).splitlines()

            self.assertEqual(inspect(), paths)
            makefile.write_text("export SSH_AUTH_SOCK := /tmp/project-$$agent\n"
                                "export DEVENV_SSH_AGENT_RUNTIME_DIR := /tmp/project-$$runtime\n" + probe)
            self.assertEqual(inspect(), ["/tmp/project-$agent", "/tmp/project-$runtime"])
            self.assertEqual(inspect(environment=unset), ["/tmp/project-$agent", "/tmp/project-$runtime"])
            self.assertEqual(inspect(*(f"{name}={path}" for name, path in zip(variables, paths))), paths)
            makefile.write_text("export SSH_AUTH_SOCK ?= /tmp/default-$$agent\n"
                                "export DEVENV_SSH_AGENT_RUNTIME_DIR ?= /tmp/default-$$runtime\n" + probe)
            self.assertEqual(inspect(environment=unset), ["/tmp/default-$agent", "/tmp/default-$runtime"])
            self.assertEqual(inspect(), paths)

    def test_workspace_make_prepares_only_for_explicit_project_prerequisites(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            shutil.copytree(runtime, project / ".devenv")
            shutil.copyfile(runtime.parent / "Makefile", project / "Makefile")
            (project / "workspace.yaml").touch()
            commands = project / "actions"
            python = project / "python3"
            python.write_text('#!/bin/sh\nprintf "%s\\n" "$2" >> "$ACTION_LOG"\n')
            python.chmod(0o700)
            env = dict(os.environ, PATH=f"{project}:{os.environ['PATH']}", ACTION_LOG=str(commands))
            subprocess.run(["make", "up", "rebuild", "config", "build"], cwd=project, env=env, check=True)
            self.assertEqual(commands.read_text().splitlines(), ["up", "rebuild", "config", "build"])

            commands.unlink()
            (project / "project.mk").write_text(
                "config: generated.yaml\ngenerated.yaml: prepare\n\ttouch $@\n")
            subprocess.run(["make", "-j2", "config"], cwd=project, env=env, check=True)
            self.assertEqual(commands.read_text().splitlines(), ["prepare", "config"])
            self.assertTrue((project / "generated.yaml").is_file())

    def test_ssh_x11_is_set_per_exec_and_uses_the_effective_compose_config(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            with patch.object(Path, "cwd", return_value=project):
                staging = prepare.legacy_editor_directory(os.getuid())
            self.addCleanup(shutil.rmtree, staging, ignore_errors=True)
            shutil.copytree(runtime, project / ".devenv")
            (project / "compose.yaml").touch()
            (project / "host.yaml").write_text("services:\n  dev:\n    network_mode: host\n")
            shutil.copyfile(runtime.parent / "Makefile", project / "Makefile")
            docker = project / "docker"
            docker.write_text(
                f"#!{sys.executable}\n"
                "import json, os, sys\n"
                "from pathlib import Path\n"
                "args = sys.argv[1:]\n"
                "if 'config' in args and '--images' in args:\n"
                "    print('dev-image')\n"
                "if 'config' in args and '--format' in args:\n"
                "    mode = 'host' if 'host.yaml' in args else 'bridge'\n"
                "    print(json.dumps({'services': {'dev': {'network_mode': mode}}}))\n"
                "if 'ps' in args:\n"
                "    print('dev-id')\n"
                "if args[:2] == ['inspect', '--format']:\n"
                "    print('[]')\n"
                "if 'exec' in args and '-T' in args:\n"
                "    Path(Path(args[-1]).name).write_bytes(sys.stdin.buffer.read())\n"
                "elif 'exec' in args:\n"
                "    with open('sessions', 'a') as log:\n"
                "        log.write(json.dumps(args[args.index('exec') + 1:]) + '\\n')\n"
            )
            docker.chmod(0o700)
            xauth = project / "xauth"
            xauth.write_text(
                '#!/bin/sh\n'
                'case "$1" in\n'
                '  nlist) if [ -z "$MISSING_X11" ]; then printf "0100 %s\\n" "$2"; fi ;;\n'
                '  -f) cat > "$2" ;;\n'
                'esac\n'
            )
            xauth.chmod(0o700)
            env = dict(os.environ, DISPLAY="localhost:10.0", SSH_AUTH_SOCK="",
                       DEVENV_DOCKER_SOCKET="", PATH=f"{project}:{os.environ['PATH']}")
            make = ["make"]
            compose = "COMPOSE=docker compose -f compose.yaml -f .local/compose.json -f host.yaml"

            def run(*args, **overrides):
                subprocess.run([*make, *args], cwd=project, env=dict(env, **overrides), check=True,
                               stdout=subprocess.DEVNULL)

            override = project / ".local/compose.json"
            run(compose, "tmux", TERM="unknown-client", DEVENV_TERM="", COLORTERM="truecolor")
            before = override.read_bytes()
            dev = json.loads(before)["services"]["dev"]
            self.assertEqual(dev["environment"], {"SSH_AUTH_SOCK": str(MOUNT / SOCKET)})
            self.assertEqual([mount["target"] for mount in dev["volumes"]], [str(MOUNT)])
            paths = [f"/run/devenv-ssh-x11/Xauthority-{os.getuid()}-{number}"
                     for number in (10, 11)]
            first, second = (project / Path(path).name for path in paths)
            self.assertEqual(first.read_bytes(), b"ffff unix:10.0\n")
            run(compose, "config", DISPLAY="localhost:11.0")
            self.assertFalse(second.exists())
            run(compose, "shell", DISPLAY="localhost:11.0", DEVENV_TERM="vt100", COLORTERM="")
            run(compose, "editor", DISPLAY="localhost:12.0")
            self.assertEqual(override.read_bytes(), before)
            self.assertFalse(staging.exists())
            self.assertFalse((project / "editor-x11").exists())
            self.assertEqual(first.read_bytes(), b"ffff unix:10.0\n")
            self.assertEqual(second.read_bytes(), b"ffff unix:11.0\n")
            sessions = [json.loads(line) for line in (project / "sessions").read_text().splitlines()]
            tmux = ["dev", "tmux", "new-session", "-A", "-s", "dev"]
            self.assertEqual(sessions, [
                ["-e", "DISPLAY=localhost:10.0", "-e", f"XAUTHORITY={paths[0]}",
                 "-e", "TERM=xterm-256color", "-e", "COLORTERM=truecolor", *tmux],
                ["-e", "DISPLAY=localhost:11.0", "-e", f"XAUTHORITY={paths[1]}", "-e", "TERM=vt100",
                 "dev", "sh", "-c", 'exec "$SHELL" -i'],
            ])
            # An update drops the old mount before cleaning its host cookies.
            staging.mkdir(mode=0o700)
            old_cookie = staging / "editor-localhost:12.0"
            old_cookie.write_bytes(b"old cookie")
            override.write_text(json.dumps({"services": {"dev": {"volumes": [
                prepare.bind(staging, "/run/devenv-editor-cookies")
            ]}}}))
            run("config")
            self.assertEqual(override.read_bytes(), before)
            self.assertTrue(old_cookie.is_file())
            run("editor")
            self.assertFalse(old_cookie.exists())

            run("tmux", DISPLAY="localhost:13.0", TERM="", DEVENV_TERM="", COLORTERM="")
            self.assertEqual(json.loads((project / "sessions").read_text().splitlines()[-1]),
                             ["-e", "TERM=xterm-256color", *tmux])

    def test_entrypoint_registers_a_shell_at_a_custom_installation_path(self):
        adapter = json.loads((runtime.parent / ".devcontainer/devcontainer.json").read_text())
        profile = adapter["customizations"]["vscode"]["settings"]["terminal.integrated.profiles.linux"]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            libexec = root / "libexec"
            (libexec / "shell-custom").mkdir(parents=True, mode=0o700)
            installed = libexec / "editor-shell"
            installed.write_text((runtime / "prepare.py").read_text()
                                 .replace("/usr/local/libexec/devenv", str(libexec)))
            installed.chmod(0o755)
            shell = root / "opt/tools/bin/bash"
            shell.parent.mkdir(parents=True)
            shell.symlink_to("/bin/bash")
            entrypoint = (runtime / "entrypoint.sh").read_text().replace(
                "/usr/local/libexec/devenv", str(libexec)
            )
            env = dict(os.environ, HOME=str(root), SHELL=str(shell), DEVENV_EDITOR_SHELL=str(shell))
            subprocess.run(["sh", "-c", entrypoint, "entrypoint", "true"], env=env, check=True)
            paths = [Path(path.replace("/usr/local/libexec/devenv", str(libexec))
                          .replace("${containerEnv:SHELL}", str(shell)))
                     for path in profile["Development"]["path"]]
            launcher = next(path for path in paths if os.access(path, os.X_OK))
            self.assertEqual(launcher.name, "bash")
            self.assertEqual(launcher.resolve(), installed)
            result = subprocess.run([launcher, "-c", "exit 23"], env=env)
            self.assertEqual(result.returncode, 23)

    def test_standard_shell_launchers_are_executable_before_container_start(self):
        adapter = json.loads((runtime.parent / ".devcontainer/devcontainer.json").read_text())
        profile = adapter["customizations"]["vscode"]["settings"]["terminal.integrated.profiles.linux"]
        for variant in ("debian", "alpine"):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory() as temporary:
                libexec = Path(temporary) / "libexec"
                libexec.mkdir()
                installed = libexec / "editor-shell"
                installed.write_text((runtime / "prepare.py").read_text()
                                     .replace("/usr/local/libexec/devenv", str(libexec)))
                installed.chmod(0o755)
                dockerfile = (runtime / f"Dockerfile.{variant}").read_text()
                setup = dockerfile.split("RUN set -eu; \\\n", 1)[1].split("\nCOPY", 1)[0]
                setup = setup.replace("/usr/local/libexec/devenv", str(libexec))
                setup = setup.replace("install -d -o dev", "install -d")
                subprocess.run(["sh", "-ec", setup], check=True)
                profile_path = profile["Development"]["path"][0]
                launcher = Path(profile_path.replace("/usr/local/libexec/devenv", str(libexec))
                                .replace("${containerEnv:SHELL}", "/bin/bash"))
                self.assertEqual(launcher.name, "bash")
                self.assertEqual(launcher.resolve(), installed)
                env = dict(os.environ, DEVENV_EDITOR_SHELL="/bin/bash")
                result = subprocess.run([launcher, "-c", "exit 23"], env=env)
                self.assertEqual(result.returncode, 23)

    def test_editor_does_not_import_the_ssh_display(self):
        adapter = json.loads((runtime.parent / ".devcontainer/devcontainer.json").read_text())
        self.assertNotIn("${localEnv:DISPLAY}", json.dumps(adapter))
        env = {"DISPLAY": "localhost:10.0", "SHELL": "/bin/bash"}
        with patch.dict(os.environ, env, clear=True), patch.object(os, "execv") as execv:
            prepare.editor_shell(["-c", "exit 23"])
            execv.assert_called_once_with("/bin/bash", ["/bin/bash", "-c", "exit 23"])
            self.assertNotIn("XAUTHORITY", os.environ)

    def test_editor_recovers_local_x11_cookie_from_a_different_host_uid(self):
        with tempfile.TemporaryDirectory() as temporary:
            session = Path(temporary)
            host_cookie = prepare.DESKTOP_AUTHORITY
            with (
                patch.dict(os.environ, DISPLAY=":77", XAUTHORITY=str(host_cookie),
                           DEVENV_EDITOR_SHELL="/bin/bash"),
                patch.object(prepare, "SESSION_X11", session),
                patch.object(Path, "is_socket", return_value=True),
                patch.object(os, "access", side_effect=lambda path, mode: path != host_cookie),
                patch.object(Path, "read_bytes", side_effect=PermissionError),
                patch.object(prepare.subprocess, "run",
                             return_value=subprocess.CompletedProcess([], 0, b"cookie")) as read,
            ):
                with patch.object(os, "execv") as execv:
                    prepare.editor_shell(["-c", "exit 23"])
                    self.assertEqual(read.call_args.args[0][-1], str(host_cookie))
                    execv.assert_called_once_with("/bin/bash", ["/bin/bash", "-c", "exit 23"])
                    self.assertEqual(os.environ["DISPLAY"], ":77")
                    self.assertEqual(os.environ["XAUTHORITY"], str(session / "desktop-:77"))
            self.assertEqual((session / "desktop-:77").read_bytes(), b"cookie")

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

            def xauth(command, **kwargs):
                if command[1] == "nlist":
                    return subprocess.CompletedProcess(command, 0, stdout=b"0100 test-cookie\n")
                Path(command[2]).write_bytes(kwargs["input"])
                return subprocess.CompletedProcess(command, 0)

            override = project / ".local/compose.json"
            with (
                patch.dict(os.environ, {"DISPLAY": ":99", "DEVENV_DOCKER_SOCKET": ""}, clear=True),
                patch.object(prepare.Path, "is_socket", lambda path: path == Path("/tmp/.X11-unix/X99")),
                patch.object(prepare.subprocess, "run", side_effect=xauth),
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
                self.assertEqual(cookie.read_bytes(), b"ffff test-cookie\n")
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
                        self.assertEqual([mount["target"] for mount in dev["volumes"]], [str(MOUNT)])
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
            (project / "compose.yaml").touch()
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
