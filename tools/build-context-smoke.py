#!/usr/bin/env python3
"""Prove Docker context exclusions using fresh synthetic local markers only."""
import argparse
from pathlib import Path
import subprocess
import tempfile
import uuid


def smoke(context):
    context=Path(context).resolve();marker='context-canary-'+uuid.uuid4().hex
    paths=[context/'secrets.env',context/'.env.private']
    if (context/'dotfiles').is_dir():paths.append(context/'dotfiles/secrets.env')
    created=[]
    try:
        for path in paths:
            with path.open('x') as stream:stream.write(marker+'\n')
            created.append(path)
        with tempfile.TemporaryDirectory(prefix='context-proof-') as temporary:
            dockerfile=Path(temporary)/'Dockerfile'
            dockerfile.write_text('FROM alpine:3.22\nCOPY . /context\nRUN test ! -e /context/secrets.env && test ! -e /context/.env && test ! -e /context/.env.private && test ! -e /context/dotfiles/secrets.env\n')
            image='decouple-context-proof:'+uuid.uuid4().hex
            result=subprocess.run(['docker','build','--file',str(dockerfile),'--tag',image,str(context)],capture_output=True,text=True)
            if result.returncode:raise RuntimeError('Context filter failed: '+str(context))
            result=subprocess.run(['docker','run','--rm',image,'grep','-R','-q',marker,'/context'],capture_output=True,text=True)
            if result.returncode!=1:raise RuntimeError('Synthetic marker reached the image context')
        print('Docker context excludes local credentials: '+str(context))
    finally:
        for path in created:
            if path.read_text()!=marker+'\n':raise RuntimeError('Canary changed; preserving file')
            path.unlink()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('context',nargs='+',type=Path);args=parser.parse_args()
    for context in args.context:smoke(context)
