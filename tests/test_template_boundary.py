"""Exercise the delivered tree outside the source repository without a daemon."""
import importlib.util
import json
import os
import re
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
TEMPLATE = REPO / 'template'
spec = importlib.util.spec_from_file_location('boundary_dev', TEMPLATE / 'infra/dev-container.py')
dev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dev)


class TemplateBoundaryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / 'project'
        shutil.copytree(TEMPLATE, self.root, symlinks=True,
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        self.rules = self.root / 'project/interactive-env.json'
        self.stub = self.root / 'docker-stub.py'
        self.stub.write_text('import json,sys\nfrom pathlib import Path\n'
                             'Path("arguments.json").write_text(json.dumps(sys.argv[1:]))\n')

    def make(self, target, host=None):
        environment = {'PATH': os.environ['PATH'], 'HOME': str(self.root),
                       'DOCKER_CMD': 'python3 ' + str(self.stub)}
        environment.update(host or {})
        return subprocess.run(['make', '--no-print-directory', target], cwd=self.root,
                              env=environment, text=True, capture_output=True)

    def arguments(self):
        return json.loads((self.root / 'arguments.json').read_text())

    def test_tree_has_no_development_state_and_links_stay_inside(self):
        for path in self.root.rglob('*'):
            relative = path.relative_to(self.root)
            self.assertFalse(path.is_symlink(), str(relative))
            self.assertNotIn(path.name, ('openspec', 'tests', 'requirements-dev.txt',
                                         '.agent-delivery', 'node_modules', '.local', '.git',
                                         'acceptance-verification-retention.md'))
            if path.suffix == '.md':
                for target in re.findall(r'\]\(([^)]+)\)', path.read_text()):
                    target = target.split('#', 1)[0]
                    if not target or '://' in target:
                        continue
                    resolved = (path.parent / target).resolve()
                    self.assertTrue(resolved.is_file(), str(relative) + ': ' + target)
                    self.assertTrue(resolved.is_relative_to(self.root), str(relative) + ': ' + target)
            if path.is_symlink():
                self.assertTrue(path.exists(), str(relative))
                self.assertTrue(path.resolve().is_relative_to(self.root), str(relative))
        for path in (TEMPLATE / 'infra').rglob('*'):
            if path.is_file() and '__pycache__' not in path.parts:
                adapter = REPO / 'infra' / path.relative_to(TEMPLATE / 'infra')
                # Runtime/data sources are canonical; executable root entries are
                # regular forwarding files, never links or a second implementation.
                if path.suffix in ('.py', '.sh'):
                    self.assertTrue(adapter.is_file(), str(adapter))
                    self.assertFalse(adapter.is_symlink(), str(adapter))
                    self.assertIn('template/', adapter.read_text())

    def test_all_docker_copy_inputs_are_local_or_external_stages(self):
        source = (self.root / 'infra/Dockerfile').read_text()
        external = []
        for line in source.splitlines():
            if not line.startswith('COPY '):
                continue
            args = shlex.split(line)[1:]
            if args[0].startswith('--from='):
                external.append(args[0])
                continue
            inputs = [arg for arg in args[:-1] if not arg.startswith('--')]
            for value in inputs:
                path = self.root / value
                self.assertTrue(path.exists(), value)
                self.assertTrue(path.resolve().is_relative_to(self.root), value)
        self.assertEqual(external, ['--from=node', '--from=node'])
        self.assertIn('FROM node:24-bookworm-slim AS node', source)

    def test_root_adapter_keeps_development_project_root(self):
        self.stub.write_text('import json,os,sys\nfrom pathlib import Path\n'
                             'Path(os.environ["PROBE"]).write_text(json.dumps({"cwd": os.getcwd(), "args": sys.argv[1:]}))\n')
        output = self.root / 'root-adapter.json'
        environment = dict(os.environ, DOCKER_CMD='python3 ' + str(self.stub), PROBE=str(output))
        result = subprocess.run(['python3', str(REPO / 'infra/dev-container.py'), 'build'],
                                cwd=self.root, env=environment, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        document = json.loads(output.read_text())
        self.assertEqual(Path(document['cwd']), REPO)
        self.assertEqual(document['args'], ['compose', '-f', str(REPO / 'docker-compose.yml'),
                                            'build', 'devenv-template'])

    def test_project_bootstrap_and_extensions(self):
        self.assertNotIn('requirements-dev', (self.root / 'Makefile').read_text())
        (self.root / 'project.mk').write_text('bootstrap-project:\n\t@touch application-ready\n'
                                             'project-check:\n\t@test -f application-ready\n')
        for target in ('bootstrap', 'project-check', 'init', 'build', 'config'):
            result = self.make(target)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / '.venv').exists())
        config = json.loads((self.root / '.devcontainer/devcontainer.json').read_text())
        (self.root / 'compose.project.yml').write_text('services:\n  extra:\n    image: example\n')
        config['dockerComposeFile'].append('../compose.project.yml')
        (self.root / '.devcontainer/devcontainer.json').write_text(json.dumps(config))
        result = self.make('config')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.arguments(), ['compose', '-f', str(self.root / 'docker-compose.yml'),
                                          '-f', str(self.root / 'compose.project.yml'), 'config', '--quiet'])

    @unittest.skipUnless(shutil.which('docker'), 'Docker CLI is unavailable')
    def test_real_compose_resolves_project_extension_without_daemon(self):
        config = json.loads((self.root / '.devcontainer/devcontainer.json').read_text())
        (self.root / 'compose.project.yml').write_text('services:\n  extra:\n    image: example:latest\n')
        config['dockerComposeFile'].append('../compose.project.yml')
        (self.root / '.devcontainer/devcontainer.json').write_text(json.dumps(config))
        environment = dict(os.environ, DOCKER_CMD='docker', COMPOSE_PROJECT_NAME='isolated',
                           SSH_AUTH_SOCK=str(self.root / 'ssh.sock'), HOME=str(self.root))
        result = subprocess.run(['python3', 'infra/dev-container.py', 'config'], cwd=self.root,
                                env=environment, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        args = ['docker', 'compose', '--env-file', '.env.example', '-f', 'docker-compose.yml',
                '-f', 'compose.project.yml', 'config', '--format', 'json']
        result = subprocess.run(args, cwd=self.root, env=environment, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        document = json.loads(result.stdout)
        self.assertIn('extra', document['services'])
        build = document['services']['devenv-template']['build']
        self.assertEqual(Path(build['context']), self.root)
        self.assertTrue((Path(build['context']) / build['dockerfile']).is_file())

    @unittest.skipUnless(shutil.which('docker'), 'Docker CLI is unavailable')
    def test_root_compose_adapter_uses_canonical_build_and_development_workspace(self):
        environment = dict(os.environ, COMPOSE_PROJECT_NAME='development-probe',
                           SSH_AUTH_SOCK='/tmp/ssh.sock')
        result = subprocess.run(['docker', 'compose', '-f', str(REPO / 'docker-compose.yml'),
                                 'config', '--format', 'json'], cwd=REPO,
                                env=environment, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        service = json.loads(result.stdout)['services']['devenv-template']
        self.assertEqual(Path(service['build']['context']), TEMPLATE)
        self.assertEqual(service['build']['dockerfile'], 'infra/Dockerfile')
        workspace = next(mount for mount in service['volumes'] if mount['target'] == '/workspace')
        self.assertEqual(Path(workspace['source']), REPO)
        self.assertEqual(service['entrypoint'], ['sudo', '-n', '-E', '/usr/local/libexec/docker-session'])

    def exec_values(self, args):
        index = args.index('exec') + 1
        values = {}
        while args[index] == '-e':
            key, value = args[index + 1].split('=', 1)
            values[key] = value
            index += 2
        return values, args[index:]

    def test_both_make_entries_preserve_defaults_and_literal_custom_rules(self):
        literal = 'a b;$(touch injected) `echo bad` "quoted"\nsecond=part'
        for action in ('shell', 'tmux'):
            for host in ({}, {'TZ': '', 'TERM': '', 'DISPLAY': '', 'VTE_VERSION': ''},
                         {'TZ': 'UTC', 'TERM': 'test', 'VTE_VERSION': '1234', 'DISPLAY': ':7'}):
                with self.subTest(action=action, host=host):
                    result = self.make(action, host)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    expected = {name: host.get(name, '') for name in ('TERM', 'VTE_VERSION', 'DISPLAY')}
                    expected['COLORTERM'] = 'truecolor'
                    if host.get('TZ'):
                        expected['TZ'] = host['TZ']
                    self.assertEqual(self.exec_values(self.arguments())[0], expected)
            self.rules.write_text(json.dumps({'EXTRA': {'mode': 'host', 'missing': 'omit', 'empty': 'empty'},
                'FIXED': {'mode': 'value', 'value': literal}, 'DISPLAY': {'mode': 'disabled'},
                'COLORTERM': {'mode': 'value', 'value': 'project'}}))
            result = self.make(action, {'EXTRA': literal, 'DISPLAY': ':1'})
            self.assertEqual(result.returncode, 0, result.stderr)
            values, command = self.exec_values(self.arguments())
            self.assertEqual(values['EXTRA'], literal)
            self.assertEqual(values['FIXED'], literal)
            self.assertEqual(values['COLORTERM'], 'project')
            self.assertNotIn('DISPLAY', values)
            self.assertFalse((self.root / 'injected').exists())
            if action == 'tmux':
                self.assertEqual(command, ['devenv-template', 'tmux', 'new-session', '-A', '-s', 'docker'])
            self.rules.write_text('{}')

    def test_missing_and_empty_are_independent(self):
        for missing in ('omit', 'empty'):
            for empty in ('omit', 'empty'):
                self.rules.write_text(json.dumps({'EXTRA': {'mode': 'host', 'missing': missing, 'empty': empty}}))
                for host, policy in (({}, missing), ({'EXTRA': ''}, empty), ({'EXTRA': 'set'}, 'set')):
                    with self.subTest(missing=missing, empty=empty, host=host):
                        values = dev.interactive.exec_environment(self.root, host)
                        self.assertEqual('EXTRA=' in values, policy == 'empty')
                        self.assertEqual('EXTRA=set' in values, policy == 'set')
        self.rules.unlink()
        self.assertEqual(dev.interactive.exec_environment(self.root, {}),
                         ['-e', 'TERM=', '-e', 'VTE_VERSION=', '-e', 'DISPLAY=', '-e', 'COLORTERM=truecolor'])

    def test_invalid_rules_fail_before_any_docker_invocation(self):
        invalid = ['[]', '{', '{"A": {"mode": "disabled"}, "A": {"mode": "disabled"}}']
        for rule in (None, [], {'mode': 'unknown'}, {'mode': []}, {'mode': 'host'},
                     {'mode': 'host', 'missing': 'omit', 'empty': False},
                     {'mode': 'disabled', 'value': 'conflict'}, {'mode': 'value', 'value': 3},
                     {'mode': 'value', 'value': 'bad\0value'},
                     {'mode': 'value', 'value': 'ok', 'missing': 'omit'}):
            invalid.append(json.dumps({'A': rule}))
        invalid.append(json.dumps({'BAD-NAME': {'mode': 'disabled'}}))
        for document in invalid:
            for action in ('shell', 'tmux'):
                with self.subTest(document=document, action=action):
                    self.rules.write_text(document)
                    with patch.object(dev, 'ROOT', self.root), patch.object(dev, 'run') as run, \
                            patch('sys.argv', ['dev-container.py', action]):
                        with self.assertRaises(SystemExit) as error:
                            dev.main()
                        self.assertEqual(error.exception.code, 1)
                        run.assert_not_called()

    def test_new_tmux_and_repeat_attach_receive_current_exec_environment(self):
        # Docker substitute models both branches of tmux new-session -A.
        self.stub.write_text('''import json,sys
from pathlib import Path
p=Path('session-state.json')
args=sys.argv[1:]
state=json.loads(p.read_text()) if p.exists() else {'calls': []}
state['calls'].append({'kind': 'attach' if len(state['calls']) else 'new', 'args': args})
p.write_text(json.dumps(state))
''')
        self.rules.write_text(json.dumps({'EXTRA': {'mode': 'host', 'missing': 'omit', 'empty': 'omit'}}))
        for value in ('first', 'second'):
            result = self.make('tmux', {'EXTRA': value})
            self.assertEqual(result.returncode, 0, result.stderr)
        calls = json.loads((self.root / 'session-state.json').read_text())['calls']
        self.assertEqual([call['kind'] for call in calls], ['new', 'attach'])
        for call, value in zip(calls, ('first', 'second')):
            values, command = self.exec_values(call['args'])
            self.assertEqual(values['EXTRA'], value)
            self.assertEqual(command, ['devenv-template', 'tmux', 'new-session', '-A', '-s', 'docker'])


if __name__ == '__main__':
    unittest.main()
