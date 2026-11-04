"""Bounded control recovery never grants new authority or resets budgets."""
import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'template/.agents/skills/delegate-change/scripts'))
from delivery.recovery import ControlFailure, provider_failure
from delivery.config import DeliveryError
from delivery import adapters


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        from tests import test_agent_delivery as fixtures
        self.fixture=fixtures.DeliveryTests(); self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.runner=self.fixture.runner()
        self.fixture.plan(self.runner)
        self.runner.s.update(status='NEEDS_SUPERVISOR',next_phase='REPAIR')
        self.runner.c['recovery']['backoff_seconds']=0
        self.valid={'action':'continue','snapshot':self.runner.s['snapshot'],'reason':'Apply exact repair'}

    def test_structured_failure_codes_and_unknown_errors(self):
        for code,expected in [('rate_limit_exceeded','transient-provider'),('max_output_tokens','output-cutoff'),
                              ('invalid_api_key','permanent-provider'),('unsupported_schema','permanent-provider')]:
            self.assertEqual(provider_failure({'error':{'code':code}}),expected)
        self.assertEqual(provider_failure({'error':'retry me please'}),'permanent-provider')

    def test_invalid_decision_corrects_and_retains_attempt_across_resume(self):
        invalid={'action':'plan','snapshot':self.runner.s['snapshot'],'reason':'missing packages'}
        with self.assertRaises(DeliveryError):
            self.runner.decision(invalid)
        self.runner.decision(self.valid)
        self.assertEqual(self.runner.s['status'], 'REPAIR')
        self.assertEqual(self.runner.s['counters']['calls'], 0)
        self.assertTrue(list((self.runner.journal.path/'decisions').glob('rejected-*.json')))

    def test_explicit_replan_supersedes_rejected_writer_without_import(self):
        import json
        from delivery.runner import Runner, new_state
        from delivery.storage import Journal
        fixture=self.fixture
        folder=fixture.root/'openspec/changes/fixture'; folder.mkdir(parents=True)
        spec=folder/'tasks.md'; spec.write_text('- [ ] Original requirement\n')
        task=copy.deepcopy(fixture.task); task['context_files']=['openspec/changes/fixture/tasks.md']
        config=copy.deepcopy(fixture.config); config['execution']['mode']='direct'
        state=new_state(fixture.repo,config,task,'replan-rejected')
        runner=Runner(fixture.repo,Journal(fixture.repo,'replan-rejected'),state,adapter_module=fixture.runner().adapters)
        code='''import json,sys
from pathlib import Path
t=json.loads(sys.stdin.read().rsplit('\\n',1)[-1])['task']
Path('openspec/changes/fixture/tasks.md').write_text('- [ ] Original requirement\\nEvidence appended\\n')
r={'task_id':t['task_id'],'run_id':t['run_id'],'snapshot':t['base_snapshot'],'status':'completed','summary':'bad','changed_files':['openspec/changes/fixture/tasks.md'],'checks':[],'findings':[],'blockers':[],'acceptance':[]}
print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':json.dumps(r)}}))
print(json.dumps({'type':'turn.completed','usage':{}}))
'''
        with patch.object(runner.adapters,'argv',return_value=[sys.executable,'-c',code]):
            with self.assertRaisesRegex(DeliveryError,'authoritative requirements'):
                runner.invoke('implementer',task)
        candidate=copy.deepcopy(runner.s['writer_candidate'])
        retained=runner.journal.path/candidate['source']/'openspec/changes/fixture/tasks.md'
        evidence=runner.journal.path/'evidence'/candidate['invocation']
        evidence_files={p.relative_to(evidence):p.read_bytes() for p in evidence.rglob('*') if p.is_file()}
        self.assertTrue(evidence_files)
        runner.s.update(status='NEEDS_SUPERVISOR',next_phase='REPAIR')
        runner.s['counters'].update(repairs=2,final_repairs=1)
        counters=copy.deepcopy(runner.s['counters']); seconds=runner.s['seconds']
        plan={'action':'plan','snapshot':runner.s['snapshot'],'reason':'Repair with frozen requirements',
              'packages':[copy.deepcopy(task)]}
        invalid=copy.deepcopy(plan); invalid['packages'][0]['acceptance_criteria']=[]
        with self.assertRaises(DeliveryError): runner.decision(invalid)
        self.assertEqual(runner.s['writer_candidate'],candidate)
        # Exercise the normal resume path after the repository advances.
        runner.s['status']='BLOCKED'
        runner.save()
        (fixture.root/'value.txt').write_text('external change\n')
        with patch.object(Runner,'preflight'):
            fixture.cli('resume','replan-rejected')
        runner.s=runner.journal.load()
        self.assertEqual(runner.s['status'],'NEEDS_SUPERVISOR')
        self.assertNotEqual(runner.s['snapshot'],candidate['snapshot'])
        self.assertEqual(runner.s['writer_candidate'],candidate)
        plan['snapshot']=runner.s['snapshot']
        runner.decision(plan)
        self.assertIsNone(runner.s['writer_candidate'])
        self.assertEqual(runner.journal.load()['writer_candidate'],None)
        self.assertEqual(runner.s['counters'],counters)
        self.assertGreaterEqual(runner.s['seconds'],seconds)
        self.assertEqual(spec.read_text(),'- [ ] Original requirement\n')
        self.assertEqual(retained.read_text(),'- [ ] Original requirement\nEvidence appended\n')
        self.assertEqual({p.relative_to(evidence):p.read_bytes() for p in evidence.rglob('*') if p.is_file()},evidence_files)
        events=[json.loads(line) for line in (runner.journal.path/'events.jsonl').read_text().splitlines()]
        self.assertEqual(events[-2]['superseded_writer_candidate']['invocation'],candidate['invocation'])
        report={'status':'partial','blockers':[],'summary':'remaining','findings':[]}
        with patch.object(runner,'preflight'), patch.object(runner,'invoke',return_value=report) as invoke, \
                patch.object(runner,'recover_writer') as recover:
            runner.drive()
        recover.assert_not_called()
        self.assertFalse(invoke.call_args.kwargs.get('report_only',False))
        self.assertEqual(invoke.call_args.args[0],'implementer')

    def test_replan_cannot_supersede_conflicting_candidate(self):
        from delivery.runner import copy_source, copy_manifest
        from delivery.storage import files
        runner=self.runner; source=runner.journal.path/'retained'; source.mkdir(parents=True)
        before=files(self.fixture.root); copy_source(self.fixture.root,source,before)
        candidate={'source':'retained','snapshot':runner.s['snapshot'],'manifest':copy_manifest(source),
                   'task':copy.deepcopy(self.fixture.task),'invocation':'old','settled':True}
        runner.s['writer_candidate']=candidate
        plan={'action':'plan','snapshot':runner.s['snapshot'],'reason':'New plan',
              'packages':[copy.deepcopy(self.fixture.task)]}
        for conflict in ('pending','owner','snapshot','candidate'):
            with self.subTest(conflict=conflict):
                runner.s['pending_import']={'invocation':'old'} if conflict=='pending' else None
                if conflict=='snapshot': (self.fixture.root/'value.txt').write_text('user edit')
                if conflict=='candidate': (source/'value.txt').write_text('late edit')
                with patch('delivery.runner.alive',return_value=conflict=='owner'):
                    with self.assertRaises(DeliveryError): runner.decision(copy.deepcopy(plan))
                self.assertEqual(runner.s['writer_candidate'],candidate)
                (self.fixture.root/'value.txt').write_text('0\n')
                (source/'value.txt').write_text('0\n')


    def test_preserved_writer_report_repairs_without_new_code_or_repair_counter(self):
        import json
        self.runner.direct=True
        self.runner.c['execution']['mode']='direct'
        code='from pathlib import Path; import json; Path("value.txt").write_text("1\\n"); print(json.dumps({"type":"item.completed","item":{"type":"agent_message","text":"{}"}})); print(json.dumps({"type":"turn.completed","usage":{}}))'
        with patch.object(self.runner.adapters,'argv',return_value=[sys.executable,'-c',code]):
            with self.assertRaises(ControlFailure): self.runner.invoke('implementer',self.runner.s['task'])
        candidate=copy.deepcopy(self.runner.s['writer_candidate'])
        self.assertEqual((self.fixture.root/'value.txt').read_text(),'0\n')
        code='''import json,sys
p=json.loads(sys.stdin.read().rsplit('\\n',1)[-1]); t=p['task']
r={'task_id':t['task_id'],'run_id':t['run_id'],'snapshot':t['base_snapshot'],'status':'completed','summary':'Retained patch report','changed_files':['value.txt'],'checks':[],'findings':[],'blockers':[],'acceptance':[{'criterion':c,'satisfied':True,'evidence':'Read preserved value.txt'} for c in t['acceptance_criteria']]}
print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':json.dumps(r)}}))
print(json.dumps({'type':'turn.completed','usage':{}}))
'''
        with patch.object(self.runner.adapters,'argv',return_value=[sys.executable,'-c',code]):
            report=self.runner.recover_writer()
        self.assertEqual(report['status'],'completed')
        self.assertEqual((self.fixture.root/'value.txt').read_text(),'1\n')
        self.assertEqual(self.runner.s['counters']['calls'],2)
        self.assertEqual(self.runner.s['counters']['repairs'],0)
        self.assertIsNone(self.runner.s['writer_candidate'])
        self.assertEqual((self.runner.journal.path/candidate['source']/'value.txt').read_text(),'1\n')

    def test_interrupted_import_reconciles_once_and_rejects_user_conflict(self):
        from delivery.runner import copy_source, copy_manifest
        from delivery.storage import files
        source=self.runner.journal.path/'retained'; source.mkdir(parents=True)
        before=files(self.fixture.root)
        copy_source(self.fixture.root,source,before)
        (source/'value.txt').write_text('1\n')
        pending={'source':'retained','before':before,'after':copy_manifest(source),'files':['value.txt'],'invocation':'old'}
        self.runner.s['pending_import']=pending
        (self.fixture.root/'value.txt').write_text('user edit\n')
        with self.assertRaisesRegex(DeliveryError,'conflicts'): self.runner.reconcile_import()
        self.assertIsNotNone(self.runner.s['pending_import'])
        (self.fixture.root/'value.txt').write_text('0\n')
        self.runner.reconcile_import()
        self.runner.reconcile_import()
        self.assertEqual((self.fixture.root/'value.txt').read_text(),'1\n')
        self.assertIsNone(self.runner.s['pending_import'])

    def test_partial_report_cannot_complete_package(self):
        from delivery.runner import run_guarded
        report={'status':'partial','blockers':[],'summary':'more work','findings':[]}
        self.runner.s['status']='IMPLEMENT'
        with patch.object(self.runner,'preflight'), patch.object(self.runner,'invoke',return_value=report) as invoke:
            state=run_guarded(self.runner)
        self.assertEqual(state['status'],'NEEDS_SUPERVISOR')
        self.assertEqual(state['completed_tasks'],[])
        self.assertEqual(invoke.call_count,1)

    def test_final_capacity_dimensions_fail_atomically(self):
        from delivery.config import validate
        config=copy.deepcopy(self.runner.c)
        config['review']['final_repair_max']=2
        with self.assertRaises(DeliveryError): validate(config,self.fixture.root)
        config['budget']['final_reserve_calls']=5
        config['budget']['final_check_minutes']=30
        with self.assertRaises(DeliveryError): validate(config,self.fixture.root)
        config['budget']['final_reserve_minutes']=30
        validate(config,self.fixture.root)
        self.assertEqual(self.runner.c['budget']['final_reserve_calls'],3)

    def test_final_reserve_blocks_recovery_before_provider_spawn(self):
        self.runner.s['counters']['calls']=21
        with patch.object(self.runner.adapters,'argv',wraps=self.runner.adapters.argv):
            with self.assertRaisesRegex(DeliveryError,'BUDGET_EXHAUSTED'):
                self.runner.invoke('reviewer',self.runner.s['task'])
        self.assertEqual(self.runner.s['counters']['calls'],21)

    def test_report_repair_refuses_changed_candidate_and_live_owner(self):
        from delivery.runner import copy_source,copy_manifest
        from delivery.storage import files,identity
        import os
        source=self.runner.journal.path/'preserved'; source.mkdir(parents=True)
        copy_source(self.fixture.root,source,files(self.fixture.root))
        self.runner.s['writer_candidate']={'source':'preserved','snapshot':self.runner.s['snapshot'],
            'manifest':copy_manifest(source),'task':self.runner.s['task'],'invocation':'old','settled':True}
        (source/'value.txt').write_text('externally changed')
        with self.assertRaisesRegex(DeliveryError,'edits changed'): self.runner.recover_writer()
        self.runner.s['active_process']={'pid':os.getpid(),'start':identity(os.getpid())}
        with self.assertRaisesRegex(DeliveryError,'ownership'): self.runner.recover_writer()
        self.assertEqual(self.runner.s['counters']['calls'],0)

    def test_unknown_resource_is_corrected_before_worker_launch(self):
        invalid=dict(self.valid,resource='invented-resource')
        with self.assertRaises(DeliveryError):
            self.runner.decision(invalid)
        self.runner.decision(self.valid)
        self.assertEqual(self.runner.s['status'], 'REPAIR')
        self.assertIsNone(self.runner.s['override']['resource'])
        self.assertEqual(self.runner.s['counters']['calls'], 0)


    def test_reconciled_final_import_runs_required_pre_review_gate(self):
        from delivery.runner import copy_source, copy_manifest, run_guarded
        from delivery.storage import files
        from delivery.config import atomic_json
        runner=self.runner
        source=runner.journal.path/'retained'; source.mkdir(parents=True)
        before=files(self.fixture.root)
        copy_source(self.fixture.root,source,before)
        (source/'value.txt').write_text('1\n')
        runner.s.update(final_context=True,status='CHECK',pending_import={
            'source':'retained','before':before,'after':copy_manifest(source),
            'files':['value.txt'],'invocation':'old'})
        atomic_json(runner.journal.path/'reports/old.json',{'status':'completed','blockers':[]})
        runner.direct=True
        runner.c['execution']['mode']='direct'
        runner.c['verification']['checks']=[
            {'id':'pre','program':sys.executable,'args':['-c','raise SystemExit(1)'],
             'cwd':'.','required':True,'timeout_minutes':1,'phases':['pre_final_review']},
            {'id':'final','program':sys.executable,'args':['-c','pass'],
             'cwd':'.','required':True,'timeout_minutes':1,'phases':['final_verify']}]
        runner.reconcile_import()
        with patch.object(runner,'invoke') as invoke:
            state=run_guarded(runner)
        self.assertEqual(state['status'],'NEEDS_SUPERVISOR')
        self.assertEqual(state['next_phase'],'FINAL_REPAIR')
        self.assertEqual([(c['check_id'],c['status']) for c in state['checks']],[('pre','failed')])
        invoke.assert_not_called()
        self.assertFalse((runner.journal.path/'completion.json').exists())

    def test_reconciled_partial_import_requires_remaining_work(self):
        from delivery.runner import copy_source, copy_manifest
        from delivery.storage import files
        from delivery.config import atomic_json
        runner=self.runner
        source=runner.journal.path/'partial'; source.mkdir(parents=True)
        before=files(self.fixture.root); copy_source(self.fixture.root,source,before)
        runner.s['pending_import']={'source':'partial','before':before,'after':copy_manifest(source),
                                   'files':[],'invocation':'partial'}
        atomic_json(runner.journal.path/'reports/partial.json',{'status':'partial','blockers':[]})
        runner.reconcile_import()
        self.assertEqual(runner.s['next_phase'],'REPAIR')
        self.assertEqual(runner.s['completed_tasks'],[])

    def test_semantic_report_repair_with_regeneration_and_late_ignored_artifact(self):
        import os
        from delivery.runner import copy_manifest
        runner=self.runner; runner.direct=True; runner.c['execution']['mode']='direct'
        (self.fixture.root/'.gitignore').write_text('.local/\nartifacts/\n')
        from delivery.storage import snapshot
        runner.s['snapshot']=snapshot(self.fixture.root)
        code='''import json,sys,os
from pathlib import Path
t=json.loads(sys.stdin.read().rsplit('\\n',1)[-1])['task']
writing=bool(t['write_scope'])
if writing:
 Path('value.txt').unlink(); Path('value.txt').write_text('1\\n')
 Path('artifacts').mkdir(); Path('artifacts/run.log').write_text('running')
r={'task_id':t['task_id'],'run_id':t['run_id'],'snapshot':t['base_snapshot'],'status':'completed','summary':'fixture','changed_files':[] if writing else ['value.txt'],'checks':[],'findings':[],'blockers':[],'acceptance':[{'criterion':c,'satisfied':True,'evidence':'read'} for c in t['acceptance_criteria']]}
print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':json.dumps(r)}}))
print(json.dumps({'type':'turn.completed','usage':{}}))
'''
        old=os.umask(0o077)
        try:
            with patch.object(runner.adapters,'argv',return_value=[sys.executable,'-c',code]):
                with self.assertRaises(ControlFailure) as caught: runner.invoke('implementer',runner.s['task'])
                self.assertEqual(caught.exception.kind,'invalid-writer-report')
                candidate=runner.s['writer_candidate']; source=runner.journal.path/candidate['source']
                self.assertEqual((source/'value.txt').stat().st_mode&0o777,0o644)
                (source/'artifacts/run.log').write_text('late output')
                report=runner.recover_writer()
            self.assertEqual(report['status'],'completed')
            self.assertEqual((self.fixture.root/'value.txt').read_text(),'1\n')
            self.assertEqual(runner.s['counters']['calls'],2)
            self.assertEqual(runner.s['counters']['repairs'],0)
        finally: os.umask(old)

    def test_candidate_filter_preserves_existing_ignored_files_and_links(self):
        from delivery.runner import candidate_manifest,copy_manifest
        source=self.runner.journal.path/'candidate';source.mkdir(parents=True)
        (self.fixture.root/'.gitignore').write_text('*.log\n')
        (source/'old.log').write_text('original')
        baseline=copy_manifest(source)
        (source/'old.log').write_text('changed')
        (source/'new.log').write_text('late')
        (source/'link.log').symlink_to('old.log')
        result=candidate_manifest(source,baseline,self.fixture.root)
        self.assertIn('old.log',result);self.assertNotIn('new.log',result);self.assertIn('link.log',result)
