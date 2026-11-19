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


@unittest.skipIf(os.getuid() == 0, "Host preparation requires a non-root user")
class DesktopPreparationTests(unittest.TestCase):
    def track_editor_staging(self, project):
        with patch.object(prepare.Path, "cwd", return_value=project):
            staging = prepare.editor_directory(os.getuid())
        self.addCleanup(shutil.rmtree, staging, ignore_errors=True)
        return staging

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

    def test_compose_targets_run_project_prepare_prerequisites(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            shutil.copytree(runtime, project / ".devenv")
            shutil.copyfile(runtime.parent / "Makefile", project / "Makefile")
            (project / "compose.yaml").touch()
            (project / "project.mk").write_text(
                "prepare: generated.conf\n"
                "generated.conf:\n"
                "\t@printf 'generated\\n' > $@\n"
                "up config: generated.mount\n"
                ".PHONY: generated.mount\n"
                "GENERATED_NETWORK ?= host\n"
                "generated.mount:\n"
                "\t@printf 'services: {dev: {network_mode: %s}}\\n' $(GENERATED_NETWORK) > $@\n"
            )
            docker = project / "docker"
            docker.write_text(
                '#!/bin/sh\n'
                'test -s generated.conf || exit 1\n'
                'overlay=${GENERATED_FILE:-generated.mount}\n'
                'case " $* " in\n'
                '  *"$overlay "*) test -s "$overlay" || exit 1 ;;\n'
                'esac\n'
                'case " $* " in\n'
                '  *" config --no-env-resolution "*)\n'
                '    mode=host\n'
                '    if grep -qs "network_mode: bridge" "$overlay"; then mode=bridge; fi\n'
                '    printf \'{"services":{"dev":{"network_mode":"%s"}}}\\n\' "$mode" ;;\n'
                '  *" config --format json "*) cat .local/compose.json ;;\n'
                '  *" config --images "*) test -s generated.mount || exit 1; echo dev-image ;;\n'
                'esac\n'
            )
            docker.chmod(0o700)
            env = dict(os.environ, DISPLAY="", SSH_AUTH_SOCK="",
                       DEVENV_DOCKER_SOCKET="", PATH=f"{project}:{os.environ['PATH']}")
            staging = self.track_editor_staging(project)
            local = project / ".local"
            local.mkdir()
            mount = prepare.bind(staging, str(prepare.EDITOR_COOKIE_STAGE))
            cached = {"services": {"dev": {"volumes": [mount]}}}
            compose = "COMPOSE=docker compose -f compose.yaml -f .local/compose.json -f generated.mount"
            for goals in (["up"], ["editor"], ["build"], ["rebuild"], ["config"],
                          ["prepare", "config"], ["-j2", "prepare", "config"]):
                with self.subTest(goals=goals):
                    (project / "generated.conf").unlink(missing_ok=True)
                    (project / "generated.mount").unlink(missing_ok=True)
                    command = ["make", *goals]
                    if goals[-1] in ("up", "editor", "config"):
                        prepare.write_override(local, cached)
                        command.append(compose)
                    result = subprocess.run(command, cwd=project, env=env,
                                            capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    if goals[-1] == "config":
                        dev = json.loads((local / "compose.json").read_text())["services"]["dev"]
                        self.assertEqual(dev["volumes"], [mount])

            # A stale generated input may be readable before its recipe replaces it.
            (project / "generated.mount").write_text("services: {dev: {network_mode: bridge}}\n")
            prepare.write_override(local, cached)
            result = subprocess.run(["make", "prepare", "config", compose], cwd=project, env=env,
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            dev = json.loads((local / "compose.json").read_text())["services"]["dev"]
            self.assertEqual(dev["volumes"], [mount])
            self.assertFalse((local / "devenv-editor-stage").exists())

            legacy = local / "editor-stage"
            legacy.write_text(str(staging))
            legacy.chmod(0o600)
            (local / "compose.json").unlink()
            subprocess.run(["make", "config", compose], cwd=project, env=env, check=True,
                           stdout=subprocess.DEVNULL)
            dev = json.loads((local / "compose.json").read_text())["services"]["dev"]
            self.assertEqual(dev["volumes"], [mount])
            self.assertFalse(legacy.exists())

            legacy.write_text("project marker\n")
            legacy.chmod(0o600)
            for overlay, compose_path, generator_prerequisite in (
                ("generated.mount", "generated.mount", ""),
                ("generated.mount", "$(CURDIR)/generated.mount", ""),
                ("generated(ssh).yaml", "generated(ssh).yaml", ""),
                ("generated.mount", "generated.mount", "prepare"),
            ):
                (project / "project.mk").write_text(
                    f"COMPOSE += -f '{compose_path}'\n"
                    "prepare: generated.conf\n"
                    "generated.conf:\n\t@printf 'generated\\n' > $@\n"
                    f"config: export\nexport: prepare {overlay}\n"
                    "\t$(COMPOSE) --profile config config --format json > .local/export.json\n"
                    f"{overlay}: {generator_prerequisite}\n"
                    "\ttest -z '$^' || test -s .local/compose.json\n"
                    "\t@printf 'services: {dev: {network_mode: %s}}\\n' $(GENERATED_NETWORK) > '$@'\n"
                )
                if generator_prerequisite:
                    (project / overlay).unlink(missing_ok=True)
                    (local / "compose.json").unlink()
                    result = subprocess.run(["make", "-j2", "export", "GENERATED_NETWORK=host"],
                                            cwd=project, env=dict(env, GENERATED_FILE=overlay),
                                            capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertNotIn("Circular", result.stderr)
                for mode, expected in (("host", [mount]), ("bridge", [])):
                    for goals in (["prepare", "config"], ["-j2", "export"]):
                        with self.subTest(overlay=compose_path, generator=generator_prerequisite,
                                          generated_network=mode, goals=goals):
                            (project / overlay).unlink(missing_ok=True)
                            prepare.write_override(local, cached)
                            result = subprocess.run(["make", *goals, f"GENERATED_NETWORK={mode}"],
                                                    cwd=project, env=dict(env, GENERATED_FILE=overlay),
                                                    capture_output=True, text=True)
                            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                            self.assertNotIn("Circular", result.stderr)
                            exported = json.loads((local / "export.json").read_text())["services"]["dev"]
                            self.assertEqual(exported["volumes"], expected)
                            self.assertEqual(legacy.read_text(), "project marker\n")

    def test_ssh_x11_is_set_per_exec_and_uses_the_effective_compose_config(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            staging = self.track_editor_staging(project)
            shutil.copytree(runtime, project / ".devenv")
            (project / "compose.yaml").touch()
            (project / "host.yaml").write_text("services:\n  dev:\n    network_mode: host\n")
            (project / "project.mk").write_text(
                "config: project-config\n"
                "project-config: prepare\n"
                "\t$(COMPOSE) config --format json dev > .local/export.json\n"
            )
            docker = project / "docker"
            docker.write_text(
                f"#!{sys.executable}\n"
                "import json, os, sys\n"
                "from pathlib import Path\n"
                "args = sys.argv[1:]\n"
                "override = Path('.local/compose.json')\n"
                "volumes = json.loads(override.read_text())['services']['dev']['volumes']\n"
                "stage = next((Path(v['source']) for v in volumes"
                " if v['target'] == '/run/devenv-editor-cookies'), None)\n"
                "if 'config' in args and '--images' in args:\n"
                "    print('dev-image')\n"
                "if 'config' in args and '--format' in args:\n"
                "    mode = 'host' if 'host.yaml' in args else 'bridge'\n"
                "    print(json.dumps({'services': {'dev': {'network_mode': mode, 'volumes': volumes}}}))\n"
                "running = Path('running-dev')\n"
                "if 'ps' in args:\n"
                "    if os.environ.get('DOCKER_OFFLINE'):\n"
                "        sys.exit(1)\n"
                "    if running.exists():\n"
                "        print('dev-id')\n"
                "if args[:2] == ['inspect', '--format']:\n"
                "    source = running.read_text()\n"
                "    print(json.dumps([{'Type': 'bind', 'Source': source, 'RW': False,"
                " 'Destination': '/run/devenv-editor-cookies'}] if source else []))\n"
                "if 'up' in args:\n"
                "    running.write_text(str(stage) if stage else '')\n"
                "    with Path('starts').open('a') as log:\n"
                "        print('up', file=log)\n"
                "if 'down' in args:\n"
                "    running.unlink()\n"
                "if 'exec' in args and '-T' in args:\n"
                "    if args[-1] == 'editor-x11':\n"
                "        if os.environ.get('FAIL_EDITOR_EXEC'):\n"
                "            sys.exit(1)\n"
                "        display = next(a.split('=', 1)[1] for a in args if a.startswith('DEVENV_EDITOR_DISPLAY='))\n"
                "        authority = Path(f'editor-{display}')\n"
                "        if stage and (stage / authority).is_file():\n"
                "            authority.write_bytes((stage / authority).read_bytes())\n"
                "        else:\n"
                "            authority.unlink(missing_ok=True)\n"
                "    else:\n"
                "        Path(Path(args[-1]).name).write_bytes(sys.stdin.buffer.read())\n"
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
            make = ["make", "-f", ".devenv/devenv.mk", "-f", "project.mk"]
            compose = "COMPOSE=docker compose -f compose.yaml -f .local/compose.json -f host.yaml"

            def run(*args, **overrides):
                subprocess.run([*make, *args], cwd=project, env=dict(env, **overrides), check=True,
                               stdout=subprocess.DEVNULL)

            override = project / ".local/compose.json"
            run(compose, "tmux")
            before = override.read_bytes()
            self.assertEqual(json.loads(before)["services"]["dev"]["environment"], {})
            self.assertEqual(json.loads(before)["services"]["dev"]["volumes"], [])
            paths = [f"/run/devenv-ssh-x11/Xauthority-{os.getuid()}-{number}"
                     for number in (10, 11)]
            first, second = (project / Path(path).name for path in paths)
            self.assertEqual(first.read_bytes(), b"ffff unix:10.0\n")
            run(compose, "config", DISPLAY="localhost:11.0")
            self.assertFalse(second.exists())
            run(compose, "shell", DISPLAY="localhost:11.0")
            run(compose, "editor", DISPLAY="localhost:12.0")
            with_stage = override.read_bytes()
            self.assertEqual(json.loads(with_stage)["services"]["dev"]["volumes"],
                             [prepare.bind(staging, str(prepare.EDITOR_COOKIE_STAGE))])
            run(compose, "editor", DISPLAY="localhost:13.0")
            self.assertEqual(override.read_bytes(), with_stage)
            run(compose, "up", DISPLAY="localhost:14.0")
            self.assertEqual(override.read_bytes(), with_stage)
            for target in ("prepare", "config", "up"):
                with self.subTest(target=target):
                    run(compose, target, DISPLAY="")
                    self.assertEqual(override.read_bytes(), with_stage)
            starts = project / "starts"
            starts_before = starts.read_bytes()
            staging.chmod(0o755)
            try:
                with self.assertRaises(subprocess.CalledProcessError):
                    run(compose, "up", DISPLAY="")
                self.assertEqual(starts.read_bytes(), starts_before)
            finally:
                staging.chmod(0o700)
            # A maintainer container sees the same Compose project, but its
            # own /dev/shm cannot see the Docker host's cookie directory.
            moved = staging.with_name(staging.name + "-host")
            staging.rename(moved)
            try:
                run(compose, "config", DISPLAY="", DOCKER_OFFLINE="1")
                self.assertEqual(override.read_bytes(), with_stage)
                run(compose, "up", DISPLAY="")
                self.assertEqual(override.read_bytes(), with_stage)
            finally:
                moved.rename(staging)
            self.assertEqual(first.read_bytes(), b"ffff unix:10.0\n")
            self.assertEqual(second.read_bytes(), b"ffff unix:11.0\n")
            editor_cookie = staging / "editor-localhost:12.0"
            self.assertEqual(editor_cookie.read_bytes(), b"ffff unix:12.0\n")
            self.assertEqual(editor_cookie.stat().st_mode & 0o777, 0o600)
            self.assertEqual(staging.stat().st_mode & 0o777, 0o700)
            self.assertEqual((project / editor_cookie.name).read_bytes(), editor_cookie.read_bytes())
            self.assertTrue((staging / "editor-localhost:13.0").exists())
            sessions = [json.loads(line) for line in (project / "sessions").read_text().splitlines()]
            tmux = ["dev", "tmux", "new-session", "-A", "-s", "dev"]
            self.assertEqual(sessions, [
                ["-e", "DISPLAY=localhost:10.0", "-e", f"XAUTHORITY={paths[0]}", *tmux],
                ["-e", "DISPLAY=localhost:11.0", "-e", f"XAUTHORITY={paths[1]}",
                 "dev", "sh", "-c", 'exec "$SHELL" -i'],
            ])
            with self.assertRaises(subprocess.CalledProcessError):
                run(compose, "editor", DISPLAY="localhost:12.0", MISSING_X11="1", FAIL_EDITOR_EXEC="1")
            self.assertFalse(editor_cookie.exists())
            self.assertTrue((project / editor_cookie.name).exists())
            run(compose, "editor", DISPLAY="localhost:12.0", MISSING_X11="1")
            self.assertFalse((project / editor_cookie.name).exists())
            self.assertTrue((staging / "editor-localhost:13.0").exists())

            run(compose, "down", DISPLAY="")
            self.assertTrue((staging / "editor-localhost:13.0").exists())
            run(compose, "up", DISPLAY="")
            self.assertEqual(override.read_bytes(), before)
            self.assertFalse((staging / "editor-localhost:13.0").exists())

            # Upgrade from v4.0.3 and start headless from the same project.
            run(compose, "editor", DISPLAY="localhost:13.0")
            self.assertEqual(override.read_bytes(), with_stage)
            desktop_cookie = staging / "editor-:0"
            desktop_cookie.write_bytes(b"old desktop cookie")
            starts_before = starts.read_bytes()
            with self.subTest(network="bridge", stage_mode=0o755):
                staging.chmod(0o755)
                try:
                    with self.assertRaises(subprocess.CalledProcessError):
                        run("up", DISPLAY="")
                    self.assertEqual(starts.read_bytes(), starts_before)
                finally:
                    staging.chmod(0o700)
            for goals in (("prepare",), ("config",), ("project-config",),
                          ("prepare", "config"), ("-j2", "prepare", "config")):
                with self.subTest(goals=goals):
                    exported = project / ".local/export.json"
                    exported.unlink(missing_ok=True)
                    override.write_bytes(with_stage)
                    run(*goals, DISPLAY="", DOCKER_OFFLINE="1")
                    self.assertEqual(override.read_bytes(), before)
                    if goals[-1] != "prepare":
                        self.assertEqual(json.loads(exported.read_text())["services"]["dev"]["volumes"], [])
            run("up", DISPLAY="")
            self.assertEqual(override.read_bytes(), before)
            self.assertFalse(desktop_cookie.exists())

            run("tmux", DISPLAY="localhost:13.0")
            self.assertEqual(json.loads((project / "sessions").read_text().splitlines()[-1]), tmux)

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
                env = dict(os.environ, DEVENV_EDITOR_DISPLAY="", DEVENV_EDITOR_SHELL="/bin/bash")
                result = subprocess.run([launcher, "-c", "exit 23"], env=env)
                self.assertEqual(result.returncode, 23)

    def test_editor_restores_only_its_display_and_keeps_shell_arguments(self):
        adapter = json.loads((runtime.parent / ".devcontainer/devcontainer.json").read_text())
        self.assertNotIn("DISPLAY", adapter["remoteEnv"])
        self.assertNotIn("XAUTHORITY", adapter["remoteEnv"])
        profile = adapter["customizations"]["vscode"]["settings"]["terminal.integrated.profiles.linux"]
        executable, custom, generic, fallback = [p.replace("${containerEnv:SHELL}", "/bin/bash")
                                                  for p in profile["Development"]["path"]]
        self.assertEqual(fallback, "/bin/bash")
        self.assertEqual(Path(executable).name, "bash")
        self.assertEqual(Path(custom).name, "bash")
        for variant in ("debian", "alpine"):
            dockerfile = (runtime / f"Dockerfile.{variant}").read_text()
            self.assertIn(f"COPY --chmod=0755 prepare.py {generic}", dockerfile)
        self.assertFalse(Path(executable).is_relative_to(prepare.SESSION_X11))
        self.assertEqual(adapter["waitFor"], "postStartCommand")
        action = adapter["postStartCommand"][-1]
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            stage, session = project / "stage", project / "session"
            stage.mkdir()
            session.mkdir()
            display = "[::1]:12.0"
            env = {key: value.replace("${localEnv:DISPLAY}", display)
                   .replace("${containerEnv:SHELL}", "/bin/bash")
                   for key, value in adapter["remoteEnv"].items()}
            name = f"editor-{display}"
            (stage / name).write_bytes(b"cookie")
            (stage / "editor-localhost:13.0").write_bytes(b"other session")
            self.addCleanup(os.umask, os.umask(0o077))
            with (
                patch.object(prepare, "EDITOR_COOKIE_STAGE", stage),
                patch.object(prepare, "SESSION_X11", session),
                patch.dict(os.environ, env),
            ):
                prepare.run(action, [])
                self.assertFalse((session / "editor-localhost:13.0").exists())
                self.assertEqual((session / name).read_bytes(), b"cookie")
                self.assertEqual((session / name).stat().st_mode & 0o777, 0o600)
                args = ["--init-file", "/path/from/vscode", "-c", "exit 23"]
                with patch.dict(os.environ, DISPLAY=":77", XAUTHORITY="/project-cookie"):
                    with patch.object(prepare.os, "execv") as execv:
                        prepare.run("editor-shell", args)
                        execv.assert_called_once_with("/bin/bash", ["/bin/bash", *args])
                        self.assertEqual(os.environ["DISPLAY"], display)
                        self.assertEqual(os.environ["XAUTHORITY"], str(session / name))
                (session / name).unlink()
                with patch.dict(os.environ, DISPLAY=":77", XAUTHORITY="/project-cookie"):
                    with patch.object(prepare.os, "execv"):
                        prepare.run("editor-shell", args)
                        self.assertEqual(os.environ["DISPLAY"], ":77")
                        self.assertEqual(os.environ["XAUTHORITY"], "/project-cookie")
                # Different UIDs prevent dev from traversing the host's private bind mount.
                read_bytes = Path.read_bytes

                def read_as_dev(path):
                    if path.parent == stage:
                        raise PermissionError(path)
                    return read_bytes(path)

                with patch.object(Path, "read_bytes", read_as_dev), patch.object(
                    prepare.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"cookie"),
                ) as elevated_read:
                    prepare.run(action, [])
                    self.assertEqual(elevated_read.call_args.args[0][-1], str(stage / name))
                self.assertEqual((session / name).read_bytes(), b"cookie")

    def test_editor_recovers_local_x11_cookie_from_a_different_host_uid(self):
        with tempfile.TemporaryDirectory() as temporary:
            session = Path(temporary)
            host_cookie = prepare.DESKTOP_AUTHORITY
            with (
                patch.dict(os.environ, DISPLAY=":77", XAUTHORITY=str(host_cookie),
                           DEVENV_EDITOR_DISPLAY=":77", DEVENV_EDITOR_SHELL="/bin/bash"),
                patch.object(prepare, "SESSION_X11", session),
                patch.object(Path, "is_socket", return_value=True),
                patch.object(os, "access", side_effect=lambda path, mode: path != host_cookie),
                patch.object(Path, "read_bytes", side_effect=PermissionError),
                patch.object(prepare.subprocess, "run",
                             return_value=subprocess.CompletedProcess([], 0, b"cookie")) as read,
            ):
                self.addCleanup(os.umask, os.umask(0o077))
                prepare.run("editor-x11", [])
                self.assertEqual(read.call_args.args[0][-1], str(host_cookie))
                with patch.object(os, "execv") as execv:
                    prepare.run("editor-shell", ["-c", "exit 23"])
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
                patch.dict(os.environ, {"DISPLAY": ":99"}, clear=True),
                patch.object(prepare.Path, "is_socket", return_value=True),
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
