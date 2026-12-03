#!/usr/bin/env python3
"""Run pinned Copier update with project/component ownership exclusions."""
import argparse
import json
import os
from pathlib import Path
import re
import runpy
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
    managed = {'template-update', 'provision-vm', 'project-review'}
    lock = root / '.components.lock.json'
    if lock.is_file() and 'skill:provision-vm' in json.loads(lock.read_text()).get('components', {}):
        managed.remove('provision-vm')
    patterns = list(OWNED)
    skill_root = root / '.agents/skills'
    bulk_skill = skill_root / 'bulk-template-update'
    if os.path.lexists(bulk_skill):
        checker = Path(__file__).resolve().parents[1] / '.agents/skills/template-update/scripts/check-update.py'
        baseline = runpy.run_path(str(checker))['recorded_baseline_has_skill']
        if baseline(root, bulk_skill.relative_to(root).as_posix()):
            managed.add(bulk_skill.name)
        else:
            patterns.append(bulk_skill.relative_to(root).as_posix())
    if skill_root.is_dir():
        patterns += [f'.agents/skills/{path.name}/**'
                     for path in skill_root.iterdir() if path.name not in managed]
    has_profile = (root / 'workspace.yaml').is_file()
    configured = os.environ.get('GIT_ALLOW_PROTOCOL', 'file:git:http:https:ssh').split(':')
    protocols = ':'.join(name for name in ('file', 'git', 'http', 'https', 'ssh') if name in configured)
    environment = {**os.environ, 'GIT_ALLOW_PROTOCOL': protocols, 'GIT_TERMINAL_PROMPT': '0'}
    if has_profile:
        # Import from the updater's installed runtime before Copier changes
        # any code on the update branch. All later inputs are data.
        runtime = Path(__file__).resolve().parents[1] / '.devenv'
        sys.path.insert(0, str(runtime))
        try:
            from workspace_profiles import git_environment
            from workspace_runtime import update_workspace
        finally:
            sys.path.pop(0)
        environment = git_environment()
    result = subprocess.run(
        [sys.executable, '-I', '-m', 'copier', 'update', '--vcs-ref', ref, '--defaults',
         *[arg for pattern in patterns for arg in ('--exclude', pattern)]], cwd=root, env=environment)
    if result.returncode == 0 and has_profile:
        update_workspace(root)
    return result.returncode



if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--ref',required=True);p.add_argument('--project',type=Path,default=Path.cwd());a=p.parse_args()
    try:raise SystemExit(update(a.project.resolve(),a.ref))
    except (ValueError,OSError) as exc:p.exit(1,'template update: '+str(exc)+'\n')
