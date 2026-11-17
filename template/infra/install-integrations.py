#!/usr/bin/env python3
"""Install package-owned executable links; never start a background service."""
import json
from pathlib import Path
import re
import sys


def install(lock, bindir=Path('/usr/local/bin')):
    document=json.loads(Path(lock).read_text())
    planned={}
    for component in document['components'].values():
        for name,target in component.get('integration',{}).get('commands',{}).items():
            if not re.fullmatch('[a-z][a-z0-9-]*',name) or not target.startswith('.agents/skills/') or '..' in Path(target).parts:
                raise ValueError('Unsafe integration command')
            if name in planned or (bindir/name).exists() or (bindir/name).is_symlink():
                raise ValueError('Integration command collision: '+name)
            planned[name]=target
    for name,target in planned.items():(bindir/name).symlink_to('/workspace/'+target)


if __name__=='__main__':install(sys.argv[1])
