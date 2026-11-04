"""Deterministic supervisor inputs, never a second model summarizing another."""
import copy
import json
from .config import atomic_json, DeliveryError
from .contracts import CONTEXT_VERSION, validate_context


def supervisor_context(state, config, home, direct, diagnostic=None):
    index=state.get('obligation_index', {'obligations':[], 'documents':[]})
    atomic_json(home/'original-assignment.json', {'task':state['task'], 'obligation_index':index})
    base=str(home) if direct else '/tmp/delivery-home'
    registered={resource['id']:resource for resource in config['resources']}
    resources=[]
    for rid, resource in registered.items():
        roles=[role for role, settings in config['roles'].items() if rid in settings['candidates'] and role in resource['supported_roles']]
        if roles and resource['enabled'] and resource['availability']=='ready':
            resources.append({key:copy.deepcopy(resource[key]) for key in
                              ('id','harness','cost_class','implementation_policy')})
            resources[-1]['roles']=roles
            resources[-1]['capabilities']=copy.deepcopy(state.get('harness_capabilities',{}).get(resource['harness']))
    remaining={'limits':copy.deepcopy(config['budget']), 'used_calls':state['counters']['calls'],
               'remaining_calls':max(0,config['budget']['max_calls']-state['counters']['calls']),
               'used_seconds':state['seconds'], 'remaining_seconds':max(0,config['budget']['max_wall_minutes']*60-state['seconds']),
               'counters':copy.deepcopy(state['counters']), 'repair_limits':copy.deepcopy(config['repair']),
               'final_repair_max':config['review']['final_repair_max'],
               'known_cost':state['known_cost'], 'unknown_cost_calls':state['unknown_cost_calls'],
               'cost_gap':state.get('cost_gap'), 'recovery':copy.deepcopy(state.get('recovery',{}))}
    raw_diagnostics=copy.deepcopy(diagnostic or {'reason':state['reason'],'feedback':state['feedback']})
    atomic_json(home/'diagnostic-context.json',raw_diagnostics)
    def excerpt(value):
        if isinstance(value,str) and len(value.encode())>8192:
            return value.encode()[:8192].decode(errors='ignore')+' [excerpt; complete diagnostic-context.json]'
        if isinstance(value,dict): return {key:excerpt(item) for key,item in value.items()}
        if isinstance(value,list): return [excerpt(item) for item in value]
        return value
    context={'schema_version':CONTEXT_VERSION,
             'assignment':{'task':copy.deepcopy(state['task']), 'obligations':copy.deepcopy(index['obligations']),
                           'complete_source':base+'/original-assignment.json'},
             'plan':{'tasks':copy.deepcopy(state['tasks']), 'completed_tasks':copy.deepcopy(state['completed_tasks']),
                     'completed_obligations':copy.deepcopy(state.get('completed_obligations',[])),
                     'next_phase':state['next_phase'], 'snapshot':state['snapshot'],
                     'final_context':state.get('final_context',False)},
             'resources':resources,'remaining':remaining,
             'diagnostics':{'summary':excerpt(raw_diagnostics),'complete_source':base+'/diagnostic-context.json'}}
    envelope={key:context[key] for key in ('assignment','resources','remaining')}
    if len(json.dumps(envelope,ensure_ascii=False).encode())>64*1024:
        raise DeliveryError('CONTEXT_CAPACITY: authoritative decision envelope exceeds inline limit',4)
    validate_context(context)
    return context


def materialize_evidence(context, journal, home, direct):
    """Make declared retained evidence accessible inside either role environment."""
    import os
    import shutil
    from pathlib import Path
    from .config import within
    from .evidence import retained_bytes, RUN_LIMIT
    base=str(home) if direct else '/tmp/delivery-home'
    copied={}
    def visit(value):
        if isinstance(value,list): return [visit(item) for item in value]
        if not isinstance(value,dict): return value
        result={key:visit(item) for key,item in value.items()}
        relative=result.get('evidence_path')
        if isinstance(relative,str) and Path(relative).parts[:1]==('evidence',):
            source=within(journal.path,relative)
            if direct and source.is_dir():
                result['evidence_path']=str(source)
                return result
            if relative not in copied and source.is_dir():
                size=sum(item.stat().st_size for item in source.rglob('*') if item.is_file() and not item.is_symlink())
                if retained_bytes(journal.path/'evidence')+size>RUN_LIMIT:
                    raise DeliveryError('EVIDENCE_LIMIT: sandbox evidence view exceeds run capacity',5)
                target=within(home,'retained-evidence/'+Path(relative).name)
                target.mkdir(parents=True,exist_ok=True,mode=0o700)
                for item in source.rglob('*'):
                    if item.is_symlink(): raise DeliveryError('EVIDENCE_INVALID: linked retained evidence',7)
                    if item.is_file():
                        dest=within(home,(target/item.relative_to(source)).relative_to(home).as_posix())
                        dest.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
                        shutil.copyfile(item,dest)
                        os.chmod(dest,0o600)
                copied[relative]=base+'/retained-evidence/'+Path(relative).name
            if relative in copied: result['evidence_path']=copied[relative]
        return result
    return visit(copy.deepcopy(context))
