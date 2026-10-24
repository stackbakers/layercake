#!/usr/bin/env python3
"""No credentials/provider calls: installed versions, help and native dependencies."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
packages = json.loads((ROOT / 'package.json').read_text())['dependencies']
with tempfile.TemporaryDirectory(prefix='harness-smoke-') as home:
    env = {'PATH': os.environ['PATH'], 'HOME': home, 'DSH_HOME': home + '/.dsh',
           'DISABLE_AUTOUPDATER': '1', 'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC': '1'}
    for package, binary, help_args, flags in (
        ('@openai/codex', 'codex', ['exec', '--help'], ['--json', '--output-schema', '--sandbox']),
        ('@anthropic-ai/claude-code', 'claude', ['--help'], ['--json-schema', '--permission-mode']),
        ('@deepseek-ai/dsh', 'dsh', ['--profile', 'headless', '--help'], ['--json', '--session-id']),
    ):
        path = str(ROOT / 'node_modules/.bin' / binary)
        result = subprocess.run([path, '--version'], env=env, capture_output=True, text=True, check=True, timeout=30)
        assert packages[package] in result.stdout.split(), (binary, 'version mismatch')
        help_text = subprocess.run([path, *help_args], env=env, capture_output=True, text=True, check=True, timeout=30).stdout
        assert all(flag in help_text for flag in flags), binary
        print(binary + ': ' + result.stdout.strip() + ', headless help OK')
