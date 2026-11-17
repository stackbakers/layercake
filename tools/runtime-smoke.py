#!/usr/bin/env python3
"""Automatic acceptance on fresh generated test projects; never on user projects."""
import argparse
import json
import os
from pathlib import Path
import pty
import subprocess
import sys
import time
import uuid


def smoke(project, socket_gid=None):
    project=Path(project).resolve()
    marker='smoke-'+uuid.uuid4().hex
    secret='literal $value ;$(false) "quotes"'
    # A fresh generated project is mandatory; never inspect or overwrite secrets.
    with (project/'secrets.env').open('x') as stream:stream.write('RUNTIME_SMOKE_SECRET='+secret+'\n')
    (project/'secrets.env').chmod(0o600)
    doc=json.loads((project/'.devenv.json').read_text())
    env=dict(os.environ)
    if socket_gid is not None:env['DOCKER_SOCKET_GID']=str(socket_gid)
    calls=[]
    def call(*arguments,status=0,stdin=None):
        result=subprocess.run([sys.executable,'infra/dev-container.py',*arguments],cwd=project,env=env,text=True,input=stdin,capture_output=True)
        calls.append(arguments[0])
        if result.returncode!=status:raise RuntimeError(f'{project.name} {arguments[0]}: status {result.returncode}, expected {status}: '+result.stderr)
        return result.stdout
    def execute(*command,status=0,stdin=None):return call('exec','--',*command,status=status,stdin=stdin)
    def container():
        # Only this isolated Compose project is inspected; no environment output.
        name=next(line.split('=',1)[1] for line in (project/'.env').read_text().splitlines() if line.startswith('COMPOSE_PROJECT_NAME='))
        result=subprocess.run(['docker','ps','-aq','--filter','label=com.docker.compose.project='+name,'--filter','label=com.docker.compose.service=dev'],capture_output=True,text=True,check=True)
        return result.stdout.strip()
    call('init');call('config');call('up')
    first=container();assert first
    assert execute('id','-u').strip()=='1000'
    execute('/bin/sh','-c','printf "%s" "$1" > "$HOME/$2"','smoke',marker,marker)
    execute('/bin/sh','-c','printf "%s" "$1" > workspace-smoke.txt','smoke',marker)
    assert (project/'workspace-smoke.txt').read_text()==marker
    assert (project/'workspace-smoke.txt').stat().st_uid==1000
    (project/'sub dir').mkdir()
    result=call('--directory','sub dir','exec','--','pwd');assert result.strip()=='/workspace/sub dir'
    argument='literal spaces ;$(false) "quotes"'
    assert execute('printf','%s',argument)==argument
    assert execute('cat',stdin=argument+'\n')==argument+'\n'
    execute('/bin/sh','-c','exit 37',status=37)
    assert execute('/bin/sh','-c','printf "%s" "$RUNTIME_SMOKE_SECRET"')==secret
    master,slave=pty.openpty()
    try:
        process=subprocess.Popen([sys.executable,'infra/dev-container.py','exec','--','/bin/sh','-c','test -t 0 && printf TTY_OK'],cwd=project,env=env,stdin=slave,stdout=slave,stderr=slave)
        os.close(slave);slave=None;process.wait(timeout=30)
        output=os.read(master,65536);assert process.returncode==0 and b'TTY_OK' in output,output
    finally:
        os.close(master)
        if slave is not None:os.close(slave)
    # Logins/homes are deliberately project-local; this marker represents state.
    assert execute('/bin/sh','-c','cat "$HOME/$1"','smoke',marker)==marker
    if doc['variant']!='custom':
        for tool in ('git','codex','claude','openspec'):assert execute(tool,'--version').strip()
        execute('git','init','-q')
        execute('python3','-c','import pathlib; pathlib.Path("agent-workspace.txt").write_text("same workspace")')
        assert (project/'agent-workspace.txt').read_text()=='same workspace'
        execute('python3','/opt/tools/smoke.py')
        if (project/'.agents/skills/delegate-change').is_dir():execute('delegate-telegram','--help')
        if (project/'.agents/skills/provision-vm').is_dir():
            assert execute('docker','version','--format','{{.Server.Version}}').strip()
            assert execute('docker','compose','version','--short').strip()
            output=execute('python3','/workspace/.agents/skills/provision-vm/scripts/provision-vm.py','ubuntu','--dry-run')
            vm,_=json.JSONDecoder().raw_decode(output);service=vm['services']['qemu'];assert service['cap_add']==['NET_ADMIN'];assert 'RUNTIME_SMOKE_SECRET' not in service['environment']
    else:
        execute('/bin/sh','-c','! command -v python3 && ! command -v tmux')
        call('tmux',status=1)
        current=dict(doc);current['shell']='/missing-shell';(project/'.devenv.json').write_text(json.dumps(current))
        failed=subprocess.run([sys.executable,'infra/dev-container.py','shell'],cwd=project,env=env,text=True,capture_output=True)
        assert failed.returncode and 'executable missing' in failed.stderr,failed.stderr
        (project/'.devenv.json').write_text(json.dumps(doc))
    call('up');assert container()==first
    call('stop');call('up');assert container()==first
    # Build alone and up after a changed image must preserve the running session.
    if doc['variant']!='custom' or 'build:' in (project/'compose.yaml').read_text():
        with (project/'Dockerfile').open('a') as stream:stream.write('\nLABEL runtime-smoke-revision="'+marker+'"\n')
        call('build');assert container()==first
        stale=subprocess.run([sys.executable,'infra/dev-container.py','up'],cwd=project,env=env,text=True,capture_output=True)
        assert stale.returncode and 'Image/configuration changed' in stale.stderr,stale.stderr
        assert container()==first
    call('stop');call('recreate');assert container()!=first
    assert execute('/bin/sh','-c','cat "$HOME/$1"','smoke',marker)==marker
    assert execute('/bin/sh','-c','printf "%s" "$RUNTIME_SMOKE_SECRET"')==secret
    # Retain all test Home volumes and workspace; stop/down never delete storage.
    call('stop');call('down')
    report=dict(project=str(project),variant=doc['variant'],workspace_uid=1000,tty=True,pipe=True,exit_status=37,secrets_runtime_only=True,home_preserved=True,explicit_replacement=True,calls=len(calls))
    (project/'.local/runtime-smoke-report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--project',type=Path,action='append',required=True);parser.add_argument('--socket-gid',type=int);args=parser.parse_args()
    for project in args.project:smoke(project,args.socket_gid)
