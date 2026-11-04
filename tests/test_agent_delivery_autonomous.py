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
CLI=ROOT/'template/.agents/skills/delegate-change/scripts/agent-delivery'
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
        config=json.loads((ROOT/'template/.agents/skills/delegate-change/config/defaults.json').read_text())
        config.update(configured=True)
        config['execution']['mode']='direct'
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
        from delivery.config import Repository, save_config
        save_config(Repository(self.root),config,approve=True)
        self.task={'task_id':'fixture','run_id':'new','role':'implementer','goal':'Set value to one',
            'acceptance_criteria':['value.txt contains 1'],'dependencies':[],'context_files':['value.txt'],
            'write_scope':['.'],'non_goals':['No commits'],'check_ids':['full-fixture'],
            'base_snapshot':'new','max_minutes':1,'premium_exception_reason':None}
        self.taskfile=self.base/'task.json';self.taskfile.write_text(json.dumps(self.task))

    def cli(self,*args):
        result = subprocess.run([sys.executable,str(CLI),*args],cwd=self.root,env=self.env,capture_output=True,text=True,timeout=30)
        if args[0] not in ('run', 'resume'):
            return result
        # Simulate the attached caller using only public decisions and CLI resume.
        for _ in range(20):
            if result.returncode != 5:
                return result
            state = json.loads(result.stdout)
            if state['status'] != 'NEEDS_SUPERVISOR':
                return result
            saved = json.loads((self.data/'runs'/state['run_id']/'state.json').read_text())
            decision = {'action': 'continue', 'snapshot': state['snapshot'], 'reason': 'Attached fixture correction'}
            if any(c.get('reports') for c in saved['config']['verification']['checks']) and any(c['status'] == 'failed' for c in saved['checks']):
                decision['action'] = 'block'
            if not saved['tasks']:
                decision.update(action='plan', packages=[self.task])
            decision_path = self.base/'attached-decision.json'
            decision_path.write_text(json.dumps(decision))
            result = subprocess.run([sys.executable,str(CLI),'resume',state['run_id'],'--decision',str(decision_path)],cwd=self.root,env=self.env,capture_output=True,text=True,timeout=30)
        self.fail('Attached fixture exceeded handoff limit')

    def wait_run(self,run_id):
        path=self.data/'runs'/run_id/'state.json'
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            state=json.loads(path.read_text())
            if state['status'] in ('PASSED','FAILED','BLOCKED','BUDGET_EXHAUSTED','INTERRUPTED','CANCELLED') and not alive(state.get('runner_process')):return state
            time.sleep(.05)
        self.fail('Fixture run did not reach terminal outcome')

    def test_start_and_resume_publish_owner_for_status_follow(self):
        from unittest.mock import patch
        from delivery import cli
        from delivery.config import Repository

        repo = Repository(self.root)
        observed_runs = []

        def observe_active_runner(runner, **kwargs):
            # Observe the persisted state at the execution boundary, just as an
            # independent status command does while run/resume owns the lock.
            owner = runner.journal.load().get('runner_process')
            self.assertTrue(alive(owner))
            self.assertEqual(owner['pid'], os.getpid())
            samples = []

            def runner_exits(_):
                saved = runner.journal.load()
                saved['runner_process'] = None
                runner.journal.save(saved)

            with patch.object(cli, 'emit', side_effect=samples.append), \
                    patch.object(cli.time, 'sleep', side_effect=runner_exits):
                self.assertEqual(cli.main(['status', runner.s['run_id'], '--follow']), 0)
            self.assertEqual([s['runner_alive'] for s in samples], [True, False])
            self.assertNotIn('ownership', samples[0])
            observed_runs.append(runner.s['run_id'])
            runner.s['status'] = 'NEEDS_SUPERVISOR'
            runner.save()
            return runner.s

        with patch.object(cli, 'Repository', return_value=repo), \
                patch.object(cli, 'run_guarded', side_effect=observe_active_runner), \
                patch.object(cli, 'emit'):
            self.assertEqual(cli.main(['run', '--task-file', str(self.taskfile)]), 5)
            run_id = observed_runs[0]
            path = self.data / 'runs' / run_id / 'state.json'
            saved = json.loads(path.read_text())
            saved['runner_process'] = {'pid': os.getpid(), 'start': 'previous-process'}
            path.write_text(json.dumps(saved))
            self.assertEqual(cli.main(['resume', run_id]), 5)
        self.assertEqual(observed_runs, [run_id, run_id])

    def test_unattended_cli_repairs_and_finishes(self):
        result=self.cli('run','--task-file',str(self.taskfile))
        self.assertEqual(result.returncode,0,result.stderr)
        state=json.loads(result.stdout)
        self.assertEqual(state['status'],'PASSED')
        calls=[json.loads(line) for line in self.events.read_text().splitlines()]
        self.assertEqual([item['role'] for item in calls],['implementer','implementer','reviewer','final_reviewer'])
        self.assertEqual(state['counters']['calls'],4)
        completion=json.loads((self.data/'runs'/state['run_id']/'completion.json').read_text())
        self.assertEqual(completion['snapshot'],state['snapshot'])


    def test_explicit_check_phases_execute_in_order_and_finish_fresh(self):
        config=__import__('delivery.config',fromlist=['Repository']).Repository(self.root).config()[0]
        config['verification']['checks'][0]['phases']=['package']
        full=dict(config['verification']['checks'][0],id='full-release-fixture',phases=['pre_final_review','final_verify'])
        config['verification']['checks'].append(full)
        from delivery.config import Repository, save_config
        save_config(Repository(self.root),config,approve=True)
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
        for scenario in ('writer-invalid',):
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
                self.assertEqual(len(calls),5)
                private=self.data/'runs'/state['run_id']
                self.assertGreaterEqual(json.loads((private/'state.json').read_text())['recovery']['attempts'],1)
                self.assertTrue((private/'outcome.json').exists())
                self.assertEqual((self.root/'value.txt').read_text(),'1\n')

    def test_terminal_faults_stop_without_extra_provider_calls(self):
        for scenario,expected_calls,status in [('final-never-pass',6,'BLOCKED')]:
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



    def test_reviewer_cutoff_recovers_without_outer_supervisor(self):
        self.env['DELIVERY_FIXTURE_SCENARIO']='review-cutoff'
        result=self.cli('run','--task-file',str(self.taskfile))
        self.assertEqual(result.returncode,0,result.stderr)
        state=json.loads(result.stdout)
        self.assertEqual(state['status'],'PASSED')
        self.assertEqual(state['counters']['calls'],5)




    def test_stale_owner_is_visible_without_provider_calls(self):
        from delivery.config import Repository
        from delivery.runner import new_state
        from delivery.storage import Journal
        repo=Repository(self.root)
        config=__import__('delivery.config',fromlist=['Repository']).Repository(self.root).config()[0]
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
        config=__import__('delivery.config',fromlist=['Repository']).Repository(self.root).config()[0]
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
        config=__import__('delivery.config',fromlist=['Repository']).Repository(self.root).config()[0]
        state=new_state(repo,config,self.task,'lost-resume')
        state.update(status='IMPLEMENT',runner_process={'pid':os.getpid(),'start':'old-process'})
        state['counters']['calls']=7
        journal=Journal(repo,'lost-resume');journal.save(state)
        resumed=self.cli('resume','lost-resume')
        self.assertEqual(resumed.returncode,0,resumed.stderr)
        current=json.loads(resumed.stdout)
        self.assertEqual(current['counters']['calls'],11)
        outcomes=[json.loads(path.read_text()) for path in (journal.path/'outcomes').glob('*.json')]
        self.assertTrue(any(item['status']=='INTERRUPTED' for item in outcomes))
        events=[json.loads(line) for line in (journal.path/'events.jsonl').read_text().splitlines()]
        interrupted=next(i for i,item in enumerate(events) if item.get('status')=='INTERRUPTED')
        reserved=next(i for i,item in enumerate(events) if item['type']=='reserved')
        self.assertLess(interrupted,reserved)

    def test_final_call_budget_stops_before_unfunded_review(self):
        config=__import__('delivery.config',fromlist=['Repository']).Repository(self.root).config()[0];config['budget']['max_calls']=5
        from delivery.config import Repository, save_config
        save_config(Repository(self.root),config,approve=True)
        self.env['DELIVERY_FIXTURE_SCENARIO']='final-never-pass'
        result=self.cli('run','--task-file',str(self.taskfile))
        self.assertEqual(result.returncode,6,result.stderr)
        state=json.loads(result.stdout)
        self.assertEqual(state['status'],'BUDGET_EXHAUSTED')
        self.assertEqual(state['counters']['calls'],2)
        self.assertEqual(len(self.events.read_text().splitlines()),2)
        self.assertFalse((self.data/'runs'/state['run_id']/'completion.json').exists())

    def test_missing_required_evidence_cannot_pass_or_leak_private_output(self):
        config=__import__('delivery.config',fromlist=['Repository']).Repository(self.root).config()[0]
        config['verification']['checks'][0]['reports']=['required-report.json']
        config['verification']['checks'][0]['args']=['-c','from pathlib import Path; print("SECRET-EVIDENCE-MARKER"); assert Path("value.txt").read_text()=="1\\n"']
        from delivery.config import Repository, save_config
        save_config(Repository(self.root),config,approve=True)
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
