"""Verify initialization in isolated project copies without starting Docker."""
from pathlib import Path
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
                     'infra/init.sh', '.devcontainer/devcontainer.json'):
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


if __name__ == '__main__':
    unittest.main()
