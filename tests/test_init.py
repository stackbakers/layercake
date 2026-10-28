"""Verify initialization in isolated project copies without starting Docker."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class InitTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name in ('Makefile', '.env.example', 'docker-compose.yml',
                     'infra/init.sh', 'infra/project_config.py', 'infra/dev-container.py',
                     'infra/security/prepare.py', 'infra/security/engine-container.py',
                     '.devcontainer/devcontainer.json'):
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)

    def run_target(self, target, input=''):
        subprocess.run(['make', target], cwd=self.root, input=input, text=True,
                       capture_output=True, check=True)
        return (self.root / '.env').read_text()

    def test_fresh_init_sets_project_image(self):
        env = self.run_target('init', 'sample-project\n')
        self.assertIn('COMPOSE_PROJECT_NAME=sample-project\n', env)
        self.assertIn('COMPOSE_IMAGE_NAME=sample-project:latest\n', env)
        self.assertIn('  sample-project:', (self.root / 'docker-compose.yml').read_text())

    def test_ensure_backfills_missing_and_empty_image_without_prompt(self):
        for image in ('', 'COMPOSE_IMAGE_NAME=\n'):
            with self.subTest(image=image):
                (self.root / '.env').write_text('COMPOSE_PROJECT_NAME=existing\n' + image)
                env = self.run_target('ensure-env')
                self.assertIn('COMPOSE_IMAGE_NAME=existing:latest\n', env)
                self.assertEqual(self.run_target('ensure-env'), env)

    def test_custom_image_and_other_settings_survive_reinitialization(self):
        (self.root / '.env').write_text(
            'COMPOSE_PROJECT_NAME=old\nCOMPOSE_IMAGE_NAME=registry.example/team/dev:v2\nTZ=UTC\n')
        env = self.run_target('init', 'new\n')
        self.assertIn('COMPOSE_PROJECT_NAME=new\n', env)
        self.assertIn('COMPOSE_IMAGE_NAME=registry.example/team/dev:v2\n', env)
        self.assertIn('TZ=UTC\n', env)
        self.assertEqual(self.run_target('ensure-env'), env)

    def test_make_actions_accept_jsonc_and_alternate_compose_files(self):
        (self.root / '.env').write_text('COMPOSE_PROJECT_NAME=project-name\n')
        (self.root / 'docker-compose.yml').unlink()
        (self.root / 'base.yml').write_text('services:\n  actual-dev:\n    image: example\n')
        (self.root / '.devcontainer/override.yml').write_text('services: {}\n')
        path = self.root / '.devcontainer/devcontainer.json'
        source = '''{
          // Keep custom names and formatting through ensure-env.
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
        self.run_target('init', 'custom-project\n')
        self.assertEqual(path.read_text(), source)
        self.assertIn('  devenv-template:', (self.root / 'base.yml').read_text())

    def test_init_renames_standard_service_without_removing_jsonc_comments(self):
        path = self.root / '.devcontainer/devcontainer.json'
        path.write_text('''{
          // devenv-template remains literal in this comment.
          "service" /* label */: "devenv-template",
          "name": "devenv-template",
          "runServices": ["devenv-template",],
          "dockerComposeFile": "../docker-compose.yml",
        }''')
        self.run_target('init', 'renamed\n')
        self.assertIn('"service" /* label */: "renamed"', path.read_text())
        self.assertIn('// devenv-template remains literal in this comment.', path.read_text())
        self.assertIn('"runServices": ["renamed",]', path.read_text())


if __name__ == '__main__':
    unittest.main()
