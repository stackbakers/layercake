"""Verify initialization in isolated project copies without starting Docker."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class InitTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name in ('Makefile', '.env.example', 'docker-compose.yml', 'docker-compose.dev.yml',
                     'infra/project_config.py', 'infra/dev-container.py',
                     'infra/security/prepare.py', 'infra/security/engine-container.py',
                     '.devcontainer/devcontainer.json'):
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
        self.docker = self.root / "docker-probe"
        self.docker.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > compose-args\nexit 0\n')
        self.docker.chmod(0o700)

    def run_init(self):
        return subprocess.run(
            ["make", "init", f"DOCKER_CMD={self.docker}"],
            cwd=self.root, capture_output=True, text=True, check=False,
        )

    def test_fresh_init_copies_example_and_validates_compose(self):
        result = self.run_init()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            (self.root / ".env").read_bytes(), (self.root / ".env.example").read_bytes()
        )
        self.assertEqual(
            (self.root / "compose-args").read_text().splitlines(),
            ["compose", "-f", str(self.root / "docker-compose.yml"), "config", "--quiet"],
        )

    def test_repeated_init_preserves_existing_configuration(self):
        content = b"COMPOSE_PROJECT_NAME=existing\nTZ=UTC\nCUSTOM_SETTING=keep\n"
        path = self.root / ".env"
        path.write_bytes(content)
        for _ in range(2):
            result = self.run_init()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(path.read_bytes(), content)

    def test_config_includes_docker_override_only_when_requested(self):
        for access in ('0', '1'):
            with self.subTest(access=access):
                result = subprocess.run(
                    ['make', 'config', f'DOCKER_CMD={self.docker}', f'DOCKER_ACCESS={access}'],
                    cwd=self.root, capture_output=True, text=True, check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                expected = ['compose', '-f', str(self.root / 'docker-compose.yml')]
                if access == '1':
                    expected += ['-f', str(self.root / 'docker-compose.dev.yml')]
                self.assertEqual(
                    (self.root / 'compose-args').read_text().splitlines(),
                    expected + ['config', '--quiet'],
                )

    def test_failed_compose_validation_preserves_invalid_configuration(self):
        content = b"COMPOSE_PROJECT_NAME=\n"
        path = self.root / ".env"
        path.write_bytes(content)
        self.docker.write_text('#!/bin/sh\necho "project name required" >&2\nexit 1\n')
        result = self.run_init()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("project name required", result.stderr)
        self.assertIn("compose configuration is invalid", result.stderr)
        self.assertEqual(path.read_bytes(), content)

    def test_make_actions_accept_jsonc_and_alternate_compose_files(self):
        (self.root / '.env').write_text('COMPOSE_PROJECT_NAME=project-name\n')
        (self.root / 'docker-compose.yml').unlink()
        (self.root / 'base.yml').write_text('services:\n  actual-dev:\n    image: example\n')
        (self.root / '.devcontainer/override.yml').write_text('services: {}\n')
        path = self.root / '.devcontainer/devcontainer.json'
        source = '''{
          // Keep custom names and formatting through Make actions.
          "service" /* comment */: "actual-dev",
          "dockerComposeFile": ["../base.yml", "override.yml",],
        }'''
        path.write_text(source)
        stub = self.root / 'docker-stub.py'
        stub.write_text('import json,sys\nfrom pathlib import Path\n'
                        'Path("docker-args.json").write_text(json.dumps(sys.argv[1:]))\n')
        env = dict(os.environ, DOCKER_CMD='python3 ' + str(stub))
        prefix = ['compose', '-f', str(self.root / 'base.yml'), '-f',
                  str(self.root / '.devcontainer/override.yml')]
        for target, suffix in {'build': ['build', 'actual-dev'], 'stop': ['stop', 'actual-dev'],
                               'rebuild': ['build', '--no-cache', 'actual-dev'],
                               'config': ['config', '--quiet'], 'down': ['down']}.items():
            with self.subTest(target=target):
                subprocess.run(['make', target], cwd=self.root, env=env, text=True,
                               capture_output=True, check=True)
                self.assertEqual(json.loads((self.root / 'docker-args.json').read_text()), prefix + suffix)
                self.assertEqual(path.read_text(), source)

    def test_init_preserves_custom_service_and_compose_file(self):
        (self.root / 'docker-compose.yml').rename(self.root / 'base.yml')
        path = self.root / '.devcontainer/devcontainer.json'
        source = '{"service" /* label */: "devenv-template", "dockerComposeFile": "../base.yml",}'
        path.write_text(source)
        compose_source = (self.root / 'base.yml').read_text()
        result = self.run_init()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(path.read_text(), source)
        self.assertEqual((self.root / 'base.yml').read_text(), compose_source)

    def test_init_preserves_standard_service_and_jsonc_comments(self):
        path = self.root / '.devcontainer/devcontainer.json'
        path.write_text('''{
          // devenv-template remains literal in this comment.
          "service" /* label */: "devenv-template",
          "name": "devenv-template",
          "runServices": ["devenv-template",],
          "dockerComposeFile": "../docker-compose.yml",
        }''')
        source = path.read_text()
        result = self.run_init()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(path.read_text(), source)


if __name__ == "__main__":
    unittest.main()
