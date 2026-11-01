"""Bounded control recovery never grants new authority or resets budgets."""
import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.agents/skills/delegate-change/scripts'))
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
        with patch.object(self.runner,'invoke',side_effect=[invalid,self.valid]) as invoke:
            self.runner.supervise()
        self.assertEqual(invoke.call_count,2)
        self.assertEqual(self.runner.s['status'],'REPAIR')
        self.assertEqual(self.runner.journal.load()['recovery']['attempts'],1)
        self.assertTrue(list((self.runner.journal.path/'decisions').glob('rejected-*.json')))

    def test_cutoff_and_transient_use_bounded_correction(self):
        for kind in ('output-cutoff','transient-provider'):
            with self.subTest(kind=kind):
                with patch.object(self.runner,'invoke',side_effect=[ControlFailure(kind,'private diagnostic'),self.valid]) as invoke:
                    self.runner.supervise()
                self.assertEqual(invoke.call_count,2)
                self.assertIn('correction',invoke.call_args.kwargs['context'])

    def test_permanent_provider_failure_does_not_retry(self):
        with patch.object(self.runner,'invoke',side_effect=ControlFailure('permanent-provider','authentication or unsupported protocol')) as invoke:
            with self.assertRaises(ControlFailure): self.runner.supervise()
        self.assertEqual(invoke.call_count,1)
        self.assertEqual(self.runner.s['recovery']['attempts'],0)

    def test_exhaustion_and_resume_preserve_limits(self):
        with patch.object(self.runner,'invoke',side_effect=ControlFailure('output-cutoff','cutoff')) as invoke:
            with self.assertRaisesRegex(ControlFailure,'RECOVERY_EXHAUSTED'): self.runner.supervise()
        self.assertEqual(invoke.call_count,3)
        saved=self.runner.journal.load()
        self.assertEqual(saved['recovery']['attempts'],2)
        self.runner.s.update(saved)
        with patch.object(self.runner,'invoke',side_effect=ControlFailure('output-cutoff','cutoff')) as invoke:
            with self.assertRaisesRegex(ControlFailure,'RECOVERY_EXHAUSTED'): self.runner.supervise()
        self.assertEqual(invoke.call_count,0)
        self.assertEqual(self.runner.s['recovery']['attempts'],2)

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
        config['budget']['final_supervisor_calls']=2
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
                self.runner.invoke('supervisor',self.runner.s['task'],decision=True)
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
        with patch.object(self.runner,'invoke',side_effect=[invalid,self.valid]) as invoke:
            self.runner.supervise()
        self.assertEqual(invoke.call_count,2)
        self.assertEqual(self.runner.s['status'],'REPAIR')
        self.assertIsNone(self.runner.s['override']['resource'])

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
