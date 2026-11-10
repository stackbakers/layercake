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

    def test_root_telegram_entry_preserves_arguments_cwd_and_exit_status(self):
        entry = DELIVERY / 'delegate-telegram.py'
        target = self.root / entry
        target.parent.mkdir(parents=True)
        shutil.copy2(REPO / entry, target)
        canonical = self.root / 'template' / entry
        canonical.parent.mkdir(parents=True)
        canonical.write_text("import json,os,sys\nprint(json.dumps({'argv':sys.argv[1:],'cwd':os.getcwd(),'source':__file__}))\nraise SystemExit(37)\n")
        result = subprocess.run([sys.executable, str(target), 'literal value;$(false)'],
                                cwd=self.root, text=True, capture_output=True)
        self.assertEqual(result.returncode, 37, result.stderr)
        document = json.loads(result.stdout)
        self.assertEqual(document['argv'], ['literal value;$(false)'])
        self.assertEqual(Path(document['source']), canonical)
        self.assertEqual(Path(document['cwd']), self.root)

    def test_both_telegram_entries_use_calling_project_state(self):
        for prefix in ('', 'template/'):
            with self.subTest(prefix=prefix):
                result = subprocess.run([sys.executable, str(REPO / prefix / DELIVERY / 'delegate-telegram.py'),
                                         '--project', str(self.root), 'status',
                                         '--thread', '00000000-0000-0000-0000-000000000001'],
                                        cwd=self.root, text=True, capture_output=True)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertTrue((self.root / '.local/delegate-telegram/transport.sqlite3').is_file())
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
