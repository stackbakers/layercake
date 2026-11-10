"""Exercise the installed Codex locally; system-layer delivery runs in image smoke."""
import importlib.util
import os
import re
from pathlib import Path
import shutil
import tempfile
import tomllib
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
TEMPLATE = REPO / 'template'
SPEC = importlib.util.spec_from_file_location('codex_smoke', TEMPLATE / 'infra/agent-tools/smoke.py')
smoke = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(smoke)


class CodexDeliveryTests(unittest.TestCase):
    def test_toml_and_build_order(self):
        config = tomllib.loads((TEMPLATE / 'infra/codex/config.toml').read_text())
        self.assertEqual(config['approval_policy'], 'never')
        self.assertEqual(config['sandbox_mode'], 'danger-full-access')
        self.assertNotIn('default_permissions', config)
        self.assertEqual(config['tui']['keymap']['global']['copy'], [])
        dockerfile = (TEMPLATE / 'infra/Dockerfile').read_text()
        self.assertLess(dockerfile.index('COPY infra/codex/config.toml /etc/codex/config.toml'),
                        dockerfile.index('RUN python3 /opt/agent-tools/smoke.py'))


    def test_documented_toml_matches_exercised_configuration(self):
        examples = re.findall(r'```toml\n(.*?)```', (TEMPLATE / 'README.md').read_text(), re.S)
        expected = [(TEMPLATE / 'infra/codex/config.toml').read_text(),
                    smoke.PERSONAL_OVERRIDES, smoke.PERMISSION_OVERRIDES]
        self.assertEqual([tomllib.loads(text) for text in examples],
                         [tomllib.loads(text) for text in expected])

    def test_unresponsive_server_times_out_and_is_reaped(self):
        with tempfile.TemporaryDirectory(prefix='codex-timeout-') as directory:
            root = Path(directory)
            binary = root / 'codex'
            pid_file = root / 'server.pid'
            binary.write_text('#!/usr/bin/python3\nimport os, time\n'
                              f'open({str(pid_file)!r}, "w").write(str(os.getpid()))\n'
                              'time.sleep(30)\n')
            binary.chmod(0o755)
            with patch.dict(os.environ, {'PATH': str(root)}):
                with self.assertRaises(TimeoutError):
                    smoke.codex_config(root, timeout=1)
            pid = int(pid_file.read_text())
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)


@unittest.skipUnless(shutil.which('codex'), 'Codex CLI is unavailable; image smoke remains required')
class CodexRuntimeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='codex-test-')
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.user = self.home / '.codex/config.toml'
        self.user.parent.mkdir()
        self.defaults = (TEMPLATE / 'infra/codex/config.toml').read_text()
        self.user.write_text(self.defaults)

    def test_defaults_resolve_without_credentials_or_model_turn(self):
        config, thread = smoke.codex_config(self.home)
        smoke.check_values(config, dict(smoke.TUI_DEFAULTS, approval_policy='never',
                           sandbox_mode='danger-full-access'), 'user', self.user)
        self.assertEqual(thread['sandbox']['type'], 'dangerFullAccess')
        self.assertEqual(thread['approvalPolicy'], 'never')
        self.assertEqual(self.user.read_text(), self.defaults)
        self.assertFalse((self.user.parent / 'auth.json').exists())

    def test_higher_layers_override_legacy_and_permission_settings(self):
        # No /etc mutation: the user/project layers exercise Codex's real merge
        # and permission resolution. The image smoke checks system/user layers.
        work = self.home / 'project'
        (work / '.git').mkdir(parents=True)
        (work / '.codex').mkdir()
        personal = work / '.codex/config.toml'
        self.user.write_text(self.defaults + f'\n[projects."{work}"]\ntrust_level = "trusted"\n')
        original = self.user.read_bytes()
        for text, values, profile in (
            (smoke.PERSONAL_OVERRIDES, dict(smoke.TUI_OVERRIDES,
                approval_policy='on-request', sandbox_mode='read-only', model_verbosity='low'), None),
            (smoke.PERMISSION_OVERRIDES, {'default_permissions': 'personal-read-only',
                'approval_policy': 'on-request'}, 'personal-read-only'),
        ):
            with self.subTest(profile=profile):
                personal.write_text(text)
                config, thread = smoke.codex_config(self.home, work)
                # The app server calls trusted project files project layers.
                layer = next(item for item in config['layers']
                             if smoke.layer_file(item['name']) == str(personal))
                smoke.check_values(config, values, layer['name']['type'], personal)
                self.assertEqual(thread['sandbox']['type'], 'readOnly')
                self.assertEqual(thread['approvalPolicy'], 'on-request')
                actual = thread['activePermissionProfile']
                self.assertEqual(actual['id'] if actual else None, profile)
                self.assertEqual(personal.read_text(), text)
                self.assertEqual(self.user.read_bytes(), original)

    def test_strict_config_rejects_unknown_keys(self):
        self.user.write_text(self.defaults + '\n[tui.template_smoke_unknown_key]\nvalue = true\n')
        with self.assertRaisesRegex(RuntimeError, 'template_smoke_unknown_key'):
            smoke.codex_config(self.home)


if __name__ == '__main__':
    unittest.main()
