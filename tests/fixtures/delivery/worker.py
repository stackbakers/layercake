#!/usr/bin/env python3
"""Synthetic worker, intentionally no provider call. Scenario selected by argv."""
import json
from pathlib import Path
import sys

payload = json.loads(sys.stdin.read().rsplit('\n', 1)[-1])
task = payload['task']
scenario = sys.argv[1]
role = task['role']
modified = []
if role == 'implementer':
    target = Path('value.txt')
    old = target.read_text()
    # Initial attempt is deliberately imperfect; repair fixes it.
    new = '2\n' if old == '0\n' or scenario == 'never-fix' else '1\n'
    if new != old:
        target.write_text(new)
        modified.append('value.txt')
if scenario == 'ignored-artifact' and role == 'implementer':
    Path('cache.tsbuildinfo').write_text('generated')
findings = []
if (role in ('reviewer', 'final_reviewer') and Path('value.txt').read_text() != '1\n' and not (scenario == 'final-repair' and role == 'reviewer')):
    findings = [{'id':'wrong-value','severity':'blocking','file':'value.txt','evidence':'value is not 1',
                 'requirement':task['acceptance_criteria'][0],'status':'open','resolution_evidence':None}]
report = {'task_id':task['task_id'],'run_id':task['run_id'],'status':'completed',
          'snapshot':task['base_snapshot'],'summary':'Synthetic behavior test',
          'changed_files':modified,'checks':[],'findings':findings,'blockers':[],
          'acceptance':[{'criterion':c,'satisfied':not findings,'evidence':'Read value.txt'} for c in task['acceptance_criteria']]}
if scenario == 'invalid':
    report = {'finished':True}
print(json.dumps({'type':'thread.started','thread_id':'fixture-session'}))
print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':json.dumps(report)}}))
print(json.dumps({'type':'turn.completed','usage':{'input_tokens':20,'output_tokens':10,'cached_input_tokens':0}}))
if scenario == 'nonzero':
    sys.exit(9)
