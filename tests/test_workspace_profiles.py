"""Resolve and update real local Git graphs with portable profile locks."""

from contextlib import chdir
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch

import yaml

from .test_copier_releases import REPO, commit as commit_tree, git


RUNTIME = REPO / "template/.devenv"
sys.path.insert(0, str(RUNTIME))
import ssh_agent
import workspace_profiles as profiles
import workspace_runtime as runtime
sys.path.pop(0)

def commit(path, message):
    commit_tree(path, message)
    return git(path, "rev-parse", "HEAD")

def manifest(path, **fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({"version": 1, **fields}, sort_keys=False))


class WorkspaceProfileTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="workspace-fixtures-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.sources = profiles.GitSources(self.root / "objects", self.root / "exports")

    def test_team_model_excludes_host_ssh_agent_settings(self):
        app = self.repo("team")
        (app / ".copier-answers.yml").write_text("project_name: team\n")
        manifest(app / "workspace.yaml")
        stack = runtime.update_workspace(app)
        relay_root = self.root / "unused-runtime"
        relay_root.mkdir(mode=0o700)
        with patch.dict(os.environ, DEVENV_SSH_AGENT_RUNTIME_DIR=str(relay_root), SSH_AUTH_SOCK="/agent.sock"):
            model, _, _ = runtime.compose_model(app, stack, app / ".local" / runtime.CONTEXTS,
                                                ["docker", "compose"], team_commit="fixture")
        dev = model["services"]["dev"]
        self.assertNotIn("SSH_AUTH_SOCK", dev["environment"])
        self.assertNotIn(str(ssh_agent.MOUNT), [mount["target"] for mount in dev["volumes"]])
        self.assertEqual(list(relay_root.iterdir()), [])

    def test_session_skips_build_only_when_all_runtime_services_are_running(self):
        config = {"services": {"dev": {}, "base": {"profiles": [runtime.BUILD_PROFILE]}}}
        effective = {"name": "override", "services": {**config["services"], "db": {}}}
        compose = ["docker", "compose", "-p", "override"]
        with (chdir(self.root), patch.object(runtime, "compose_config", return_value="base\ndev\ndb"),
              patch.object(runtime, "compose_json", return_value=effective),
              patch.object(runtime.subprocess, "check_output") as status,
              patch.object(runtime.subprocess, "run") as run,
              patch.object(runtime, "remove_inactive") as cleanup, patch.object(runtime.prepare, "cleanup_x11")):
            (self.root / ".local").mkdir()
            status.return_value = "dev\ndb\nold-service\n"
            runtime.start(compose, config, session=True)
            run.assert_not_called()
            self.assertIn("label=com.docker.compose.project=override", status.call_args.args[0])
            self.assertNotIn("config-hash", status.call_args.args[0][-1])
            for rows in ("dev\n", ""):
                with self.subTest(rows=rows):
                    status.return_value = rows
                    runtime.start(compose, config, session=True)
                    cleanup.assert_not_called()
                    run.assert_called_once_with([*compose, "up", "-d", "--build", "--no-recreate", "dev", "db"], check=True)
                    run.reset_mock()

    def test_stop_and_down_clean_up_deselected_managed_services(self):
        app = self.repo("app")
        local = app / ".local"
        local.mkdir()
        (local / "compose.json").write_text(json.dumps({
            "name": "workspace", "services": {"dev": {"image": "scratch"},
                                             "disabled": {"image": "scratch", "profiles": ["optional"]}}}))
        (app / "extra.yaml").write_text("services:\n  extra:\n    image: scratch\n")
        compose = ["docker", "compose", "-f", ".local/compose.json", "-f", "extra.yaml", "-p", "override"]
        rows = ("active dev False\nstale old-service False\nmanual old-service True\n"
                "override extra False\ninactive disabled False\n")
        actual_run = subprocess.run
        for action in ("stop", "down"):
            expected = [call(["docker", "stop", "stale", "inactive"], check=True)]
            if action == "down":
                expected.append(call(["docker", "rm", "stale", "inactive"], check=True))
            expected.append(call([*compose, "--profile", runtime.BUILD_PROFILE, action], check=True))
            docker_run = Mock()

            def run(args, **kwargs):
                if args[:2] == ["docker", "compose"] and "config" in args:
                    return actual_run(args, **kwargs)
                return docker_run(args, **kwargs)

            old_umask = os.umask(0o077)
            try:
                with (self.subTest(action=action), chdir(app), patch.dict(os.environ, COMPOSE_PROFILES=""),
                      patch.object(runtime, "root_of", return_value=app),
                      patch.object(runtime.subprocess, "check_output", return_value=rows) as containers,
                      patch.object(runtime.subprocess, "run", side_effect=run)):
                    runtime.run(action, compose)
                    args = containers.call_args.args[0]
                    self.assertIn("label=com.docker.compose.project=override", args)
                    self.assertIn(f"label={runtime.MANAGED}=true", args)
                    self.assertEqual("-a" in args, action == "down")
                    self.assertEqual(docker_run.call_args_list, expected)
            finally:
                os.umask(old_umask)

    def repo(self, name):
        path = self.root / name
        path.mkdir()
        git(path, "init", "-q", "-b", "main")
        return path

    def profile(self, path, manifest_path="workspace.yaml"):
        return profiles.Profile(path, profiles.Origin(str(path), manifest_path))

    def lock(self, path):
        return json.loads((path / "workspace.lock").read_text())

    def test_source_validation_allows_scp_and_local_urls_and_blocks_custom_transports(self):
        self.assertEqual(profiles.canonical_source("example.invalid:repo.git"), "example.invalid:repo.git")
        self.assertEqual(profiles.canonical_source("git@[::1]:repo.git"), "git@[::1]:repo.git")
        self.assertEqual(profiles.canonical_source(self.root.as_uri()), str(self.root))
        for source in ("unsupported::repo", "unsupported://host/repo", "-badhost:repo"):
            with self.subTest(source=source), self.assertRaises(ValueError):
                profiles.canonical_source(source)
        with patch.dict(os.environ, {"GIT_ALLOW_PROTOCOL": "file:ssh:unsupported:ext"}):
            self.assertEqual(profiles.git_environment()["GIT_ALLOW_PROTOCOL"], "file:ssh")

    def test_removed_dotfile_contributions_fail_before_lock_update(self):
        app = self.repo("consumer")
        for key, value in (("contributes", {"dotfiles": {".config": "./config"}}),
                           ("conflicts", {"dotfiles": {".config": "personal"}})):
            with self.subTest(key=key):
                manifest(app / "workspace.yaml", **{key: value})
                with self.assertRaisesRegex(ValueError, "unknown fields dotfiles"):
                    profiles.update(self.profile(app), self.sources)
                self.assertFalse((app / "workspace.lock").exists())

    def test_deduplicated_layer_does_not_reapply_settings(self):
        layer, parent, child = [self.repo(name) for name in ("external", "parent", "child")]
        manifest(layer / "layer.yaml", shell="/bin/zsh", multiplexer="screen")
        commit(layer, "External terminal preferences")
        reference = {"id": "terminal", "source": str(layer), "branch": "main"}
        manifest(parent / "workspace.yaml", layers=[reference], shell="/bin/bash", multiplexer="tmux")
        profiles.update(self.profile(parent), self.sources)
        commit(parent, "Project terminal preferences")
        manifest(child / "workspace.yaml", parent={"source": str(parent), "branch": "main"}, layers=[reference])
        stack = profiles.update(self.profile(child), self.sources)
        self.assertEqual(list(stack.contributions), ["terminal"])
        self.assertEqual((stack.shell, stack.multiplexer), ("/bin/bash", "tmux"))

    def test_update_preserves_lock_until_compose_conflicts_are_resolved(self):
        app = self.repo("composer")
        manifest(app / "workspace.yaml", layers=[])
        runtime.update_workspace(app)
        lock = app / "workspace.lock"
        previous = lock.read_bytes()
        (app / "first").write_text("manifest")
        layer = self.repo("compose-layer")
        (layer / "second").write_text("Compose")
        (layer / "compose.yaml").write_text("services:\n  dev:\n    volumes: [./second:/target:ro]\n")
        manifest(layer / "layer.yaml", contributes={"compose": "compose.yaml"})
        pin = commit(layer, "Compose mount")
        layers = [
            {"id": "manifest", "contributes": {"mounts": {"/target": "first"}}},
            {"id": "compose", "source": str(layer), "branch": "main"},
        ]
        manifest(app / "workspace.yaml", layers=layers)
        with self.assertRaisesRegex(ValueError, "Conflict for mount /target: .*manifest.*compose"):
            runtime.update_workspace(app)
        self.assertEqual(lock.read_bytes(), previous)
        manifest(app / "workspace.yaml", layers=layers, conflicts={"mounts": {"/target": "compose"}})
        runtime.update_workspace(app)
        self.assertEqual(self.lock(app)["layers"]["compose"]["commit"], pin)

    def test_update_and_release_reject_removed_compose_dependency(self):
        app, layer = self.repo("app-with-services"), self.repo("services-layer")
        (app / ".copier-answers.yml").write_text("project_name: chained\nvariant: debian\n")
        (app / "compose.yaml").write_text("services:\n  dev:\n    depends_on: [support]\n")
        manifest(app / "workspace.yaml",
                 layers=[{"id": "services", "source": str(layer), "branch": "main"}],
                 contributes={"compose": "compose.yaml"})
        manifest(layer / "layer.yaml", contributes={"compose": "compose.yaml"})
        extension = layer / "compose.yaml"
        extension.write_text("services:\n  support:\n    image: alpine\n")
        commit(layer, "Support service")
        runtime.update_workspace(app)
        lock = app / "workspace.lock"
        original = lock.read_bytes()
        commit(app, "App requiring the support service")
        runtime.project_release(app, str(self.root / "valid-release"))
        extension.write_text("services:\n  replacement:\n    image: alpine\n")
        missing = commit(layer, "Remove the support service")
        with self.assertRaisesRegex(ValueError, "undefined service .*support"):
            runtime.update_workspace(app)
        self.assertEqual(lock.read_bytes(), original)

        invalid = self.lock(app)
        invalid["layers"]["services"]["commit"] = missing
        lock.write_text(json.dumps(invalid))
        commit(app, "Fixture with an invalid composed dependency")
        failed = self.root / "rejected-release"
        with self.assertRaisesRegex(ValueError, "undefined service .*support"):
            runtime.project_release(app, str(failed))
        self.assertFalse(failed.exists())

    def test_required_env_file_blocks_lock_swap_and_release(self):
        app, layer = self.repo("app-with-env-file"), self.repo("env-layer")
        (app / ".copier-answers.yml").write_text("project_name: dotenv\nvariant: debian\n")
        manifest(app / "workspace.yaml",
                 layers=[{"id": "service", "source": str(layer), "branch": "main"}])
        manifest(layer / "layer.yaml", contributes={"compose": "compose.yaml"})
        service = layer / "compose.yaml"
        settings = {
            "services": {"aux": {"image": "alpine", "env_file": [
                "required.env", {"path": "optional.env", "required": False},
            ]}},
        }
        service.write_text(yaml.safe_dump(settings))
        required = layer / "required.env"
        required.write_text("FIXTURE_ENV=synthetic_valid\n")
        commit(layer, "Required and optional env files")
        runtime.update_workspace(app)
        lock = app / "workspace.lock"
        baseline = lock.read_bytes()
        commit(app, "App with a versioned required env file")
        runtime.project_release(app, str(self.root / "valid"))

        canary = "DOTENV-CANARY-NOT-FOR-OUTPUT"
        required.write_text(f'FIXTURE_ENV="{canary}: line 99: fake diagnostic\nnot-for-output\n')
        commit(layer, "Invalid quoted env value")
        with self.assertRaisesRegex(ValueError, "required.env.*invalid") as caught:
            runtime.update_workspace(app)
        self.assertNotIn(canary, str(caught.exception))
        self.assertNotIn("not-for-output", str(caught.exception))
        self.assertEqual(lock.read_bytes(), baseline)
        required.unlink()
        missing = commit(layer, "Remove the required env file")
        with self.assertRaisesRegex(ValueError, "required.env"):
            runtime.update_workspace(app)
        self.assertEqual(lock.read_bytes(), baseline)

        invalid = self.lock(app)
        invalid["layers"]["service"]["commit"] = missing
        lock.write_text(json.dumps(invalid))
        commit(app, "Fixture pinned to missing required file")
        output = self.root / "rejected"
        with self.assertRaisesRegex(ValueError, "required.env"):
            runtime.project_release(app, str(output))
        self.assertFalse(output.exists())

        settings["services"]["aux"]["env_file"].pop(0)
        service.write_text(yaml.safe_dump(settings))
        commit(layer, "Leave the optional file absent")
        runtime.update_workspace(app)
        commit(app, "App accepts optional absence")
        runtime.project_release(app, str(self.root / "optional-only"))

    def test_dev_hostname_uses_project_name_unless_compose_overrides_it(self):
        cases = (
            ("default", "maintenance", "maintenance"),
            ("underscore", "maintenance_tools", "maintenance_tools"),
            ("at-limit", "m" * 63 + "a", "m" * 63 + "a"),
            ("over-limit", "m" * 63 + "ab", "m" * 63 + "a"),
            ("project-override", "maintenance", "buildbox"),
            ("profile-override", "maintenance", "buildbox"),
        )
        for case, project, expected in cases:
            with self.subTest(case=case):
                app = self.repo(case)
                (app / ".copier-answers.yml").write_text(f"project_name: {project}\n")
                if case == "project-override":
                    manifest(app / "workspace.yaml", contributes={"compose": "compose.yaml"})
                elif case == "profile-override":
                    manifest(app / "workspace.yaml", layers=[
                        {"id": "hostname", "contributes": {"compose": "compose.yaml"}},
                    ])
                else:
                    manifest(app / "workspace.yaml")
                if case.endswith("-override"):
                    (app / "compose.yaml").write_text("services:\n  dev:\n    hostname: buildbox\n")

                stack = runtime.update_workspace(app)
                command = ["docker", "compose"]
                contexts = app / ".local" / runtime.CONTEXTS
                with patch.dict(os.environ, DEVENV_DOCKER_SOCKET=""):
                    model, name, _ = runtime.compose_model(app, stack, contexts, command)

                self.assertRegex(name, rf"^{project}-[a-f0-9]{{16}}$")
                self.assertEqual(model["name"], name)
                self.assertEqual(model["services"]["dev"]["hostname"], expected)

    def test_default_dev_hostname_respects_effective_compose_namespaces(self):
        cases = (
            ("host-uts", "uts: host", None),
            ("service-network", "network_mode: service:namespace-owner", None),
            ("container-network", "network_mode: container:namespace-owner", None),
            ("interpolated-network", "network_mode: ${DEVENV_TEST_NETWORK_MODE:-container:namespace-owner}", None),
            ("host-network", "network_mode: host", "maintenance"),
            ("overridden-network", "network_mode: host", "maintenance"),
            ("reset-network", "network_mode: !reset null", "maintenance"),
            ("explicit-hostname", "uts: host\n    hostname: maintenance", "maintenance"),
        )
        for case, fields, expected in cases:
            with self.subTest(case=case):
                app = self.repo(case)
                (app / ".copier-answers.yml").write_text("project_name: maintenance\n")
                layers = []
                if case in ("overridden-network", "reset-network"):
                    (app / "layer.yaml").write_text(
                        "services:\n  dev:\n    network_mode: container:namespace-owner\n"
                    )
                    layers.append({"id": "namespace", "contributes": {"compose": "layer.yaml"}})
                manifest(app / "workspace.yaml", layers=layers, contributes={"compose": "compose.yaml"})
                (app / "compose.yaml").write_text(
                    f"services:\n  dev:\n    {fields}\n  namespace-owner:\n    image: scratch\n"
                )

                stack = runtime.update_workspace(app)
                contexts = app / ".local" / runtime.CONTEXTS
                with patch.dict(os.environ, DEVENV_DOCKER_SOCKET=""):
                    model, _, _ = runtime.compose_model(app, stack, contexts, ["docker", "compose"])

                dev = model["services"]["dev"]
                if expected is None:
                    self.assertNotIn("hostname", dev)
                else:
                    self.assertEqual(dev["hostname"], expected)

    def test_project_and_profile_can_reset_dev_hostname(self):
        cases = ("project", "profile", "project-with-inherited-hostname")
        for case in cases:
            with self.subTest(case=case):
                app = self.repo(case)
                (app / ".copier-answers.yml").write_text("project_name: maintenance\n")
                (app / "reset.yaml").write_text("services:\n  dev:\n    hostname: !reset null\n")
                reset = {"compose": "reset.yaml"}
                layers = []
                if case == "profile":
                    layers.append({"id": "reset", "contributes": reset})
                if case == "project-with-inherited-hostname":
                    (app / "inherited.yaml").write_text("services:\n  dev:\n    hostname: buildbox\n")
                    layers.append({"id": "inherited", "contributes": {"compose": "inherited.yaml"}})
                manifest(app / "workspace.yaml", layers=layers, contributes={} if case == "profile" else reset)

                stack = runtime.update_workspace(app)
                with patch.dict(os.environ, DEVENV_DOCKER_SOCKET=""):
                    model, _, _ = runtime.compose_model(app, stack, app / ".local" / runtime.CONTEXTS,
                                                        ["docker", "compose"])

                self.assertNotIn("hostname", model["services"]["dev"])

    @unittest.skipIf(os.getuid() == 0, "Host preparation requires a non-root user")
    def test_project_make_compose_overrides_control_default_hostname(self):
        app = self.repo("make-project")
        shutil.copytree(RUNTIME, app / ".devenv")
        shutil.copyfile(RUNTIME.parent / "Makefile", app / "Makefile")
        (app / ".copier-answers.yml").write_text("project_name: maintenance\n")
        manifest(app / "workspace.yaml", contributes={"compose": "profile.yaml"})
        (app / "project.mk").write_text("COMPOSE += -fgenerated.yaml\n"
                                        "config: generated.yaml\n"
                                        "generated.yaml: prepare\n"
                                        "\ttest -s .local/compose.json && cp extra.yaml $@\n")
        extra, profile = app / "extra.yaml", app / "profile.yaml"
        profile.write_text("services:\n  dev: {}\n")
        runtime.update_workspace(app)
        env = dict(os.environ, COMPOSE_PROFILES="", DEVENV_DOCKER_SOCKET="", DEVENV_SANDBOX="off")
        command = ["docker", "compose", "--project-directory", ".", "-f", ".local/compose.json",
                   "-f", "generated.yaml", "config", "--format", "json", "--no-env-resolution"]
        cases = (
            ("host-uts", "{}", "uts: host", None),
            ("shared-network", "{}", "network_mode: service:namespace-owner\n    networks: !reset null", None),
            ("restore-default", "\n    uts: host", "uts: !reset null", "maintenance"),
            ("explicit-same-name", "\n    hostname: maintenance", "uts: host", "maintenance"),
            ("late-explicit-hostname", "{}", "uts: host\n    hostname: buildbox", "buildbox"),
            ("late-reset-hostname", "{}", "hostname: !reset null", None),
        )
        optional = ("  optional:\n    image: scratch\n    profiles: [optional]\n"
                    "    depends_on: [unavailable]\n")
        for case, profile_fields, extra_fields, expected in cases:
            with self.subTest(case=case):
                profile.write_text(f"services:\n  dev: {profile_fields}\n")
                extra.write_text(f"services:\n  dev:\n    {extra_fields}\n  namespace-owner:\n    image: scratch\n"
                                 + optional)
                (app / "generated.yaml").unlink(missing_ok=True)
                result = subprocess.run(["make", "config"], cwd=app, env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                result = subprocess.run(command, cwd=app, env=env, check=True, capture_output=True, text=True)
                dev = json.loads(result.stdout)["services"]["dev"]
                self.assertEqual(dev.get("hostname"), expected)
                self.assertNotIn("devenv-hostname-", (app / ".local/compose.json").read_text())

    def test_dynamic_short_binds_are_anchored_and_dollars_survive_one_pass(self):
        app = self.repo("workspace app")
        layer = self.repo("layer with $dollar")
        owner = layer / "nested"
        owner.mkdir()
        custom = owner / 'data $literal "quote"'
        custom.mkdir()
        raw_env = 'value $SECOND "quotes"'
        (app / ".copier-answers.yml").write_text("project_name: interpolation\nvariant: debian\n")
        (app / ".env").write_text(f"WORKSPACE_MOUNT='{custom}'\nWORKSPACE_VALUE='{raw_env}'\n")
        (owner / ".env").write_text("WORKSPACE_MOUNT=unexpected-layer-override\n")
        compose_file = owner / "compose.yaml"
        compose_file.write_text(yaml.safe_dump({
            "services": {"dev": {
                "volumes": [
                    "${WORKSPACE_DATA_DIR:-./data}:/owner-data",
                    "${PWD}:/application:ro",
                    "${WORKSPACE_MOUNT}:/quoted:ro",
                ],
                "environment": {"CANARY": "${WORKSPACE_VALUE}", "LITERAL": "$$DOLLAR"},
            }},
        }))
        stack = profiles.Stack()
        origin = profiles.Origin(str(layer))
        stack.profiles.append(origin)
        stack.add(profiles.Contribution("compose", origin, layer, None, None, compose_file, {}))
        contexts = app / ".local" / runtime.CONTEXTS
        contexts.parent.mkdir()
        model, name, _ = runtime.compose_model(app, stack, contexts, ["docker", "compose"])
        self.assertEqual(model["services"]["dev"]["environment"]["CANARY"], "${WORKSPACE_VALUE}")
        output = app / ".local/compose.json"
        profiles.write_json(output, model)
        self.assertNotIn(raw_env, output.read_text())
        command = ["docker", "compose", "--project-directory", str(app), "--project-name", name, "-f", str(output)]
        self.assertEqual(runtime.compose_config(command, "--quiet", app=app), "")
        normalized = runtime.compose_json(command, "--no-env-resolution", app=app)
        dev = normalized["services"]["dev"]
        mounts = {mount["target"]: mount for mount in dev["volumes"]}
        expected = {"/owner-data": owner / "data", "/application": app, "/quoted": custom}
        for target, source in expected.items():
            self.assertEqual(mounts[target]["type"], "bind")
            self.assertEqual(mounts[target]["source"].replace("$$", "$"), str(source))
        self.assertEqual(dev["environment"]["CANARY"].replace("$$", "$"), raw_env)
        self.assertEqual(dev["environment"]["LITERAL"].replace("$$", "$"), "$DOLLAR")

    def test_native_fragment_paths_and_symbolic_values_survive_static_references(self):
        app = self.repo("application")
        layer = self.repo("nested layer")
        root = layer / "definitions"
        root.mkdir()
        included = root / "included"
        included.mkdir()
        expanded = self.root / 'host files $with "quotes"'
        expanded.mkdir()
        context = expanded / "build"
        context.mkdir()
        (context / "Fixture.Dockerfile").write_text("FROM scratch\n")
        for filename in ("labels", "env", "config", "secret", "credentials"):
            (expanded / filename).write_text("FIXTURE_NAME=fixture\n")
        (app / ".copier-answers.yml").write_text("project_name: paths\nvariant: debian\n")
        (app / ".env").write_text(f"WORKSPACE_FILES='{expanded}'\nWORKSPACE_VALUE=synthetic-render-value\n")

        paths = "${WORKSPACE_FILES}"
        inherited = {
            "image": "alpine",
            "build": {
                "context": f"{paths}/build",
                "dockerfile": f"{paths}/build/Fixture.Dockerfile",
                "additional_contexts": {"assets": f"{paths}"},
                "args": {"FROM_ENV": "${WORKSPACE_VALUE}", "KEY_ONLY": None},
            },
            "command": ["echo", "a literal $$DOLLAR"],
            "environment": {"VALUE": "${WORKSPACE_VALUE}"},
            "env_file": [f"{paths}/env"],
            "label_file": [f"{paths}/labels"],
            "develop": {"watch": [{"path": paths, "action": "rebuild"}]},
            "credential_spec": {"file": f"{paths}/credentials"},
        }
        (included / "services.yaml").write_text(yaml.safe_dump({
            "services": {"included": inherited},
            "configs": {"sample": {"file": f"{paths}/config"}},
            "secrets": {"sample": {"file": f"{paths}/secret"}},
            "networks": {"backend": {}},
            "volumes": {"cache": {}},
        }))
        (root / "base.yaml").write_text(yaml.safe_dump({
            "services": {"base-image": {"image": "alpine", "environment": {"EXTENDED": "${WORKSPACE_VALUE}"}}},
        }))
        compose_file = root / "compose.yaml"
        compose_file.write_text(yaml.safe_dump({
            "include": ["./included/services.yaml"],
            "services": {"side": {"extends": {"file": "./base.yaml", "service": "base-image"}}},
        }))
        origin = profiles.Origin(str(layer))
        contribution = profiles.Contribution("compose", origin, layer, None, None, compose_file, {})
        fragment, _ = runtime.source_model(contribution, "paths", app)
        service = fragment["services"]["included"]
        build = service["build"]
        observed = {
            "context": build["context"],
            "dockerfile": build["dockerfile"],
            "additional_context": build["additional_contexts"]["assets"],
            "env": service["env_file"][0]["path"],
            "labels": service["label_file"][0],
            "watch": service["develop"]["watch"][0]["path"],
            "credentials": service["credential_spec"]["file"],
            "config": fragment["configs"]["sample"]["file"],
            "secret": fragment["secrets"]["sample"]["file"],
        }
        expected = {
            "context": context, "dockerfile": context / "Fixture.Dockerfile",
            "additional_context": expanded, "env": expanded / "env", "labels": expanded / "labels",
            "watch": expanded, "credentials": expanded / "credentials",
            "config": expanded / "config", "secret": expanded / "secret",
        }
        self.assertEqual({key: value.replace("$$", "$") for key, value in observed.items()},
                         {key: str(path) for key, path in expected.items()})
        self.assertEqual(service["environment"]["VALUE"], "${WORKSPACE_VALUE}")
        self.assertEqual(fragment["services"]["side"]["environment"]["EXTENDED"], "${WORKSPACE_VALUE}")
        self.assertEqual(build["args"], {"FROM_ENV": "${WORKSPACE_VALUE}", "KEY_ONLY": None})
        self.assertEqual(service["command"], ["echo", "a literal $$DOLLAR"])
        self.assertNotIn("command", fragment["services"]["side"])
        self.assertNotIn("entrypoint", fragment["services"]["side"])
        self.assertNotIn("synthetic-render-value", json.dumps(fragment))
        self.assertEqual(set(fragment["services"]), {"included", "side"})

        consumer = app / "compose.yaml"
        consumer.write_text(yaml.safe_dump({"services": {"consumer": {
            "image": "alpine", "configs": ["sample"], "secrets": ["sample"],
            "networks": ["backend"], "volumes": ["cache:/data"],
        }}}))
        stack = profiles.Stack()
        stack.add(contribution)
        stack.add(profiles.Contribution("consumer", profiles.Origin(str(app)),
                                        app, None, None, consumer, {}))
        runtime.validate_profile_compose(stack, app)

    def test_nested_include_keeps_native_scope_and_command_merge(self):
        app, layer = self.repo("app"), self.repo("layer")
        nested = layer / "outer/deep"
        nested.mkdir(parents=True)
        scoped = 'right $TOKEN "with quotes"'
        app_value = "application-overrides-include"
        implicit_app_value = "implicit-application-value"
        (app / ".copier-answers.yml").write_text("project_name: scopes\nvariant: debian\n")
        (app / ".env").write_text(
            f"WORKSPACE_OVERRIDE={app_value}\nWORKSPACE_IMPLICIT_APP={implicit_app_value}\n")
        (nested / "scope.env").write_text(
            f"WORKSPACE_INCLUDED='{scoped}'\nWORKSPACE_OVERRIDE=include\nWORKSPACE_REQUIRED=required-value\n"
            "WORKSPACE_IMPLICIT_INCLUDE=implicit-include-value\nWORKSPACE_IMPLICIT_EMPTY=\n")
        fields = {
            "image": "alpine",
            "environment": {
                "INCLUDED": "${WORKSPACE_INCLUDED:-wrong}",
                "OVERRIDE": "${WORKSPACE_OVERRIDE:-wrong}",
                "REQUIRED": "${WORKSPACE_REQUIRED:?private sentinel}",
                "WORKSPACE_IMPLICIT_APP": None,
                "WORKSPACE_IMPLICIT_INCLUDE": None,
                "WORKSPACE_IMPLICIT_EMPTY": None,
            },
            "build": {"args": {"VALUE": "${WORKSPACE_INCLUDED:-wrong}",
                               "OVERRIDE": "${WORKSPACE_OVERRIDE:-wrong}"}},
            "command": ["echo", "${WORKSPACE_INCLUDED:-wrong}"],
            "entrypoint": ["${WORKSPACE_INCLUDED:-wrong}"],
        }
        (nested / "compose.yaml").write_text(yaml.safe_dump({"services": {"aux": fields, "reset": fields}}))
        (nested.parent / "compose.yaml").write_text(yaml.safe_dump({
            "include": [{"path": "./deep/compose.yaml", "env_file": "./deep/scope.env"}],
        }))
        (nested / "direct.yaml").write_text(yaml.safe_dump({"services": {"direct": {
            "image": "alpine", "environment": ["WORKSPACE_IMPLICIT_INCLUDE", "WORKSPACE_IMPLICIT_EMPTY"],
        }}}))
        entry = layer / "compose.yaml"
        entry.write_text(yaml.safe_dump({"include": [
            "./outer/compose.yaml",
            {"path": "./outer/deep/direct.yaml", "env_file": "./outer/deep/scope.env"},
        ]}))
        override = app / "compose.yaml"
        override.write_text(yaml.safe_dump({"services": {
            "aux": {"labels": {"merge-canary": "active"}},
            "reset": {"command": None, "entrypoint": []},
        }}))
        stack = profiles.Stack()
        origin = profiles.Origin(str(app))
        stack.profiles.append(origin)
        stack.add(profiles.Contribution("included", profiles.Origin(str(layer)), layer, None, None, entry, {}))
        stack.add(profiles.Contribution("override", origin, app, None, None, override, {}))
        contexts = app / ".local" / runtime.CONTEXTS
        contexts.parent.mkdir()
        error_output = io.StringIO()
        with patch("sys.stderr", error_output):
            model, name, _ = runtime.compose_model(app, stack, contexts, ["docker", "compose"])
        self.assertNotIn("private sentinel", error_output.getvalue())
        ready = app / ".local/compose.json"
        profiles.write_json(ready, model)
        self.assertNotIn(app_value, ready.read_text())
        self.assertNotIn(implicit_app_value, ready.read_text())

        command = ["docker", "compose", "--project-directory", str(app), "--project-name", name]
        native_command = ["docker", "compose", "--project-directory", str(layer), "--project-name", name,
                          "--env-file", str(app / ".env"), "-f", str(entry)]
        native = runtime.compose_json(native_command, "--no-env-resolution", app=app,
                                      workdir=layer)["services"]["aux"]
        effective = runtime.compose_json([*command, "-f", str(ready)], "--no-env-resolution", app=app)["services"]
        actual = effective["aux"]
        for field in ("environment", "command", "entrypoint"):
            self.assertEqual(actual[field], native[field])
        self.assertEqual(actual["build"]["args"], native["build"]["args"])
        self.assertEqual(actual["environment"]["INCLUDED"].replace("$$", "$"), scoped)
        self.assertEqual(actual["environment"]["OVERRIDE"], app_value)
        self.assertEqual(actual["environment"]["REQUIRED"], "required-value")
        self.assertEqual(actual["environment"]["WORKSPACE_IMPLICIT_APP"], implicit_app_value)
        direct = effective["direct"]["environment"]
        self.assertEqual(direct["WORKSPACE_IMPLICIT_INCLUDE"], "implicit-include-value")
        self.assertEqual(direct["WORKSPACE_IMPLICIT_EMPTY"], "")
        self.assertEqual(actual["labels"]["merge-canary"], "active")
        self.assertIsNone(effective["reset"]["command"])
        self.assertEqual(effective["reset"]["entrypoint"], [])

    def test_native_selected_include_and_extends_paths(self):
        app, layer = self.repo("dynamic app"), self.repo("dynamic layer")
        outer = layer / "selected root"
        outer.mkdir()
        entry = layer / "compose.yaml"
        entry.write_text(yaml.safe_dump({
            "include": [{"path": "${WORKSPACE_ENTRY}", "env_file": "./selected root/selection.env"}],
            "services": {
                "extended": {"extends": {"file": "${WORKSPACE_EXTENDS}", "service": "base"}, "command": None},
                "local": {"image": "alpine", "environment": {"VALUE": "${WORKSPACE_APP_INPUT}"}},
            },
            "volumes": {"declared": {}},
        }))
        (outer / "entry.yaml").write_text('include: ["${WORKSPACE_NESTED}"]\n')
        scope = outer / "selection.env"
        scope.write_text("WORKSPACE_NESTED='./nested services.yaml'\nWORKSPACE_SCOPED='scope $TOKEN'\n")
        (outer / "nested services.yaml").write_text(yaml.safe_dump({"services": {"selected": {
            "image": "alpine", "command": ["echo", "${WORKSPACE_SCOPED:-wrong}"],
            "environment": {"VALUE": "${WORKSPACE_SCOPED:-wrong}", "APP": "${WORKSPACE_APP_INPUT}"},
            "volumes": ["./mounted:/fixture:ro"],
        }}}))
        (layer / "alternate.yaml").write_text("services:\n  alternate: {image: alpine}\n")
        (outer / "base.yaml").write_text(yaml.safe_dump({"services": {"base": {
            "image": "alpine", "command": ["should not survive"],
            "environment": {"INHERITED": "${WORKSPACE_APP_INPUT}"},
        }}}))
        (app / ".env").write_text("WORKSPACE_ENTRY='./selected root/entry.yaml'\n"
                                  "WORKSPACE_EXTENDS='./selected root/base.yaml'\n"
                                  "WORKSPACE_APP_INPUT=app-value\n")
        contribution = profiles.Contribution("selected", profiles.Origin(str(layer)), layer,
                                             None, None, entry, {})
        native_command = ["docker", "compose", "--project-directory", str(layer), "--project-name", "paths",
                          "--env-file", str(app / ".env"), "-f", str(entry)]
        native = runtime.compose_json(native_command, "--no-env-resolution", app=app, workdir=layer)["services"]
        fragment, _ = runtime.source_model(contribution, "paths", app)
        services = fragment["services"]
        self.assertEqual(set(services), {"selected", "extended", "local"})
        self.assertEqual(services["selected"]["environment"], native["selected"]["environment"])
        self.assertEqual(services["selected"]["command"], ["echo", "scope $$TOKEN"])
        self.assertEqual(services["selected"]["volumes"][0]["source"], str(outer / "mounted"))
        self.assertEqual(services["extended"]["environment"], native["extended"]["environment"])
        self.assertIn("command", services["extended"])
        self.assertIsNone(services["extended"]["command"])
        self.assertNotIn("entrypoint", services["extended"])
        self.assertEqual(services["local"]["environment"]["VALUE"], "${WORKSPACE_APP_INPUT}")
        self.assertIn("declared", fragment["volumes"])

        with patch.dict(os.environ, {"WORKSPACE_ENTRY": "./alternate.yaml"}):
            alternate, _ = runtime.source_model(contribution, "paths", app)
        self.assertEqual(set(alternate["services"]), {"alternate", "extended", "local"})
        for variable in ("WORKSPACE_ENTRY", "WORKSPACE_EXTENDS"):
            with self.subTest(variable=variable), patch.dict(os.environ, {variable: "./missing-selected.yaml"}):
                with self.assertRaisesRegex(ValueError, "missing-selected.yaml") as error:
                    runtime.source_model(contribution, "paths", app)
                self.assertNotIn(f"${{{variable}}}", str(error.exception))
        scope.write_text("WORKSPACE_NESTED=./missing-nested.yaml\n")
        with self.assertRaisesRegex(ValueError, "missing-nested.yaml"):
            runtime.source_model(contribution, "paths", app)

    def test_dynamic_startup_fields_merge_like_native_compose(self):
        app, layer = self.repo("startup app"), self.repo("startup layer")
        (app / ".copier-answers.yml").write_text("project_name: startup\nvariant: debian\n")
        (app / ".env").write_text("STARTUP_OUTER=./nested/compose.yaml\n")
        nest = layer / "nested"
        nest.mkdir()
        (nest / "paths.env").write_text("STARTUP_LEAF=./selected.yaml\nSTARTUP_COMMAND='scoped $TOKEN'\n")
        (nest / "compose.yaml").write_text('include: ["${STARTUP_LEAF}"]\n')
        (nest / "selected.yaml").write_text(yaml.safe_dump({"services": {
            "inherit": {},
            "reset-command": {"command": None},
            "reset-entrypoint": {"entrypoint": None},
            "empty": {"command": [], "entrypoint": []},
            "value": {"command": ["${STARTUP_COMMAND:-wrong}"], "entrypoint": ["replacement"]},
        }}))
        child = layer / "compose.yaml"
        child.write_text(yaml.safe_dump({"include": [{"path": "${STARTUP_OUTER}", "env_file": "./nested/paths.env"}]}))
        parent = app / "compose.yaml"
        variants = ("inherit", "reset-command", "reset-entrypoint", "empty", "value")
        defaults = {name: {"image": "alpine", "command": ["old-command"], "entrypoint": ["old-entrypoint"]}
                    for name in variants}
        parent.write_text(yaml.safe_dump({"services": defaults}))
        stack = profiles.Stack()
        stack.profiles.append(profiles.Origin(str(app)))
        for name, path in (("parent", parent), ("child", child)):
            stack.add(profiles.Contribution(name, profiles.Origin(str(path.parent)), path.parent,
                                            None, None, path, {}))
        contexts = app / ".local" / runtime.CONTEXTS
        contexts.parent.mkdir()
        model, project, _ = runtime.compose_model(app, stack, contexts, ["docker", "compose"])
        compiled = app / ".local/compose.json"
        profiles.write_json(compiled, model)
        native = ["docker", "compose", "--project-name", project, "--project-directory", str(layer),
                  "--env-file", str(app / ".env"), "-f", str(parent), "-f", str(child)]
        effective = ["docker", "compose", "--project-name", project, "-f", str(compiled)]
        expected = runtime.compose_json(native, "--no-env-resolution", app=app, workdir=layer)["services"]
        loaded = runtime.compose_json(effective, "--no-env-resolution", app=app)["services"]
        startup = {name: (loaded[name]["command"], loaded[name]["entrypoint"]) for name in variants}
        self.assertEqual(startup, {
            "inherit": (["old-command"], ["old-entrypoint"]),
            "reset-command": (None, ["old-entrypoint"]),
            "reset-entrypoint": (["old-command"], None),
            "empty": ([], []),
            "value": (["scoped $$TOKEN"], ["replacement"]),
        })
        self.assertEqual(startup, {name: (expected[name]["command"], expected[name]["entrypoint"])
                                   for name in variants})
        self.assertNotIn("devenv-probe-startup", compiled.read_text())

    def test_native_layer_directives_reset_ports_and_replace_mounts_before_validation(self):
        app, layer = self.repo("directive app"), self.repo("directive layer")
        (app / ".copier-answers.yml").write_text("project_name: directives\nvariant: debian\n")
        (app / ".env").write_text("DIRECTIVES_INCLUDE=./include.yaml\nDIRECTIVES_VALUE=application-canary\n")
        (layer / "scope.env").write_text("DIRECTIVES_SCOPED=scoped-include\n")
        (layer / "include.yaml").write_text(
            'services:\n  scoped: {image: alpine, environment: {SCOPE: "${DIRECTIVES_SCOPED:?Missing scope}"}}\n')
        parent = app / "compose.yaml"
        parent.write_text(yaml.safe_dump({"services": {
            "api": {
                "image": "nginx", "ports": ["127.0.0.1:18080:80"],
                "volumes": [f"{app / 'old'}:/data:ro", f"{app / 'obsolete'}:/obsolete:ro"],
                "environment": {"DROPPED": "old", "APP": "${DIRECTIVES_VALUE}"},
            },
            "rebound": {"image": "nginx", "ports": ["127.0.0.1:18082:80"]},
            "dev": {"volumes": ["./old:/inherited:ro"]},
        }}))
        child = layer / "compose.yaml"
        overlay = '''include:
  - path: "${DIRECTIVES_INCLUDE}"
    env_file: ./scope.env
services:
  api:
    ports: !reset []
    volumes: !override [./replacement:/data:ro]
    environment: !override {APP: "${DIRECTIVES_VALUE}", NEW: new}
  rebound:
    ports: !override ["127.0.0.1:18083:80"]
  dev:
    volumes: !reset []
'''
        child.write_text(overlay)
        origin = profiles.Origin(str(app))
        stack = profiles.Stack()
        stack.profiles.append(origin)
        stack.add(profiles.Contribution("parent", origin, app, None, None, parent,
                                        {"/manifest": (app / "manifest", True)}))
        stack.add(profiles.Contribution("child", profiles.Origin(str(layer)), layer, None, None, child, {}))
        runtime.validate_profile_compose(stack, app)
        contexts = app / ".local" / runtime.CONTEXTS
        contexts.parent.mkdir()
        model, project, _ = runtime.compose_model(app, stack, contexts, ["docker", "compose"])
        compiled = app / ".local/compose.json"
        profiles.write_json(compiled, model)
        self.assertNotIn("application-canary", compiled.read_text())
        self.assertNotIn("devenv-compose-volume", compiled.read_text())
        native = ["docker", "compose", "--project-name", project, "--project-directory", str(layer),
                  "--env-file", str(app / ".env"), "-f", str(parent), "-f", str(child)]
        effective = ["docker", "compose", "--project-name", project, "--project-directory", str(app),
                     "-f", str(compiled)]
        expected = runtime.compose_json(native, *runtime.FRAGMENT_OPTIONS, app=app, workdir=layer)["services"]
        actual = runtime.compose_json(effective, *runtime.FRAGMENT_OPTIONS, app=app)["services"]
        for service in ("api", "rebound", "scoped"):
            for key in ("ports", "volumes", "environment"):
                self.assertEqual(actual[service].get(key), expected[service].get(key), (service, key))
        self.assertIsNone(actual["api"].get("ports"))
        self.assertEqual([mount["source"] for mount in actual["api"]["volumes"]], [str(layer / "replacement")])
        self.assertEqual(actual["rebound"]["ports"][0]["published"], "18083")
        self.assertEqual(actual["scoped"]["environment"]["SCOPE"], "scoped-include")
        targets = {entry["target"] for entry in actual["dev"]["volumes"]}
        self.assertNotIn("/inherited", targets)
        self.assertTrue({"/workspace", "/home/dev", "/manifest"}.issubset(targets))

        child.write_text(overlay.replace("volumes: !override", "volumes:", 1))
        with self.assertRaisesRegex(ValueError, "Conflict for mount api:/data"):
            runtime.validate_profile_compose(stack, app)

    def test_native_selected_include_preserves_resources_used_by_later_layer(self):
        app, layer = self.repo("consumer"), self.repo("declarations")
        scoped = layer / "selected"
        scoped.mkdir()
        (scoped / "config.src").write_text("configuration\n")
        (scoped / "secret.src").write_text("synthetic-secret\n")
        (scoped / "scope.env").write_text("CONFIG_SRC=./config.src\nSECRET_SRC=./secret.src\n")
        (scoped / "resources.yaml").write_text(yaml.safe_dump({
            "networks": {"backend": {"driver": "bridge"}},
            "volumes": {"state": {"labels": {"fixture": "selected"}}},
            "configs": {"config": {"file": "${CONFIG_SRC:?missing config fixture}"}},
            "secrets": {"secret": {"file": "${SECRET_SRC:?missing secret fixture}"}},
        }))
        env = app / ".env"
        env.write_text("RESOURCE_FILES=./selected/resources.yaml\n")
        declaration = layer / "compose.yaml"
        declaration.write_text(yaml.safe_dump({"include": [{"path": "${RESOURCE_FILES}",
                                                              "env_file": "./selected/scope.env"}]}))
        consumer = app / "compose.yaml"
        consumer.write_text(yaml.safe_dump({"services": {"consumer": {
            "image": "alpine", "volumes": ["state:/data"], "networks": ["backend"],
            "configs": ["config"], "build": {"secrets": ["secret"]},
        }}}))
        stack = profiles.Stack()
        for name, path in (("declared", declaration), ("consumed", consumer)):
            stack.add(profiles.Contribution(name, profiles.Origin(str(path.parent)), path.parent,
                                            None, None, path, {}))

        runtime.validate_profile_compose(stack, app)
        fragments, mounts = runtime.compose_contributions(stack, "resource-test", [], app)
        expected = runtime.compose_json(["docker", "compose", "--project-name", "resource-test",
                                         "--project-directory", str(layer), "--env-file", str(env),
                                         "-f", str(declaration), "-f", str(consumer)],
                                        "--no-env-resolution", "--no-normalize", app=app, workdir=layer)
        recovered = fragments[0][1]
        for kind in ("networks", "volumes", "configs", "secrets"):
            self.assertEqual(recovered[kind], expected[kind])
        self.assertEqual(mounts["consumer"][0]["source"], "state")
        self.assertFalse(recovered.get("services"))
        self.assertNotIn("synthetic-secret", json.dumps(recovered))

        settings = yaml.safe_load(consumer.read_text())["services"]["consumer"]
        for field, value, kind in (("volumes", ["undeclared:/data"], "volume"),
                                   ("networks", ["undeclared"], "network"),
                                   ("configs", ["undeclared"], "config"),
                                   ("secrets", ["undeclared"], "secret"),
                                   ("build", {"secrets": ["undeclared"]}, "build secret")):
            with self.subTest(kind=kind):
                consumer.write_text(yaml.safe_dump({"services": {"consumer": {**settings, field: value}}}))
                with self.assertRaisesRegex(ValueError, f"undefined {kind} undeclared"):
                    runtime.validate_profile_compose(stack, app)

    def test_compose_build_args_allow_list_and_key_only_entries(self):
        options = {"args": ["EXPLICIT=value", "HOST_VALUE", "DEV_UID=1"],
                   "additional_contexts": ["assets=/some/path"]}
        build = runtime.stage(self.root, self.root / "Dockerfile", {"DEV_UID": "1000"}, "base", options)
        self.assertEqual(build["args"], {"EXPLICIT": "value", "HOST_VALUE": None, "DEV_UID": "1000"})
        self.assertEqual(build["additional_contexts"], {"assets": "/some/path", "base": "service:base"})

    def test_build_profile_preserves_compose_profile_selection(self):
        compose = self.root / "compose.yaml"
        extension = {"owner": "project"}
        compose.write_text(yaml.safe_dump({
            "x-devenv-compose-profiles": extension,
            "services": {
                "dev": {"build": {"context": ".", "additional_contexts": {"base": "service:base"}}},
                "base": {"build": ".", "profiles": ["devenv-build"]},
                "from-file": {"image": "scratch", "profiles": ["file"]},
                "from-shell": {"image": "scratch", "profiles": ["shell"]},
                "from-flag": {"image": "scratch", "profiles": ["flag"]},
            },
        }))
        (self.root / ".env").write_text("A_MULTILINE='first line\nCOMPOSE_PROFILES=unexpected'\n"
                                        "COMPOSE_PROFILES=file\n")
        command = ["docker", "compose", "--env-file", str(self.root / ".env"), "-f", str(compose)]
        for shell, flags, binary_env, expected in (
            (None, [], False, "from-file"),
            ("shell", [], True, "from-shell"),
            ("shell", ["--profile=flag"], False, "from-flag"),
        ):
            with self.subTest(shell=shell, flags=flags, binary_env=binary_env), patch.dict(os.environ):
                if binary_env:
                    os.environb[b"UNRELATED_BINARY"] = b"\xff"
                if shell is None:
                    os.environ.pop("COMPOSE_PROFILES", None)
                else:
                    os.environ["COMPOSE_PROFILES"] = shell
                configured = runtime.with_build_profile([*command, *flags], self.root)
                self.assertEqual(configured[-2:], ["--profile", "devenv-build"])
                model = runtime.compose_json(configured, app=self.root)
                self.assertEqual(set(model["services"]), {"dev", "base", expected})
                self.assertEqual(model["x-devenv-compose-profiles"], extension)

    def test_writable_bind_uses_checkout_copy_and_checkout_bind_masks_cache(self):
        state = self.root / ".local"
        export = state / runtime.EXPORTS / "object"
        export.mkdir(parents=True)
        (export / "marker").write_text("pinned content")
        mounts = [
            {"type": "bind", "source": str(self.root), "target": "/workspace"},
            {"type": "bind", "source": "${LAYER_PATH}", "target": "/editable"},
            {"type": "bind", "source": str(export), "target": "/readonly", "read_only": True},
        ]
        resolved = [dict(mount) for mount in mounts]
        resolved[1]["source"] = str(export)
        expanded = {"services": {"dev": {"volumes": resolved}}}
        model = {"services": {"dev": {"volumes": mounts}}}
        runtime.protect_git_mounts(model, expanded, state)
        mounts = model["services"]["dev"]["volumes"]
        working = Path(mounts[1]["source"])
        self.assertTrue(working.is_relative_to(state / "workspace-writable"))
        (working / "marker").write_text("edited")
        self.assertEqual(runtime.writable_copy(export, state / "workspace-writable"), working)
        self.assertEqual((export / "marker").read_text(), "pinned content")
        shutil.rmtree(working)
        working.symlink_to(export, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "Symlink"):
            runtime.writable_copy(export, state / "workspace-writable")
        self.assertEqual(mounts[2]["source"], str(export))
        hidden = {mount["target"] for mount in mounts if mount["type"] == "tmpfs"}
        self.assertEqual(hidden, {f"/workspace/.local/{name}" for name in (runtime.EXPORTS, runtime.OBJECTS, runtime.CONTEXTS)})

    def test_forks_with_two_manifests_at_the_same_commit_use_the_right_directory(self):
        parent = self.repo("private configurations")
        for directory, mark in ((parent, "WRONG"), (parent / "laptop", "LAPTOP"), (parent / "debug", "DEBUG")):
            source = directory / "dotfiles"
            source.mkdir(parents=True)
            (source / "marker").write_text(mark)
            manifest(directory / "workspace.yaml", contributes={"mounts": {"/marker": "./dotfiles/marker"}})
            manifest(directory / "workspace.lock", layers={})
        commit(parent, "Different profile manifests in one tree")
        children = []
        for name in ("laptop", "debug"):
            child = self.repo(f"child of {name}")
            manifest(child / "workspace.yaml",
                     parent={"source": str(parent), "manifest": f"{name}/workspace.yaml", "branch": "main"})
            stack = profiles.update(self.profile(child), self.sources)
            self.assertEqual(stack.outputs("mounts")["/marker"][0].read_text(), name.upper())
            children.append(self.lock(child)["parent"])
        self.assertEqual(children[0]["commit"], children[1]["commit"])
        self.assertNotEqual(children[0]["manifest"], children[1]["manifest"])

    def test_cycles_name_the_revision_and_duplicate_parent_keys_fail(self):
        first, second = self.repo("first"), self.repo("second")
        manifest(first / "workspace.yaml", layers=[])
        profiles.update(self.profile(first), self.sources)
        commit(first, "First without a parent")
        manifest(second / "workspace.yaml", parent={"source": str(first), "branch": "main"})
        profiles.update(self.profile(second), self.sources)
        commit(second, "Second pointing to first")
        manifest(first / "workspace.yaml", parent={"source": str(second), "branch": "main"})
        previous = (first / "workspace.lock").read_bytes()
        with self.assertRaisesRegex(ValueError, "Profile cycle: .*first.*second.*first"):
            profiles.update(self.profile(first), self.sources)
        self.assertEqual((first / "workspace.lock").read_bytes(), previous)
        (first / "workspace.yaml").write_text("version: 1\nparent: {}\nparent: {}\n")
        with self.assertRaisesRegex(ValueError, "Duplicate YAML key 'parent'"):
            profiles.update(self.profile(first), self.sources)
        manifest(first / "workspace.yaml", parent=[{"source": str(second)}, {"source": str(first)}])
        with self.assertRaisesRegex(ValueError, "YAML mapping"):
            profiles.update(self.profile(first), self.sources)

    def test_update_reports_layer_named_parent_separately_from_parent_profile(self):
        layer, parent, child = [self.repo(name) for name in ("external layer", "parent profile", "child")]
        manifest(layer / "layer.yaml")
        layer_before = commit(layer, "First layer revision")
        manifest(parent / "workspace.yaml")
        profiles.update(self.profile(parent), self.sources)
        parent_before = commit(parent, "First parent profile revision")
        manifest(child / "workspace.yaml",
                 parent={"source": str(parent), "branch": "main"},
                 layers=[{"id": "parent", "source": str(layer), "branch": "main"}])
        profile = self.profile(child)
        with patch("sys.stdout", new_callable=io.StringIO):
            profiles.update(profile, self.sources)
        with patch("sys.stdout", new_callable=io.StringIO) as output:
            profiles.update(profile, self.sources)
        self.assertEqual(output.getvalue(), "")

        (layer / "marker").write_text("next layer revision")
        layer_after = commit(layer, "Update the layer named parent")
        with patch("sys.stdout", new_callable=io.StringIO) as output:
            profiles.update(profile, self.sources, "parent")
        self.assertEqual(output.getvalue(),
                         f"{profile.origin}: parent {layer}#layer.yaml: {layer_before} -> {layer_after}\n")

        (parent / "marker").write_text("next parent profile revision")
        parent_after = commit(parent, "Update the parent profile")
        with patch("sys.stdout", new_callable=io.StringIO) as output:
            profiles.update(profile, self.sources)
        self.assertEqual(output.getvalue(),
                         f"{profile.origin}: parent {parent}#workspace.yaml: {parent_before} -> {parent_after}\n")

    def test_update_rejects_malformed_old_pins_before_writing(self):
        layer, parent, child = [self.repo(name) for name in ("layer", "parent", "child")]
        manifest(layer / "layer.yaml")
        commit(layer, "Initial layer")
        manifest(parent / "workspace.yaml")
        profiles.update(self.profile(parent), self.sources)
        commit(parent, "Initial parent")
        manifest(child / "workspace.yaml",
                 parent={"source": str(parent), "branch": "main"},
                 layers=[{"id": "extra", "source": str(layer), "branch": "main"}])
        profile = self.profile(child)
        profiles.update(profile, self.sources)
        valid_lock = profile.lock.read_bytes()

        (layer / "marker").write_text("next layer revision")
        new_layer = commit(layer, "Update layer")
        (parent / "marker").write_text("next parent revision")
        new_parent = commit(parent, "Update parent")

        for name, select in (("parent", None), ("extra", None), ("extra", "extra")):
            for malformed in (None, [], {}):
                with self.subTest(name=name, select=select, pin=malformed):
                    lock = json.loads(valid_lock)
                    pins = lock if name == "parent" else lock["layers"]
                    pins[name] = malformed
                    original = json.dumps(lock, indent=1).encode() + b"\n"
                    profile.lock.write_bytes(original)
                    with patch("sys.stdout", new_callable=io.StringIO) as output:
                        with self.assertRaisesRegex(ValueError, rf"workspace\.lock.*{name}"):
                            profiles.update(profile, self.sources, select)
                    self.assertEqual(profile.lock.read_bytes(), original)
                    self.assertEqual(output.getvalue(), "")

        profile.lock.write_bytes(valid_lock)
        profiles.update(profile, self.sources)
        lock = self.lock(child)
        self.assertEqual(lock["parent"]["commit"], new_parent)
        self.assertEqual(lock["layers"]["extra"]["commit"], new_layer)

    def test_layer_order_deduplication_and_explicit_conflict_resolution(self):
        layer, parent, child = [self.repo(name) for name in ("external", "parent", "child")]
        (layer / "content").write_text("external")
        manifest(layer / "layer.yaml", contributes={
            "mounts": {"/target": "content"}})
        first = commit(layer, "External revision A")
        reference = {"id": "external", "source": str(layer), "branch": "main"}
        (parent / "parent-content").write_text("parent")
        manifest(parent / "workspace.yaml", layers=[reference],
                 contributes={"mounts": {"/parent": "parent-content"}})
        profiles.update(self.profile(parent), self.sources)
        commit(parent, "Parent pinned external A")
        (child / "content").write_text("child")
        options = {"parent": {"source": str(parent), "branch": "main"},
                   "layers": [reference, {"id": "second", "contributes": {
                       "mounts": {"/target": "content"}}}]}
        manifest(child / "workspace.yaml", **options)
        with self.assertRaisesRegex(ValueError, "Conflict for mounts /target: .*external.*second"):
            profiles.update(self.profile(child), self.sources)
        self.assertFalse((child / "workspace.lock").exists())
        options["conflicts"] = {"mounts": {"/target": "second"}}
        manifest(child / "workspace.yaml", **options)
        stack = profiles.update(self.profile(child), self.sources)
        self.assertEqual(list(stack.contributions), ["external", str(parent) + "#workspace.yaml (" +
                                                      git(parent, "rev-parse", "HEAD") + ")", "second"])
        self.assertEqual(stack.outputs("mounts")["/target"][0], child / "content")
        self.assertEqual(stack.outputs("mounts")["/parent"][0].read_text(), "parent")
        (layer / "content").write_text("revision B")
        commit(layer, "External revision B")
        previous = (child / "workspace.lock").read_bytes()
        with self.assertRaisesRegex(ValueError, f"Conflicting revisions: .*{first}"):
            profiles.update(self.profile(child), self.sources, "external")
        self.assertEqual((child / "workspace.lock").read_bytes(), previous)

    def test_relative_lock_relocates_and_tracks_only_stable_tags_of_its_major(self):
        layer, app = self.repo("neighbor"), self.repo("app")
        manifest(layer / "layer.yaml")
        commit(layer, "First stable")
        git(layer, "tag", "v1.2.0")
        (layer / "marker").write_text("pinned")
        pinned = commit(layer, "Latest stable")
        git(layer, "-c", "user.name=Test", "-c", "user.email=test@localhost",
            "tag", "-am", "Stable annotated", "v1.10.0")
        (layer / "marker").write_text("newer prerelease")
        commit(layer, "Unselected commit")
        git(layer, "tag", "v1.20.0-rc1")
        git(layer, "tag", "v2.0.0")
        manifest(app / "workspace.yaml",
                 layers=[{"id": "neighbor", "source": "../neighbor", "major": 1,
                          "contributes": {}}])
        profiles.update(self.profile(app), self.sources)
        self.assertEqual(self.lock(app)["layers"]["neighbor"]["commit"], pinned)
        self.assertEqual(self.lock(app)["layers"]["neighbor"]["source"], "../neighbor")
        commit(app, "Relocatable lock")
        other = self.root / "new host location"
        other.mkdir()
        for path in (layer, app):
            git(other, "clone", "-q", str(path), str(other / path.name))
        shutil.move(layer, self.root / "disconnected")
        clone = other / "app"
        stack = profiles.resolve(self.profile(clone), self.sources)
        self.assertEqual(stack.contributions["neighbor"].origin.source, str(other / "neighbor"))
        self.assertEqual(stack.contributions["neighbor"].origin.commit, pinned)

    def test_local_selection_rejects_unrelated_ancestry_and_bad_explicit_paths(self):
        app, profile = self.repo("app"), self.repo("external profile with spaces")
        for path in (app, profile):
            manifest(path / "workspace.yaml", layers=[])
            profiles.update(self.profile(path), self.sources)
            commit(path, "Base profile")
        self.assertIsNone(profiles.local_selection(app))
        folder = app / ".local"
        folder.mkdir()
        pointer = folder / "workspace-path"
        pointer.write_text("missing-parent\n")
        with self.assertRaisesRegex(ValueError, "absolute path"):
            profiles.local_selection(app)
        pointer.write_text(str(profile) + "\n")
        self.assertEqual(profiles.local_selection(app), profile)
        with self.assertRaisesRegex(ValueError, "does not inherit from the team profile"):
            profiles.verify_team_ancestry(profiles.resolve(self.profile(profile), self.sources), app)
        manifest(profile / "workspace.yaml", parent={"source": str(app), "branch": "main"})
        stack = profiles.update(self.profile(profile), self.sources)
        profiles.verify_team_ancestry(stack, app)

    def test_concurrent_updates_leave_a_complete_lock_and_source_failure_is_atomic(self):
        owner = self.repo("owner")
        refs = []
        expected = {}
        for name in ("first", "second"):
            source = self.repo(name)
            manifest(source / "layer.yaml")
            commit(source, "Initial version")
            refs.append({"id": name, "source": str(source), "branch": "main"})
        manifest(owner / "workspace.yaml", layers=refs)
        profiles.update(self.profile(owner), self.sources)
        for ref in refs:
            source = Path(ref["source"])
            (source / "marker").write_text(ref["id"])
            expected[ref["id"]] = commit(source, "Changed version")
        script = ("from pathlib import Path; import sys; from workspace_profiles import *; "
                  "owner, root, selected = sys.argv[1:]; root = Path(root); "
                  "update(Profile(Path(owner), Origin(owner)), "
                  "GitSources(root/'objects', root/'exports'), selected)")
        environment = {**os.environ, "PYTHONPATH": str(RUNTIME)}
        jobs = [subprocess.Popen([sys.executable, "-c", script, str(owner), str(self.root), name],
                                 env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                for name in expected]
        for job in jobs:
            _, stderr = job.communicate(timeout=20)
            self.assertEqual(job.returncode, 0, stderr)
        self.assertEqual({name: pin["commit"] for name, pin in self.lock(owner)["layers"].items()}, expected)
        previous = (owner / "workspace.lock").read_bytes()
        Path(refs[0]["source"]).rename(self.root / "unreachable")
        with self.assertRaisesRegex(ValueError, "/first"):
            profiles.update(self.profile(owner), self.sources)
        self.assertEqual((owner / "workspace.lock").read_bytes(), previous)


if __name__ == "__main__":
    unittest.main()
