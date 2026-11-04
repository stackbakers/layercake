"""Root skill entries execute canonical sources and preserve project ownership."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
DELIVERY = Path('.agents/skills/delegate-change/scripts')
VM = Path('.agents/skills/provision-vm/scripts/provision-vm.py')


class SkillAdapterTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def python(self, source, *args, cwd=None, env=None):
        result = subprocess.run([sys.executable, '-c', source, *map(str, args)],
                                cwd=cwd or self.root, env=env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_root_imports_all_delivery_modules_from_template(self):
        modules = sorted(path.stem for path in (REPO / 'template' / DELIVERY / 'delivery').glob('*.py')
                         if path.stem != '__init__')
        for scripts in (REPO / DELIVERY, REPO / 'template' / DELIVERY):
            with self.subTest(scripts=scripts):
                origins = self.python('''
import importlib, json, sys
sys.path.insert(0, sys.argv[1])
print(json.dumps({name: importlib.import_module('delivery.' + name).__file__
                  for name in json.loads(sys.argv[2])}))
''', scripts, json.dumps(modules))
                for name, origin in origins.items():
                    self.assertEqual(Path(origin), REPO / 'template' / DELIVERY / 'delivery' / (name + '.py'))

    def test_root_delivery_package_has_no_parallel_module_implementations(self):
        package = REPO / DELIVERY / 'delivery'
        self.assertEqual(sorted(path.name for path in package.glob('*.py')), ['__init__.py'])
        for path in (package / '__init__.py', REPO / DELIVERY / 'agent-delivery', REPO / VM):
            self.assertTrue(path.is_file())
            self.assertFalse(path.is_symlink())

    def test_root_cli_dispatches_to_canonical_main_with_original_arguments_and_cwd(self):
        document = self.python('''
import json, os, runpy, sys
sys.path.insert(0, sys.argv[1])
from delivery import cli
def main():
    print(json.dumps({'source': cli.__file__, 'cwd': os.getcwd(), 'argv': sys.argv[1:]}))
    return 37
cli.main = main
entry = sys.argv[2]
sys.argv = [entry, 'help', 'literal value;$(false)']
try:
    runpy.run_path(entry, run_name='__main__')
except SystemExit as error:
    assert error.code == 37, error.code
else:
    raise AssertionError('CLI did not propagate its exit status')
''', REPO / DELIVERY, REPO / DELIVERY / 'agent-delivery')
        self.assertEqual(Path(document['source']), REPO / 'template' / DELIVERY / 'delivery/cli.py')
        self.assertEqual(Path(document['cwd']), self.root)
        self.assertEqual(document['argv'], ['help', 'literal value;$(false)'])

    def test_root_delivery_cli_uses_calling_project_config_and_canonical_resources(self):
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        policy = self.root / '.agent-delivery/config.json'
        policy.parent.mkdir()
        policy.write_text('{}')
        nested = self.root / 'application'
        nested.mkdir()
        result = subprocess.run([sys.executable, str(REPO / DELIVERY / 'agent-delivery'),
                                 'config', 'show', '--json'], cwd=nested, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        sources = json.loads(result.stdout)['sources']
        self.assertEqual(Path(sources['team']), policy)
        self.assertEqual(Path(sources['defaults']),
                         REPO / 'template/.agents/skills/delegate-change/config/defaults.json')
        self.assertFalse((self.root / 'template').exists())

    def copy_vm_entries(self):
        for relative in (VM, Path('template') / VM):
            target = self.root / relative
            target.parent.mkdir(parents=True)
            shutil.copy2(REPO / relative, target)
        (self.root / '.env').write_text('COMPOSE_PROJECT_NAME=root-project\n')
        (self.root / 'template/.env').write_text('COMPOSE_PROJECT_NAME=template-project\n')
        outside = self.root / 'unrelated'
        outside.mkdir()
        return outside

    def test_root_vm_cli_keeps_root_project_from_unrelated_cwd(self):
        outside = self.copy_vm_entries()
        environment = dict(os.environ)
        environment.pop('COMPOSE_PROJECT_NAME', None)
        for prefix, project in (('', 'root-project'), ('template/', 'template-project')):
            with self.subTest(prefix=prefix):
                result = subprocess.run([sys.executable, str(self.root / prefix / VM),
                                         'ubuntu', '--dry-run'], cwd=outside, env=environment,
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                config, _ = json.JSONDecoder().raw_decode(result.stdout)
                self.assertEqual(config['services']['qemu']['container_name'], project + '-vm-ubuntu')
        self.assertFalse((self.root / '.local').exists())
        self.assertFalse((self.root / 'template/.local').exists())

    def test_root_vm_import_executes_canonical_code_and_keeps_root_storage(self):
        outside = self.copy_vm_entries()
        environment = dict(os.environ)
        environment.pop('COMPOSE_PROJECT_NAME', None)
        document = self.python('''
import contextlib, importlib.util, io, json, sys
from pathlib import Path
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('root_vm', sys.argv[1])
vm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vm)
with patch.object(vm, 'ensure_daemon'), patch.object(vm, 'ensure_resources'), \\
     patch.object(vm.subprocess, 'run') as run, contextlib.redirect_stdout(io.StringIO()):
    run.return_value.returncode = 0
    status = vm.main(['ubuntu'])
print(json.dumps({'source': vm.main.__code__.co_filename, 'status': status,
                  'command': run.call_args.args[0]}))
''', self.root / VM, cwd=outside, env=environment)
        self.assertEqual(document['status'], 0)
        self.assertEqual(Path(document['source']), self.root / 'template' / VM)
        saved = self.root / '.local/vms/ubuntu/compose.json'
        self.assertTrue(saved.is_file())
        self.assertEqual(document['command'], ['docker', 'compose', '-p', 'root-project-vm-ubuntu',
                                               '-f', str(saved), 'up', '-d'])
        self.assertFalse((self.root / 'template/.local').exists())


if __name__ == '__main__':
    unittest.main()
