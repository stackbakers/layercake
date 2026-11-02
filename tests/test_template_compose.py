"""Validate template composition without contacting Docker or starting containers."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from infra.project_config import read_devcontainer

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('docker'), 'Docker CLI is unavailable')
class TemplateComposeTests(unittest.TestCase):
    def config(self, project, docker_access=False):
        with tempfile.TemporaryDirectory() as home:
            environment = dict(os.environ, HOME=home, COMPOSE_PROJECT_NAME=project,
                               SSH_AUTH_SOCK=home + '/agent.sock')
            command = ['docker', 'compose', '--env-file', str(ROOT / '.env.example'),
                       '-f', str(ROOT / 'docker-compose.yml')]
            if docker_access:
                command += ['-f', str(ROOT / 'docker-compose.dev.yml')]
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

    def test_host_socket_requires_override_and_workspace_mount_is_unique(self):
        for access in (False, True):
            with self.subTest(docker_access=access):
                config = self.config('example', access)
                mounts = config['services'][read_devcontainer(ROOT)['service']]['volumes']
                self.assertEqual(sum(m['target'] == '/workspace' for m in mounts), 1)
                sockets = [m for m in mounts if m['target'] == '/var/run/docker-host.sock']
                self.assertEqual(len(sockets), int(access))
                if sockets:
                    self.assertFalse(sockets[0]['bind']['create_host_path'])


if __name__ == '__main__':
    unittest.main()
