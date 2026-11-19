#!/usr/bin/env python3
"""Run pinned Copier update with project/component ownership exclusions."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

# Exclusions apply to Copier's old AND new render trees, so upstream deletion
# cannot remove project-owned files. skip_if_exists alone does not protect that.
OWNED = ['compose.yaml', 'workspace.yaml', 'workspace.lock', 'Dockerfile', 'project.mk', 'project/**', '.devenv.json',
         '.vendor/**', '.components.lock.json', '.claude/**',
         '.agents/skills/commit/**', '.agents/skills/delegate-change/**']


def update(root, ref):
    if not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}|v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)',ref):
        raise ValueError('Use the verified target commit or stable release')
    managed = {'template-update', 'provision-vm'}
    lock = root / '.components.lock.json'
    if lock.is_file() and 'skill:provision-vm' in json.loads(lock.read_text()).get('components', {}):
        managed.remove('provision-vm')
    patterns = list(OWNED)
    skill_root = root / '.agents/skills'
    if skill_root.is_dir():
        patterns += [f'.agents/skills/{path.name}/**'
                     for path in skill_root.iterdir() if path.name not in managed]
    result = subprocess.run(
        [sys.executable, '-m', 'copier', 'update', '--vcs-ref', ref, '--defaults',
         *[arg for pattern in patterns for arg in ('--exclude', pattern)]], cwd=root)
    if result.returncode or not (root / 'workspace.yaml').is_file():
        return result.returncode
    return subprocess.run([sys.executable, '.devenv/prepare.py', 'update-team'], cwd=root).returncode


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--ref',required=True);p.add_argument('--project',type=Path,default=Path.cwd());a=p.parse_args()
    try:raise SystemExit(update(a.project.resolve(),a.ref))
    except (ValueError,OSError) as exc:p.exit(1,'template update: '+str(exc)+'\n')
