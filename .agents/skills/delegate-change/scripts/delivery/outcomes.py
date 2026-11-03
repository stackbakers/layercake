"""Durable generation-bound stop records; only verified PASSED is completion."""
import uuid
from .config import atomic_json

STOPS={'PASSED','FAILED','BLOCKED','BUDGET_EXHAUSTED','CANCELLED','INTERRUPTED'}


def invalidate_completion(journal):
    path=journal.path/'completion.json'
    if path.exists():path.unlink()


def publish(journal,state):
    generation=uuid.uuid4().hex
    state['outcome_generation']=generation
    all_ids=[item['id'] for item in state.get('obligation_index',{}).get('obligations',[])]
    completed=set(state.get('completed_obligations',[]))
    status=state['status']
    next_action={'PASSED':'No implementation work remains; commit, integration and archive require separate instructions',
                 'BUDGET_EXHAUSTED':'Inspect remaining work and explicitly adjust the limiting approved budget',
                 'INTERRUPTED':'Reconcile retained processes/workspace/imports, then explicitly resume',
                 'CANCELLED':'Cancelled; retained evidence remains available',
                 'NEEDS_SUPERVISOR':'Attached supervisor must provide a validated decision',
                 'BLOCKED':'Inspect private reason and evidence; resolve the identified authority, resource or source conflict',
                 'FAILED':'Inspect private failure evidence and reconcile the checkpoint before explicit resume'}[status]
    outcome={'schema_version':1,'generation':generation,'run_id':state['run_id'],'status':status,
             'snapshot':state['snapshot'],'reason':state.get('reason'),'reason_code':state.get('reason_code',status),
             'completed_tasks':state['completed_tasks'],
             'remaining_obligations':[] if status=='PASSED' else [item for item in all_ids if item not in completed],
             'checks':state['checks'],'review_snapshot':state.get('review_snapshot'),'final_snapshot':state.get('final_snapshot'),
             'reports_path':'reports','evidence_path':'evidence','counters':state['counters'],
             'recovery':state.get('recovery',{}),'seconds':state['seconds'],'budget':state['config']['budget'],
             'unknown_cost_calls':state['unknown_cost_calls'],'cost_gap':state.get('cost_gap'),
             'next_action':next_action}
    if journal.backend == 'sqlite':
        journal.pending_outcome = outcome
    else:
        export(journal, outcome)
    return generation


def export(journal, outcome):
    atomic_json(journal.path/'outcome.json', outcome)
    atomic_json(journal.path/'outcomes'/(outcome['generation']+'.json'), outcome)
