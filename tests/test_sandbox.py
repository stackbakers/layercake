"""Generic isolation checks retained independently of the retired delivery runner."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'template/infra/agent-tools/sandbox.py'
spec = importlib.util.spec_from_file_location('generic_sandbox', SCRIPT)
sandbox_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sandbox_module)
Sandbox = sandbox_module.Sandbox


class SandboxTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_dependency_mountpoint_rejects_symlinks_and_files(self):
        sandbox = Sandbox()
        sandbox.binary = '/usr/bin/bwrap'
        source = self.root / 'source'
        source.mkdir()
        (self.root / 'node_modules').mkdir()
        target = source / 'node_modules'
        target.symlink_to(self.root / 'node_modules', target_is_directory=True)
        with self.assertRaises(ValueError):
            sandbox.command(['/usr/bin/true'], self.root, source, self.root)
        target.unlink()
        target.write_text('not a directory')
        with self.assertRaises(ValueError):
            sandbox.command(['/usr/bin/true'], self.root, source, self.root)

    def test_sandbox_diagnostics_missing_binary(self):
        sandbox = Sandbox()
        sandbox.binary = None
        info = sandbox.diagnose()
        self.assertFalse(info['available'])
        self.assertEqual(info['reason'], 'bubblewrap-missing')

    def test_sandbox_probes_both_production_policies(self):
        sandbox = Sandbox()
        sandbox.binary = '/usr/bin/bwrap'
        success = subprocess.CompletedProcess([], 0, '', '')
        failure = subprocess.CompletedProcess([], 1, '', 'unshare: Operation not permitted')
        with patch.object(sandbox_module.subprocess, 'run', side_effect=[success, failure]) as process:
            info = sandbox.diagnose()
        self.assertFalse(info['available'])
        self.assertEqual(info['policies']['checks']['exit_code'], 1)
        self.assertIn('--unshare-net', process.call_args_list[1].args[0])
        self.assertIn('--tmpfs', process.call_args_list[0].args[0])
        self.assertIn('Operation not permitted', info['policies']['checks']['diagnostic'])

    def test_startup_probe_succeeds_without_provider_clis(self):
        sandbox = Sandbox()
        if not sandbox.probe():
            self.skipTest('Bubblewrap production policies unavailable')
        binaries = self.root / 'bin'
        binaries.mkdir()
        (binaries / 'bwrap').symlink_to(sandbox.binary)
        result = subprocess.run(
            ['/usr/bin/python3', str(SCRIPT.with_name('sandbox-smoke.py')), '--sandbox-only'],
            env=dict(os.environ, PATH=str(binaries)), capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report['status'], 'PASSED')
        self.assertEqual(len(report['tests']), 14)
        self.assertFalse(any('headless-help' in item['test'] for item in report['tests']))

    def test_real_sandbox_rejects_shell_write(self):
        sandbox = Sandbox()
        if not sandbox.probe():
            self.skipTest('Bubblewrap production policies unavailable; fail-closed diagnostics tested separately')
        source = self.root / 'copy'
        source.mkdir()
        (source / 'value.txt').write_text('original')
        home = self.root / 'home'
        home.mkdir()
        command = sandbox.command(['/usr/bin/python3', '-c', 'from pathlib import Path;Path("value.txt").write_text("bad")'], self.root, source, home)
        result = subprocess.run(command, cwd=self.root, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((source / 'value.txt').read_text(), 'original')

    def test_real_sandbox_dependencies_are_readonly_in_all_roles(self):
        sandbox = Sandbox()
        if not sandbox.probe():
            self.skipTest('Bubblewrap production policies unavailable')
        source = self.root / 'source'
        source.mkdir()
        home = self.root / 'home'
        home.mkdir()
        dependencies = self.root / 'node_modules'
        dependencies.mkdir()
        (dependencies / 'fixture.txt').write_text('dependency')
        (source / 'allowed').mkdir()
        code = ('from pathlib import Path; '
                'assert Path("node_modules/fixture.txt").read_text() == "dependency"; '
                '\ntry: Path("node_modules/injected").write_text("bad")'
                '\nexcept OSError: pass'
                '\nelse: raise AssertionError("dependencies writable")')
        for writable, checks in [((), False), (('allowed',), False), (('.',), False), ((), True)]:
            with self.subTest(writable=writable, checks=checks):
                result = subprocess.run(sandbox.command(['/usr/bin/python3', '-c', code], self.root,
                                        source, home, writable, checks), cwd='/', capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((dependencies / 'injected').exists())


if __name__ == '__main__':
    unittest.main()
