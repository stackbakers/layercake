"""Validate template composition without contacting Docker or starting containers."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from infra.project_config import read_devcontainer

ROOT = Path(__file__).resolve().parents[1] / "template"


@unittest.skipUnless(shutil.which('docker'), 'Docker CLI is unavailable')
class TemplateComposeTests(unittest.TestCase):
    def config(self, project):
        with tempfile.TemporaryDirectory() as home:
            environment = dict(os.environ, HOME=home, COMPOSE_PROJECT_NAME=project,
                               SSH_AUTH_SOCK=home + '/agent.sock')
            command = ['docker', 'compose', '--env-file', str(ROOT / '.env.example'),
                       '-f', str(ROOT / 'docker-compose.yml')]
            result = subprocess.run(command + ['config', '--format', 'json'], cwd=ROOT,
                                    env=environment, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

    def test_project_names_isolate_images_containers_and_home_volumes(self):
        devcontainer = read_devcontainer(ROOT)
        service = devcontainer['service']
        self.assertIn(service, devcontainer['runServices'])
        for project in ('example-one', 'example-two'):
            with self.subTest(project=project):
                config = self.config(project)
                self.assertEqual(set(config['services']), {service})
                dev = config['services'][service]
                self.assertEqual(dev['image'], project + ':latest')
                self.assertEqual(dev['container_name'], project)
                self.assertEqual(config['volumes']['home']['name'], project + '_home')

    def test_default_docker_access_and_unique_workspace_mount(self):
        config = self.config('example')
        service = config['services'][read_devcontainer(ROOT)['service']]
        mounts = service['volumes']
        self.assertEqual(sum(m['target'] == '/workspace' for m in mounts), 1)
        sockets = [m for m in mounts if m['target'] == '/var/run/docker-host.sock']
        self.assertEqual(len(sockets), 1)
        self.assertFalse(sockets[0]['bind']['create_host_path'])
        self.assertEqual(service['entrypoint'],
                         ['sudo', '-n', '-E', '/usr/local/libexec/docker-session'])


if __name__ == '__main__':
    unittest.main()
