#!/usr/bin/env python3
"""No credentials/provider calls: installed versions, help and native dependencies."""
import os
import shutil
import subprocess
import tempfile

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
