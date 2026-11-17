#!/usr/bin/env python3
"""Explicitly merge raw env files without evaluating or printing secret values."""
import argparse
import os
from pathlib import Path
import re


def merge(sources, destination):
    values = {}
    lines = []
    for source in [*sources, *([destination] if destination.exists() else [])]:
        if source.is_symlink():raise ValueError('Secret input may not be a symlink')
        for line in source.read_text().splitlines():
            if not line.strip() or line.lstrip().startswith('#'):continue
            match = re.fullmatch(r'([A-Za-z_][A-Za-z0-9_]*)=(.*)', line)
            if not match:raise ValueError('Invalid raw env syntax (values omitted)')
            key, value = match.groups()
            if key in values:raise ValueError('Duplicate key: ' + key + ' (values omitted); resolve explicitly')
            values[key] = value;lines.append(line)
    temporary = destination.with_name(destination.name + '.migration.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'w') as stream:stream.write('\n'.join(lines) + '\n')
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--from', dest='sources',type=Path,nargs='+',required=True);p.add_argument('--to',type=Path,required=True);a=p.parse_args()
    try:merge(a.sources,a.to)
    except (ValueError,OSError) as exc:p.exit(1,'secret migration: '+str(exc)+'\n')
