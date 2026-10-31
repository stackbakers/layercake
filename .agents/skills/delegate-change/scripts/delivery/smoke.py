"""Explicit opt-in live autonomy probe in a disposable tiny repository."""
import copy
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid
from . import adapters
from .config import DeliveryError, Repository, atomic_json
from .runner import Runner, new_state, run_guarded
from .storage import Journal, RepoLock


class FaultProbeAdapters:
    """Inject one disclosed candidate defect, never weaken the fixture check."""
    def __init__(self):
        self.injected=False
        self.source=None
        self.role=None
    def __getattr__(self,name): return getattr(adapters,name)
    def argv(self,resource,role,home,*args,**kwargs):
        self.role=role
        self.source=home.parent.parent/'work'/home.name/'source'
        return adapters.argv(resource,role,home,*args,**kwargs)
    def parse(self,harness,output):
        outcome=adapters.parse(harness,output)
        report=outcome.get('report')
        if self.role=='implementer' and not self.injected and isinstance(report,dict) and 'changed_files' in report:
            (self.source/'value.txt').write_text('2\n')
            report['changed_files']=sorted(set(report['changed_files'])|{'value.txt'})
            self.injected=True
        return outcome


def run(repo,args):
    if not args.accept_cost:
        raise DeliveryError('LIVE_SMOKE_REQUIRES_CONSENT: --accept-cost and explicit call/time limits',4)
    if args.max_calls<8 or args.max_minutes<=0:
        raise DeliveryError('Live smoke requires at least eight calls and a positive time limit',4)
    config,_=repo.config()
    if config['supervisor']['mode']!='detached':
        raise DeliveryError('Live smoke requires an explicitly configured detached supervisor',4)
    # Preserve the chosen execution mode, registered resources, roles and prices.
    config=copy.deepcopy(config)
    for binding in config['roles'].values(): binding['fresh_context']=True
    config['budget'].update(max_calls=args.max_calls,max_wall_minutes=args.max_minutes,
        max_call_minutes=min(config['budget']['max_call_minutes'],args.max_minutes/4),
        final_reserve_calls=3,final_reserve_minutes=args.max_minutes//4,
        final_supervisor_calls=0,final_check_minutes=0)
    # Integer call minutes are part of the existing configuration contract.
    config['budget']['max_call_minutes']=max(1,int(config['budget']['max_call_minutes']))
    config['review']['final_repair_max']=1
    config['permissions']={key:False for key in config['permissions']}
    with tempfile.TemporaryDirectory(prefix='delivery-live-autonomy-') as directory:
        source=Path(directory)
        subprocess.run(['git','init','-q',str(source)],check=True)
        (source/'value.txt').write_text('0\n')
        probe=Repository(source)
        config['verification']={'checks':[{'id':'fixture-value','program':sys.executable,
            'args':['-c','from pathlib import Path; assert Path("value.txt").read_text()=="1\\n"'],
            'cwd':'.','required':True,'timeout_minutes':1}], 'no_checks_reason':None,'broker':None}
        atomic_json(probe.config_path,config)
        task={'task_id':'live-autonomy','run_id':'new','role':'implementer',
            'goal':'Set value.txt to exactly 1 followed by a newline; implement and verify all requirements.',
            'acceptance_criteria':['value.txt contains exactly 1 followed by a newline'],
            'dependencies':[],'context_files':['value.txt'],'write_scope':['value.txt'],
            'non_goals':['No commits, infrastructure operations or changes outside value.txt'],
            'check_ids':['fixture-value'],'base_snapshot':'new',
            'max_minutes':config['budget']['max_call_minutes'],'premium_exception_reason':None}
        run_id='live-autonomy-'+uuid.uuid4().hex
        # Keep probe evidence under the requesting repository, beyond temp cleanup.
        journal=Journal(repo,run_id)
        with RepoLock(repo,run_id):
            state=new_state(probe,config,task,run_id)
            state['probe']={'fault_injection':'One retained writer candidate is set to 2 to exercise repair; check remains exact 1'}
            adapter=FaultProbeAdapters()
            result=run_guarded(Runner(probe,journal,state,adapter_module=adapter))
            return {'run_id':run_id,'status':result['status'],'snapshot':result['snapshot'],
                    'counters':result['counters'],'unknown_cost_calls':result['unknown_cost_calls'],
                    'fault_injected':adapter.injected,'outcome_path':str(journal.path/'outcome.json'),
                    'limitation':'Synthetic fixture only; not a product release gate'}
