"""JSONC, ordered Compose files and Docker prefix/context regression coverage."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "template"
spec = importlib.util.spec_from_file_location('config_test_dev', ROOT / 'infra/dev-container.py')
dev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dev)


class ProjectConfigTests(unittest.TestCase):
    def test_compose_uses_single_default_configuration(self):
        with patch.object(dev, 'run') as run:
            dev.compose('config', '--quiet')
            self.assertEqual(run.call_args.args, (*dev.DOCKER, 'compose', '-f',
                str(ROOT / 'docker-compose.yml'), 'config', '--quiet'))

    def test_jsonc_preserves_strings_and_accepts_comments_and_trailing_commas(self):
        source = r'''{
            // String content must remain literal, even with escaped quotes.
            "url": "https://example.test/a//b/*c*/",
            "escaped": "\"//not a comment",
            "backslash": "\\",
            /* multiline
               comment */ "values": [1, 2,],
        }'''
        self.assertEqual(dev.project.loads_jsonc(source), {
            'url': 'https://example.test/a//b/*c*/', 'escaped': '"//not a comment',
            'backslash': '\\', 'values': [1, 2]})

    def test_invalid_jsonc_is_not_silently_repaired(self):
        for source in ('{"key": /* unterminated', '{"value":1 /*comment*/ 2}', '{unquoted:1}'):
            with self.subTest(source=source), self.assertRaises(ValueError):
                dev.project.loads_jsonc(source)

    def test_compose_uses_all_files_in_order_with_paths_containing_spaces(self):
        with tempfile.TemporaryDirectory(prefix='project with spaces ') as directory:
            root = Path(directory)
            (root / '.devcontainer').mkdir()
            (root / 'docker-compose.yml').write_text('services: {}\n')
            (root / '.devcontainer/override.yml').write_text('services: {}\n')
            (root / '.devcontainer/devcontainer.json').write_text('''{
              // VS Code configuration
              "service": "dev",
              "dockerComposeFile": ["../docker-compose.yml", "override.yml",],
            }''')
            with patch.object(dev, 'ROOT', root), patch.object(dev, 'run', return_value='{}') as run:
                dev.compose('config', '--format', 'json', capture=True)
                self.assertEqual(run.call_args.args, (*dev.DOCKER, 'compose',
                    '-f', str(root / 'docker-compose.yml'),
                    '-f', str(root / '.devcontainer/override.yml'), 'config', '--format', 'json'))

    def test_make_actions_use_same_jsonc_file_list_and_command_arguments(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / '.devcontainer').mkdir()
            (root / 'base.yml').write_text('services: {}\n')
            (root / 'override.yml').write_text('services: {}\n')
            (root / '.devcontainer/devcontainer.json').write_text('''{
              "service": "actual-dev", // not the first YAML service
              "dockerComposeFile": ["../base.yml", "../override.yml",],
            }''')
            commands = {'build': ['build', 'actual-dev'], 'stop': ['stop', 'actual-dev'],
                'rebuild': ['build', '--no-cache', 'actual-dev'],
                'down': ['down'], 'config': ['config', '--quiet'],
                'shell': ['exec', '-e', 'TERM=test', '-e', 'VTE_VERSION=1234',
                    '-e', 'DISPLAY=:7', '-e', 'COLORTERM=truecolor', 'actual-dev', 'bash', '-l'],
                'tmux': ['exec', '-e', 'TERM=test', '-e', 'VTE_VERSION=1234',
                    '-e', 'DISPLAY=:7', '-e', 'COLORTERM=truecolor',
                    'actual-dev', 'tmux', '-u', 'new-session', '-A', '-s', 'docker']}
            for action, command in commands.items():
                for timezone in (None, '', 'Etc/UTC'):
                    environment = {'TERM': 'test', 'VTE_VERSION': '1234', 'DISPLAY': ':7',
                        'COLORTERM': 'host-value', 'CONTAINER_SHELL': 'bash -l', 'TMUX': 'tmux -u'}
                    if timezone is not None:
                        environment['TZ'] = timezone
                    expected_command = command
                    if timezone and action in ('shell', 'tmux'):
                        expected_command = ['exec', '-e', 'TZ=Etc/UTC', *command[1:]]
                    with self.subTest(action=action, timezone=timezone), patch.object(dev, 'ROOT', root), \
                            patch('sys.argv', ['dev-container.py', action]), \
                            patch.dict(os.environ, environment, clear=True), \
                            patch.object(dev, 'run') as run:
                        dev.main()
                        self.assertEqual(run.call_args.args, (*dev.DOCKER, 'compose',
                            '-f', str(root / 'base.yml'), '-f', str(root / 'override.yml'), *expected_command))

    def test_make_and_engine_commands_share_docker_prefix(self):
        with patch.dict(os.environ, {'DOCKER_CMD': 'docker --context "local context"'}):
            spec = importlib.util.spec_from_file_location('prefix_dev', ROOT / 'infra/dev-container.py')
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        with patch.object(module, 'run', return_value='{}') as run:
            module.docker_json('info')
            self.assertEqual(run.call_args.args, ('docker', '--context', 'local context', 'info'))
        with patch.object(module.engine.subprocess, 'check_output', return_value='{}') as output:
            module.engine.docker_json('info')
            self.assertEqual(output.call_args.args[0], ['docker', '--context', 'local context', 'info'])

    def test_explicit_context_selects_matching_engine_endpoint(self):
        with patch.object(dev.engine, 'DOCKER', ['docker', '--context', 'chosen']), \
                patch.dict(os.environ, {'DOCKER_CONTEXT': 'other', 'DOCKER_HOST': 'unix:///wrong'}), \
                patch.object(dev.engine, 'docker_json', return_value=[{
                    'Endpoints': {'docker': {'Host': 'unix:///chosen.sock'}}}]) as query:
            self.assertEqual(dev.engine.local_endpoint(), 'unix:///chosen.sock')
            query.assert_called_once_with('context', 'inspect', 'chosen')

    def test_explicit_host_overrides_environment_and_rejects_remote_endpoints(self):
        for arguments in (['--host', 'unix:///chosen.sock'], ['-Hunix:///chosen.sock'], ['--host=unix:///chosen.sock']):
            with self.subTest(arguments=arguments), patch.object(dev.engine, 'DOCKER', ['docker', *arguments]), \
                    patch.dict(os.environ, {'DOCKER_CONTEXT': 'other', 'DOCKER_HOST': 'unix:///wrong'}):
                self.assertEqual(dev.engine.local_endpoint(), 'unix:///chosen.sock')
        with patch.object(dev.engine, 'DOCKER', ['docker', '--context=remote']), \
                patch.object(dev.engine, 'docker_json', return_value=[{'Endpoints': {'docker': {'Host': 'ssh://host'}}}]):
            with self.assertRaisesRegex(ValueError, 'local Unix-socket'):
                dev.engine.local_endpoint()


if __name__ == '__main__':
    unittest.main()
