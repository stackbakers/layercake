"""One detached runner, acknowledged only after repository-lock acquisition."""
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid
from .config import DeliveryError, SKILL, read_json, atomic_json
from .storage import identity, alive


def acknowledge(journal,state,args):
    state['runner_process']={'pid':os.getpid(),'start':identity(os.getpid())}
    journal.save(state)
    ready=getattr(args,'_ready_file',None)
    if ready:
        atomic_json(Path(ready),{'run_id':state['run_id'],'runner':state['runner_process']})


def launch(repo,args,argv):
    if args.command=='run' and getattr(args,'config_file',None):
        from .cli import configure
        import argparse
        configure(repo,argparse.Namespace(operation=None,file=args.config_file,accept_defaults=args.accept_defaults))
    config,_=repo.config()
    if args.command=='resume':
        from .storage import Journal
        state=Journal(repo,args.run_id).load()
        if not args.use_current_config: config=state['config']
        from .storage import snapshot
        if state['status']=='CANCELLED' or (state['status']=='PASSED' and state['snapshot']==snapshot(repo.root)):
            return {'run_id':state['run_id'],'status':state['status'],'outcome_path':'outcome.json'}
    if config['supervisor']['mode']!='detached':
        raise DeliveryError('BACKGROUND_REQUIRES_DETACHED: configure an autonomous supervisor first',4)
    directory=repo.data/'launches'/uuid.uuid4().hex
    directory.mkdir(parents=True,mode=0o700)
    ready=directory/'ready.json'
    command=[sys.executable,str(SKILL/'scripts/agent-delivery'),
             *[value for value in argv if value!='--background'],'--_ready-file',str(ready)]
    fd=os.open(directory/'runner.log',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'wb') as stream:
        # CLI file arguments are relative to the caller, as in foreground mode.
        child=subprocess.Popen(command,cwd=Path.cwd(),stdin=subprocess.DEVNULL,
                               stdout=stream,stderr=stream,start_new_session=True)
    deadline=time.monotonic()+10
    while time.monotonic()<deadline:
        if ready.exists():
            acknowledgement=read_json(ready)
            if acknowledgement['runner']['pid']!=child.pid:
                raise DeliveryError('BACKGROUND_START_FAILED: ownership acknowledgement mismatch',7)
            return {**acknowledgement,'status':'STARTED','launch_log':str(directory/'runner.log')}
        if child.poll() is not None:
            raise DeliveryError('BACKGROUND_START_FAILED: inspect private '+str(directory/'runner.log'),7)
        time.sleep(.05)
    child.terminate()
    try: child.wait(timeout=2)
    except subprocess.TimeoutExpired: child.kill(); child.wait()
    raise DeliveryError('BACKGROUND_START_FAILED: readiness deadline; inspect private '+str(directory/'runner.log'),7)
