#!/usr/bin/env python3
"""Network-free CLI harness exercising production adapter and runner paths."""
import hashlib
import json
import os
from pathlib import Path
import sys
import time

if '--version' in sys.argv:
    print('delivery-fixture 2'); sys.exit(0)
if '--help' in sys.argv:
    print('--json --output-schema --sandbox'); sys.exit(0)
if sys.argv[1:]==['login','status']:
    sys.exit(0)
prompt=sys.stdin.read()
payload=json.loads(prompt.rsplit('\n',1)[-1])
task=payload['task']
role=task['role']
scenario=os.environ.get('DELIVERY_FIXTURE_SCENARIO','repair')
ledger=Path(os.environ['DELIVERY_FIXTURE_EVENTS'])
prior=[json.loads(line) for line in ledger.read_text().splitlines()] if ledger.exists() else []
ordinal=sum(item['role']==role for item in prior)+1
with ledger.open('a') as stream: stream.write(json.dumps({'role':role,'ordinal':ordinal,'scope':task['write_scope']})+'\n')
if scenario=='slow': time.sleep(.3)
def emit(value):
    print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':json.dumps(value)}}))
    print(json.dumps({'type':'turn.completed','usage':{'input_tokens':10,'output_tokens':10,'cached_input_tokens':0}}))
if role=='supervisor':
    context=payload['evidence']
    if scenario in ('cutoff','transient','permanent') and ordinal==1:
        code={'cutoff':'max_output_tokens','transient':'rate_limit_exceeded','permanent':'invalid_api_key'}[scenario]
        print(json.dumps({'type':'turn.failed','error':{'code':code}}))
        sys.exit(1)
    value={'schema_version':2,'snapshot':context['plan']['snapshot'],'reason':'Fixture decision'}
    if not context['plan']['tasks']:
        value.update(action='plan',packages=[{'package_id':'fix','goal':'Fix value',
                     'obligation_ids':[item['id'] for item in context['assignment']['obligations']],
                     'success_conditions':[],'dependencies':[],'write_scope':context['assignment']['task']['write_scope']}])
        if scenario=='invalid-always' or (scenario=='invalid-plan' and ordinal==1): value['packages']=[]
    else: value['action']='continue'
    emit(value); sys.exit(0)
if role=='reviewer' and scenario=='review-cutoff' and ordinal==1:
    print(json.dumps({'type':'turn.failed','error':{'code':'max_output_tokens'}}));sys.exit(1)
modified=[]
if role=='implementer':
    target=Path('value.txt')
    if task['write_scope']:
        if scenario=='interrupt-writer' and ordinal==1:
            target.write_text('2\n')
            time.sleep(10)
        old=target.read_text()
        new='2\n' if old=='0\n' else '1\n'
        target.write_text(new)
        modified=['value.txt'] if new!=old else []
    else:
        before=payload['evidence']['original_manifest']['value.txt']['hash']
        modified=['value.txt'] if hashlib.sha256(target.read_bytes()).hexdigest()!=before else []
    if scenario=='writer-invalid' and ordinal==1:
        emit({});sys.exit(0)
value=Path('value.txt').read_text()
findings=[]
if role in ('reviewer','final_reviewer') and (value!='1\n' or (scenario=='final-never-pass' and role=='final_reviewer')):
    findings=[{'id':'value','severity':'blocking','file':'value.txt','evidence':'Value is incorrect',
               'requirement':task['acceptance_criteria'][0],'status':'open','resolution_evidence':None}]
report={'task_id':task['task_id'],'run_id':task['run_id'],'snapshot':task['base_snapshot'],
        'status':'completed','summary':'Fixture report','changed_files':modified,'checks':[],
        'findings':findings,'blockers':[],
        'acceptance':[{'criterion':item,'satisfied':not findings,'evidence':'Read candidate value'} for item in task['acceptance_criteria']]}
emit(report)
