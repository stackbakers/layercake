"""Real CLI, adapter, schema and process acceptance; never calls a provider."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT=Path(__file__).resolve().parents[1]
CLI=ROOT/'.agents/skills/delegate-change/scripts/agent-delivery'
sys.path.insert(0,str(CLI.parent))
from delivery.storage import alive


class AutonomousTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name)
        self.root=self.base/'repo';self.root.mkdir()
        subprocess.run(['git','init','-q',str(self.root)],check=True)
        (self.root/'value.txt').write_text('0\n')
        self.bin=self.base/'bin';self.bin.mkdir()
        shutil.copyfile(ROOT/'tests/fixtures/delivery/harness.py',self.bin/'codex')
        (self.bin/'codex').chmod(0o700)
        self.events=self.base/'provider-calls.jsonl'
        self.env=dict(os.environ,PATH=str(self.bin)+os.pathsep+os.environ['PATH'],DELIVERY_FIXTURE_EVENTS=str(self.events))
        self.env.pop('AGENT_DELIVERY_WORKER',None)
        config=json.loads((ROOT/'.agents/skills/delegate-change/config/defaults.json').read_text())
        config.update(configured=True)
        config['execution']['mode']='direct'
        config['supervisor']['mode']='detached'
        config['recovery']['backoff_seconds']=0
        resource={'id':'fixture','display_name':'Synthetic CLI fixture','harness':'codex','model_id':'fixture',
            'reasoning':None,'enabled':True,'cost_class':'economy','implementation_policy':'normal',
            'supported_roles':list(config['roles']),'availability':'ready',
            'pricing':{'currency':None,'input_per_million':None,'cached_input_per_million':None,'output_per_million':None,'verified_at':None}}
        config['resources']=[resource]
        for binding in config['roles'].values():binding['candidates']=['fixture']
        config['verification']['checks']=[{'id':'full-fixture','program':sys.executable,
            'args':['-c','from pathlib import Path; print("fixture check"); assert Path("value.txt").read_text()=="1\\n"'],
            'cwd':'.','required':True,'timeout_minutes':1}]
        self.data=self.root/'.git/agent-delivery';self.data.mkdir()
        (self.data/'config.json').write_text(json.dumps(config))
        self.task={'task_id':'fixture','run_id':'new','role':'implementer','goal':'Set value to one',
            'acceptance_criteria':['value.txt contains 1'],'dependencies':[],'context_files':['value.txt'],
            'write_scope':['.'],'non_goals':['No commits'],'check_ids':['full-fixture'],
            'base_snapshot':'new','max_minutes':1,'premium_exception_reason':None}
        self.taskfile=self.base/'task.json';self.taskfile.write_text(json.dumps(self.task))

    def cli(self,*args):
        return subprocess.run([sys.executable,str(CLI),*args],cwd=self.root,env=self.env,capture_output=True,text=True,timeout=30)

    def wait_run(self,run_id):
        path=self.data/'runs'/run_id/'state.json'
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            state=json.loads(path.read_text())
            if state['status'] in ('PASSED','FAILED','BLOCKED','BUDGET_EXHAUSTED','INTERRUPTED','CANCELLED') and not alive(state.get('runner_process')):return state
            time.sleep(.05)
        self.fail('Fixture run did not reach terminal outcome')

    def test_unattended_cli_repairs_and_finishes(self):
        result=self.cli('run','--task-file',str(self.taskfile))
        self.assertEqual(result.returncode,0,result.stderr)
        state=json.loads(result.stdout)
        self.assertEqual(state['status'],'PASSED')
        calls=[json.loads(line) for line in self.events.read_text().splitlines()]
        self.assertEqual([item['role'] for item in calls],['supervisor','implementer','supervisor','implementer','reviewer','final_reviewer'])
        self.assertEqual(state['counters']['calls'],6)
        completion=json.loads((self.data/'runs'/state['run_id']/'completion.json').read_text())
        self.assertEqual(completion['snapshot'],state['snapshot'])

    def test_background_survives_launcher_exit_and_is_observable(self):
        self.env['DELIVERY_FIXTURE_SCENARIO']='slow'
        result=self.cli('run','--task-file',str(self.taskfile),'--background')
        self.assertEqual(result.returncode,0,result.stderr)
        ready=json.loads(result.stdout)
        status=self.cli('status',ready['run_id'])
        self.assertEqual(status.returncode,0,status.stderr)
        self.assertIn('runner_alive',json.loads(status.stdout))
        state=self.wait_run(ready['run_id'])
        self.assertEqual(state['status'],'PASSED',state['reason'])

    def test_explicit_check_phases_execute_in_order_and_finish_fresh(self):
        config=json.loads((self.data/'config.json').read_text())
        config['verification']['checks'][0]['phases']=['package']
        full=dict(config['verification']['checks'][0],id='full-release-fixture',phases=['pre_final_review','final_verify'])
        config['verification']['checks'].append(full)
        (self.data/'config.json').write_text(json.dumps(config))
        result=self.cli('run','--task-file',str(self.taskfile))
        self.assertEqual(result.returncode,0,result.stderr)
        state=json.loads(result.stdout)
        events=[json.loads(line) for line in (self.data/'runs'/state['run_id']/'events.jsonl').read_text().splitlines()]
        checks=[event for event in events if event['type']=='check']
        self.assertEqual([(event['check_id'],event['phase']) for event in checks],
            [('full-fixture','package'),('full-fixture','package'),('full-release-fixture','pre_final_review'),('full-release-fixture','final_verify')])
        self.assertNotEqual(checks[-1]['evidence_path'],checks[-2]['evidence_path'])
        self.assertEqual(checks[-1]['snapshot'],state['snapshot'])
        outcome=json.loads((self.data/'runs'/state['run_id']/'outcome.json').read_text())
        completion=json.loads((self.data/'runs'/state['run_id']/'completion.json').read_text())
        self.assertEqual(completion['outcome_generation'],outcome['generation'])
        self.assertEqual(outcome['remaining_obligations'],[])

    def test_fault_injection_recovers_without_chat(self):
        for scenario in ('invalid-plan','cutoff','transient','writer-invalid'):
            with self.subTest(scenario=scenario):
                (self.root/'value.txt').write_text('0\n')
                self.events.unlink(missing_ok=True)
                self.env['DELIVERY_FIXTURE_SCENARIO']=scenario
                result=self.cli('run','--task-file',str(self.taskfile))
                self.assertEqual(result.returncode,0,result.stderr)
                state=json.loads(result.stdout)
                self.assertEqual(state['status'],'PASSED')
                calls=[json.loads(line) for line in self.events.read_text().splitlines()]
                self.assertEqual(state['counters']['calls'],len(calls))
                self.assertEqual(len(calls),7)
                private=self.data/'runs'/state['run_id']
                self.assertGreaterEqual(json.loads((private/'state.json').read_text())['recovery']['attempts'],1)
                self.assertTrue((private/'outcome.json').exists())
                self.assertEqual((self.root/'value.txt').read_text(),'1\n')

    def test_terminal_faults_stop_without_extra_provider_calls(self):
        for scenario,expected_calls,status in [('permanent',1,'FAILED'),('invalid-always',3,'FAILED'),('final-never-pass',9,'BLOCKED')]:
            with self.subTest(scenario=scenario):
                (self.root/'value.txt').write_text('0\n')
                self.events.unlink(missing_ok=True)
                self.env['DELIVERY_FIXTURE_SCENARIO']=scenario
                result=self.cli('run','--task-file',str(self.taskfile))
                self.assertNotEqual(result.returncode,0)
                state=json.loads(result.stdout)
                self.assertEqual(state['status'],status)
                calls=self.events.read_text().splitlines()
                self.assertEqual(len(calls),expected_calls)
                private=self.data/'runs'/state['run_id']
                self.assertFalse((private/'completion.json').exists())
                self.assertEqual(json.loads((private/'outcome.json').read_text())['status'],status)
                self.cli('status',state['run_id'])
                self.assertEqual(len(self.events.read_text().splitlines()),expected_calls)

    def test_background_rejects_attached_and_duplicate_runner(self):
        self.env['DELIVERY_FIXTURE_SCENARIO']='slow'
        ready=self.cli('run','--task-file',str(self.taskfile),'--background')
        self.assertEqual(ready.returncode,0,ready.stderr)
        run_id=json.loads(ready.stdout)['run_id']
        duplicate=self.cli('run','--task-file',str(self.taskfile),'--background')
        self.assertNotEqual(duplicate.returncode,0)
        state=self.wait_run(run_id)
        self.assertEqual(state['status'],'PASSED')
        config=json.loads((self.data/'config.json').read_text());config['supervisor']['mode']='attached'
        (self.data/'config.json').write_text(json.dumps(config))
        result=self.cli('run','--task-file',str(self.taskfile),'--background')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('BACKGROUND_REQUIRES_DETACHED',result.stderr)

    def test_observer_disconnect_does_not_stop_runner(self):
        self.env['DELIVERY_FIXTURE_SCENARIO']='slow'
        ready=self.cli('run','--task-file',str(self.taskfile),'--background')
        run_id=json.loads(ready.stdout)['run_id']
        observer=subprocess.Popen([sys.executable,str(CLI),'status',run_id,'--follow'],cwd=self.root,
                                  env=self.env,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        observer.stdout.readline()
        observer.terminate();observer.wait(timeout=3);observer.stdout.close()
        self.assertEqual(self.wait_run(run_id)['status'],'PASSED')

    def test_reviewer_cutoff_recovers_without_outer_supervisor(self):
        self.env['DELIVERY_FIXTURE_SCENARIO']='review-cutoff'
        result=self.cli('run','--task-file',str(self.taskfile))
        self.assertEqual(result.returncode,0,result.stderr)
        state=json.loads(result.stdout)
        self.assertEqual(state['status'],'PASSED')
        self.assertEqual(state['counters']['calls'],7)

    def test_interrupted_writer_preserves_edits_and_resumes_same_accounting(self):
        import signal
        self.env['DELIVERY_FIXTURE_SCENARIO']='interrupt-writer'
        result=self.cli('run','--task-file',str(self.taskfile),'--background')
        self.assertEqual(result.returncode,0,result.stderr)
        ready=json.loads(result.stdout)
        path=self.data/'runs'/ready['run_id']/'state.json'
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            state=json.loads(path.read_text())
            candidate=state.get('writer_candidate')
            if candidate:
                retained=path.parent/candidate['source']/'value.txt'
                if retained.exists() and retained.read_text()=='2\n':break
            time.sleep(.05)
        else:self.fail('Writer did not reach preserved edit')
        os.kill(ready['runner']['pid'],signal.SIGTERM)
        stopped=self.wait_run(ready['run_id'])
        self.assertEqual(stopped['status'],'INTERRUPTED')
        self.assertEqual(retained.read_text(),'2\n')
        self.assertEqual((self.root/'value.txt').read_text(),'0\n')
        spent=stopped['counters']['calls']
        self.env['DELIVERY_FIXTURE_SCENARIO']='repair'
        resumed=self.cli('resume',ready['run_id'],'--use-current-config')
        self.assertEqual(resumed.returncode,0,resumed.stderr)
        completed=json.loads(resumed.stdout)
        self.assertEqual(completed['run_id'],ready['run_id'])
        self.assertGreater(completed['counters']['calls'],spent)
        self.assertEqual(completed['counters']['calls'],len(self.events.read_text().splitlines()))
        self.assertEqual((self.root/'value.txt').read_text(),'1\n')

    def test_live_smoke_requires_consent_and_fixture_path_is_bounded(self):
        rejected=self.cli('smoke-autonomous','--max-calls','12','--max-minutes','5')
        self.assertNotEqual(rejected.returncode,0)
        self.assertFalse(self.events.exists())
        completed=self.cli('smoke-autonomous','--accept-cost','--max-calls','12','--max-minutes','5')
        self.assertEqual(completed.returncode,0,completed.stderr)
        result=json.loads(completed.stdout)
        self.assertEqual(result['status'],'PASSED')
        self.assertTrue(result['fault_injected'])
        self.assertLessEqual(result['counters']['calls'],12)
        self.assertTrue(Path(result['outcome_path']).exists())

    def test_legacy_detached_resume_creates_valid_obligation_plan(self):
        self.env['DELIVERY_FIXTURE_SCENARIO']='permanent'
        failed=self.cli('run','--task-file',str(self.taskfile))
        state=json.loads(failed.stdout)
        path=self.data/'runs'/state['run_id']/'state.json'
        old=json.loads(path.read_text())
        old.pop('obligation_index');old.pop('state_version')
        path.write_text(json.dumps(old))
        self.env['DELIVERY_FIXTURE_SCENARIO']='repair'
        resumed=self.cli('resume',state['run_id'])
        self.assertEqual(resumed.returncode,0,resumed.stderr)
        result=json.loads(resumed.stdout)
        self.assertEqual(result['status'],'PASSED')
        self.assertEqual(result['counters']['calls'],7)
        self.assertTrue((path.parent/'migration-backups/state-v1.json').exists())

    def test_stale_owner_is_visible_without_provider_calls(self):
        from delivery.config import Repository
        from delivery.runner import new_state
        from delivery.storage import Journal
        repo=Repository(self.root)
        config=json.loads((self.data/'config.json').read_text())
        state=new_state(repo,config,self.task,'stale')
        state.update(status='IMPLEMENT',runner_process={'pid':os.getpid(),'start':'not-this-process'})
        Journal(repo,'stale').save(state)
        observed=self.cli('status','stale')
        result=json.loads(observed.stdout)
        self.assertEqual(result['ownership'],'LOST')
        self.assertFalse(result['runner_alive'])
        self.assertFalse(result['outcome_available'])
        self.assertFalse(self.events.exists())

    def test_resume_preparation_blocker_publishes_current_outcome(self):
        from delivery.config import Repository
        from delivery.runner import new_state
        from delivery.storage import Journal
        repo=Repository(self.root)
        config=json.loads((self.data/'config.json').read_text())
        state=new_state(repo,config,self.task,'conflict')
        state.update(status='INTERRUPTED',pending_import={'invocation':'legacy','files':['value.txt']})
        journal=Journal(repo,'conflict');journal.save(state)
        resumed=self.cli('resume','conflict')
        self.assertNotEqual(resumed.returncode,0)
        outcome=json.loads((journal.path/'outcome.json').read_text())
        self.assertEqual(outcome['status'],'BLOCKED')
        self.assertIn('legacy pending import',outcome['reason'])
        self.assertIsNotNone(journal.load()['pending_import'])
        self.assertFalse(self.events.exists())

    def test_lost_owner_resume_records_interruption_before_work_and_keeps_budget(self):
        from delivery.config import Repository
        from delivery.runner import new_state
        from delivery.storage import Journal
        repo=Repository(self.root)
        config=json.loads((self.data/'config.json').read_text())
        state=new_state(repo,config,self.task,'lost-resume')
        state.update(status='IMPLEMENT',runner_process={'pid':os.getpid(),'start':'old-process'})
        state['counters']['calls']=7
        journal=Journal(repo,'lost-resume');journal.save(state)
        resumed=self.cli('resume','lost-resume')
        self.assertEqual(resumed.returncode,0,resumed.stderr)
        current=json.loads(resumed.stdout)
        self.assertEqual(current['counters']['calls'],13)
        outcomes=[json.loads(path.read_text()) for path in (journal.path/'outcomes').glob('*.json')]
        self.assertTrue(any(item['status']=='INTERRUPTED' for item in outcomes))
        events=[json.loads(line) for line in (journal.path/'events.jsonl').read_text().splitlines()]
        interrupted=next(i for i,item in enumerate(events) if item.get('status')=='INTERRUPTED')
        reserved=next(i for i,item in enumerate(events) if item['type']=='reserved')
        self.assertLess(interrupted,reserved)

    def test_final_call_budget_stops_before_unfunded_review(self):
        config=json.loads((self.data/'config.json').read_text());config['budget']['max_calls']=8
        (self.data/'config.json').write_text(json.dumps(config))
        self.env['DELIVERY_FIXTURE_SCENARIO']='final-never-pass'
        result=self.cli('run','--task-file',str(self.taskfile))
        self.assertEqual(result.returncode,6,result.stderr)
        state=json.loads(result.stdout)
        self.assertEqual(state['status'],'BUDGET_EXHAUSTED')
        self.assertEqual(state['counters']['calls'],8)
        self.assertEqual(len(self.events.read_text().splitlines()),8)
        self.assertFalse((self.data/'runs'/state['run_id']/'completion.json').exists())

    def test_missing_required_evidence_cannot_pass_or_leak_private_output(self):
        config=json.loads((self.data/'config.json').read_text())
        config['verification']['checks'][0]['reports']=['required-report.json']
        config['verification']['checks'][0]['args']=['-c','from pathlib import Path; print("SECRET-EVIDENCE-MARKER"); assert Path("value.txt").read_text()=="1\\n"']
        (self.data/'config.json').write_text(json.dumps(config))
        result=self.cli('run','--task-file',str(self.taskfile))
        self.assertNotEqual(result.returncode,0)
        state=json.loads(result.stdout)
        self.assertNotEqual(state['status'],'PASSED')
        self.assertNotEqual(state['status'],'NEEDS_SUPERVISOR')
        private=self.data/'runs'/state['run_id']
        self.assertFalse((private/'completion.json').exists())
        self.assertNotIn('SECRET-EVIDENCE-MARKER',result.stdout)
        self.assertNotIn('SECRET-EVIDENCE-MARKER',(private/'events.jsonl').read_text())
        self.assertTrue(any('SECRET-EVIDENCE-MARKER' in path.read_text() for path in (private/'evidence').glob('*/stdout.log')))
        reports=[json.loads(path.read_text()) for path in (private/'evidence').glob('*/reports.json')]
        self.assertTrue(any(item['incomplete'] for item in reports))

    def test_background_preserves_relative_task_and_config_paths(self):
        nested=self.root/'inputs'; nested.mkdir()
        (nested/'task.json').write_text(json.dumps(self.task))
        shutil.copyfile(self.data/'config.json',nested/'config.json')
        result=subprocess.run([sys.executable,str(CLI),'run','--task-file','task.json',
                               '--config-file','config.json','--accept-defaults','--background'],
                              cwd=nested,env=self.env,capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr)
        ready=json.loads(result.stdout[result.stdout.index('{'):])
        self.assertEqual(self.wait_run(ready['run_id'])['status'],'PASSED')

    def test_background_resume_preserves_relative_decision_path(self):
        self.env['DELIVERY_FIXTURE_SCENARIO']='permanent'
        failed=self.cli('run','--task-file',str(self.taskfile))
        run_id=json.loads(failed.stdout)['run_id']
        state=json.loads((self.data/'runs'/run_id/'state.json').read_text())
        nested=self.root/'inputs'; nested.mkdir()
        # Inputs are created before the failed snapshot is reconciled on resume.
        decision={'schema_version':2,'action':'plan','snapshot':None,'reason':'Resume fixture',
                  'packages':[{'package_id':'fix','goal':'Fix value',
                    'obligation_ids':[o['id'] for o in state['obligation_index']['obligations']],
                    'success_conditions':[],'dependencies':[],'write_scope':['.']}]}
        decision_path=self.base/'decision.json'
        # Keep the decision outside captured source so its snapshot is stable.
        from delivery.storage import snapshot
        decision['snapshot']=snapshot(self.root)
        decision_path.write_text(json.dumps(decision))
        self.env['DELIVERY_FIXTURE_SCENARIO']='repair'
        relative=os.path.relpath(decision_path,nested)
        result=subprocess.run([sys.executable,str(CLI),'resume',run_id,'--decision',relative,'--background'],
                              cwd=nested,env=self.env,capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(self.wait_run(run_id)['status'],'PASSED')
