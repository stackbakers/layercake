#!/usr/bin/env python3
"""No credentials/provider calls: installed versions, help and native dependencies."""
import json
import os
from pathlib import Path
import selectors
import signal
import shutil
import subprocess
import tempfile
import time
import tomllib


def codex_config(home, cwd=None, timeout=30):
    """Read config layers and resolve permissions without sending a model turn."""
    home = Path(home)
    cwd = Path(cwd or home)
    env = {'PATH': os.environ['PATH'], 'HOME': str(home),
           'CODEX_HOME': str(home / '.codex')}
    (home / '.codex').mkdir(exist_ok=True)
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(['codex', 'app-server', '--strict-config', '--stdio'],
            cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=errors, start_new_session=True)
        deadline = time.monotonic() + timeout
        pending = b''
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)

                def request(identifier, method, params):
                    nonlocal pending
                    process.stdin.write((json.dumps({'id': identifier, 'method': method,
                                                     'params': params}) + '\n').encode())
                    process.stdin.flush()
                    while True:
                        while b'\n' in pending:
                            line, pending = pending.split(b'\n', 1)
                            message = json.loads(line)
                            if message.get('id') == identifier:
                                if 'error' in message:
                                    raise RuntimeError(f'{method}: {message["error"]}')
                                return message['result']
                        remaining = deadline - time.monotonic()
                        if remaining <= 0 or not selector.select(remaining):
                            raise TimeoutError(f'Codex {method} timed out')
                        chunk = os.read(process.stdout.fileno(), 65536)
                        if not chunk:
                            process.wait(timeout=5)
                            errors.seek(0)
                            raise RuntimeError('Codex app-server exited: ' + errors.read().decode())
                        pending += chunk

                request(1, 'initialize', {'clientInfo': {'name': 'template-smoke', 'version': '1'}})
                process.stdin.write(b'{"method":"initialized"}\n')
                process.stdin.flush()
                config = request(2, 'config/read', {'includeLayers': True, 'cwd': str(cwd)})
                # config/read exposes merged values, not the resolved sandbox.
                thread = request(3, 'thread/start', {'cwd': str(cwd), 'ephemeral': True})
                return config, thread
        finally:
            # Include any helpers in cleanup, including when a deadline or assertion fails.
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
            try:
                process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate(timeout=5)


def layer_file(name):
    return name.get('file') or str(Path(name['dotCodexFolder']) / 'config.toml')


def check_values(config, expected, origin_type, origin_file):
    for key, expected_value in expected.items():
        value = config['config']
        for component in key.split('.'):
            value = value[component]
        assert value == expected_value, (key, value, expected_value)
        # origins may omit nested keymap entries; layer contents below cover them.
        origin = config['origins'].get(key)
        if origin is not None:
            assert origin['name']['type'] == origin_type, (key, origin)
            assert layer_file(origin['name']) == str(origin_file), (key, origin)
        else:
            assert key == 'tui.keymap.global.copy', (key, 'missing origin')
    layer = next(layer for layer in config['layers']
                 if layer['name']['type'] == origin_type
                 and layer_file(layer['name']) == str(origin_file))
    assert not layer.get('disabledReason'), layer
    for key, expected_value in expected.items():
        value = layer['config']
        for component in key.split('.'):
            value = value[component]
        assert value == expected_value, (key, value, expected_value)


TUI_DEFAULTS = {'tui.vim_mode_default': True, 'tui.alternate_screen': 'never',
                'tui.copy_on_select': 'never', 'tui.keymap.global.copy': []}
TUI_OVERRIDES = {'tui.vim_mode_default': False, 'tui.alternate_screen': 'always',
                 'tui.copy_on_select': 'always', 'tui.keymap.global.copy': ['ctrl-y']}
PERSONAL_OVERRIDES = '''approval_policy = "on-request"
sandbox_mode = "read-only"
model_verbosity = "low"
[tui]
vim_mode_default = false
alternate_screen = "always"
copy_on_select = "always"
[tui.keymap.global]
copy = ["ctrl-y"]
'''
PERMISSION_OVERRIDES = '''approval_policy = "on-request"
default_permissions = "personal-read-only"
[permissions.personal-read-only]
extends = ":read-only"
'''


def codex_defaults_smoke():
    system = Path('/etc/codex/config.toml')
    original = system.read_bytes()
    defaults = tomllib.loads(original.decode())
    assert defaults['sandbox_mode'] == 'danger-full-access'
    assert 'default_permissions' not in defaults
    cases = (
        ('defaults', '', dict(TUI_DEFAULTS, approval_policy='never',
                             sandbox_mode='danger-full-access'), 'dangerFullAccess', 'never'),
        ('personal', PERSONAL_OVERRIDES, dict(TUI_OVERRIDES, approval_policy='on-request',
                       sandbox_mode='read-only', model_verbosity='low'), 'readOnly', 'on-request'),
        ('permission-profile', PERMISSION_OVERRIDES,
            {'default_permissions': 'personal-read-only', 'approval_policy': 'on-request'},
            'readOnly', 'on-request'),
    )
    for name, personal, expected, sandbox, approval in cases:
        with tempfile.TemporaryDirectory(prefix='codex-config-smoke-') as directory:
            home = Path(directory)
            user = home / '.codex/config.toml'
            user.parent.mkdir()
            # An existing home and unrelated file must survive every new server start.
            marker = home / 'existing-home.txt'
            marker.write_text('keep me\n')
            user.write_text(personal)
            before = user.read_bytes()
            config, thread = codex_config(home)
            check_values(config, expected, 'user' if personal else 'system',
                         user if personal else system)
            if personal:
                inherited = TUI_DEFAULTS if name == 'permission-profile' else {}
                check_values(config, inherited, 'system', system)
            assert thread['sandbox']['type'] == sandbox, (name, thread['sandbox'])
            assert thread['approvalPolicy'] == approval, (name, thread['approvalPolicy'])
            if name == 'permission-profile':
                assert thread['activePermissionProfile']['id'] == 'personal-read-only'
            assert user.read_bytes() == before, name
            assert marker.read_text() == 'keep me\n', name
            print('codex: ' + name + ' config layers and effective permissions OK')
    with tempfile.TemporaryDirectory(prefix='codex-invalid-smoke-') as directory:
        user = Path(directory) / '.codex/config.toml'
        user.parent.mkdir()
        user.write_text('template_smoke_unknown_key = true\n')
        try:
            codex_config(directory)
        except RuntimeError as error:
            assert 'template_smoke_unknown_key' in str(error), str(error)
        else:
            raise AssertionError('Codex --strict-config accepted an unknown key')
    assert system.read_bytes() == original
    print('codex: strict unknown-key rejection OK')


def main():
    with tempfile.TemporaryDirectory(prefix='harness-smoke-') as home:
        env = {'PATH': os.environ['PATH'], 'HOME': home, 'DSH_HOME': home + '/.dsh',
               'DISABLE_AUTOUPDATER': '1', 'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC': '1'}
        for binary, help_args, flags in (
            ('codex', ['exec', '--help'], ['--json', '--output-schema', '--sandbox']),
            ('codex', ['queue', '--help'], ['--thread', '--message', '--resume']),
            ('claude', ['--help'], ['--json-schema', '--permission-mode', '--tools']),
            ('dsh', ['--profile', 'headless', '--help'], ['--json', '--session-id']),
        ):
            path = shutil.which(binary, path=env['PATH'])
            assert path, (binary, 'not found in PATH')
            result = subprocess.run([path, '--version'], env=env, capture_output=True, text=True, check=True, timeout=30)
            assert result.stdout.strip(), (binary, 'empty version output')
            help_text = subprocess.run([path, *help_args], env=env, capture_output=True, text=True, check=True, timeout=30).stdout
            assert all(flag in help_text for flag in flags), binary
            print(binary + ': ' + result.stdout.strip() + ', headless help OK')

        helper = shutil.which('delegate-telegram', path=env['PATH'])
        assert helper, 'delegate-telegram not found in PATH'
        subprocess.run([helper, '--help'], env=env, capture_output=True, text=True, check=True)
        print('delegate-telegram: help OK (no network call)')
    codex_defaults_smoke()


if __name__ == '__main__':
    main()
