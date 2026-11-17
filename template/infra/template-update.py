#!/usr/bin/env python3
"""Run pinned Copier update with project/component ownership exclusions."""
import argparse
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import components

# Exclusions apply to Copier's old AND new render trees, so upstream deletion
# cannot remove project-owned files. skip_if_exists alone does not protect that.
OWNED = ['compose.yaml', 'Dockerfile', 'project.mk', 'project/**', '.devenv.json',
         '.vendor/**', '.components.lock.json', '.claude/**',
         '.agents/skills/commit/**', '.agents/skills/delegate-change/**', '.agents/skills/provision-vm/**']


def update(root, ref):
    if not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}|v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)',ref):
        raise ValueError('Use the verified target commit or stable release')
    components.verify(root)
    # Own project skills of any name are also protected; template-update stays
    # managed by Copier. Enumerate names, never read local skill contents.
    patterns=list(OWNED)
    skill_root=root/'.agents/skills'
    if skill_root.is_dir():
        patterns += ['.agents/skills/'+p.name+'/**' for p in skill_root.iterdir() if p.name!='template-update']
    return subprocess.run([sys.executable,'-m','copier','update','--vcs-ref',ref,'--defaults',
                           *[arg for pattern in patterns for arg in ('--exclude',pattern)]],cwd=root).returncode


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--ref',required=True);p.add_argument('--project',type=Path,default=Path.cwd());a=p.parse_args()
    try:raise SystemExit(update(a.project.resolve(),a.ref))
    except (ValueError,OSError) as exc:p.exit(1,'template update: '+str(exc)+'\n')
