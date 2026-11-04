"""Focused scheduling, measured-boundary and same-run receipt fixtures."""
import copy
import contextlib
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import patch

if __package__:
    from . import test_agent_delivery as fixtures
else:
    import test_agent_delivery as fixtures
if __package__:
    from .test_agent_delivery import SKILL, FakeAdapters, FakeSandbox
else:
    from test_agent_delivery import SKILL, FakeAdapters, FakeSandbox
from delivery.config import DeliveryError, validate, atomic_json
from delivery.runner import Runner, copy_source, new_state
from delivery.storage import Journal, digest, files, snapshot
from delivery import verification


class VerificationTests(unittest.TestCase):
    setUp = fixtures.DeliveryTests.setUp
    plan = fixtures.DeliveryTests.plan
    continue_ = fixtures.DeliveryTests.continue_
    cli = fixtures.DeliveryTests.cli

    def runner(self, optimized=True, scenario='repair', sqlite=False):
        config = copy.deepcopy(self.config)
        config['verification']['schedule'] = 'optimized' if optimized else 'legacy'
        config['verification']['checks'] = [{'id':'gate', 'program':sys.executable,
            'args':['-c','assert open("value.txt").read() == "1\\n"'],
            'cwd':'.','required':True,'timeout_minutes':1}]
        state = new_state(self.repo, config, copy.deepcopy(self.task), 'test-run')
        journal = Journal.create(self.repo, state) if sqlite else Journal(self.repo, state['run_id'])
        if not sqlite: journal.save(state)
        return Runner(self.repo, journal, state, FakeSandbox(), FakeAdapters(scenario))

    def finish(self, runner):
        runner.drive()
        for _ in range(8):
            if runner.s['status'] == 'PASSED': return
            if not runner.s['tasks']: self.plan(runner)
            else: self.continue_(runner)
            runner.drive()
        self.fail(str(runner.s['status']))

    def test_optimized_clean_candidate_has_one_gate(self):
        (self.root/'value.txt').write_text('1\n')
        runner = self.runner(sqlite=True)
        self.finish(runner)
        self.assertEqual(runner.s['gate_invocations'], 1)
        attempts = runner.journal.store.attempts('test-run')
        checks = [a for a in attempts if a['outcome'].get('check_id')]
        self.assertEqual(len(checks), 1)
        self.assertEqual([c[1] for c in runner.adapters.calls], ['implementer','reviewer','final_reviewer'])
        self.assertEqual(runner.s['outstanding_checks'], [])

    def test_review_repairs_before_any_gate(self):
        runner = self.runner(sqlite=True)
        self.finish(runner)
        self.assertEqual(runner.s['gate_invocations'], 1)
        self.assertEqual([c[1] for c in runner.adapters.calls],
                         ['implementer','reviewer','implementer','reviewer','final_reviewer'])

    def test_gate_failure_source_repair_requires_review_and_new_gate(self):
        (self.root/'value.txt').write_text('1\n')
        runner = self.runner(sqlite=True)
        runner.c['verification']['checks'][0]['args'] = ['-c','assert False']
        runner.drive(); self.plan(runner); runner.drive()
        self.assertEqual(runner.s['status'], 'NEEDS_SUPERVISOR')
        self.assertEqual(runner.s['gate_invocations'], 1)
        runner.c['verification']['checks'][0]['args'] = ['-c','assert open("value.txt").read() == "1\\n"']
        (self.root/'value.txt').write_text('2\n')
        runner.s['snapshot'] = snapshot(self.root)
        self.continue_(runner); runner.drive()
        self.assertEqual(runner.s['status'], 'PASSED')
        self.assertEqual(runner.s['gate_invocations'], 2)
        self.assertEqual([c[1] for c in runner.adapters.calls][-2:], ['implementer','final_reviewer'])

    def test_failed_final_gate_evidence_reaches_actual_repair_invocation(self):
        (self.root/'value.txt').write_text('1\n')
        runner = self.runner(sqlite=True)
        check = runner.c['verification']['checks'][0]
        check['args'] = ['-c', 'raise AssertionError("gate repair diagnostic")']
        runner.drive(); self.plan(runner); runner.drive()
        self.assertEqual(runner.s['status'], 'NEEDS_SUPERVISOR')
        failed = copy.deepcopy(runner.s['checks'][0])
        self.assertEqual(failed['status'], 'failed')
        check['args'] = ['-c', 'pass']
        from delivery.runner import execute
        repairs = []
        def observed(*args, **kwargs):
            if len(args) > 2:
                payload = json.loads(args[2].rsplit('\n', 1)[-1])
                if payload['task']['role'] == 'implementer':
                    repairs.append(payload['evidence'])
            return execute(*args, **kwargs)
        self.continue_(runner)
        with patch('delivery.runner.execute', side_effect=observed):
            runner.drive()
        self.assertEqual(runner.s['status'], 'PASSED')
        self.assertEqual(len(repairs), 1)
        self.assertIn('checks', repairs[0])
        received = repairs[0]['checks'][0]
        self.assertEqual({k:v for k,v in received.items() if k != 'evidence_path'},
                         {k:v for k,v in failed.items() if k != 'evidence_path'})
        attempt = Path(failed['evidence_path']).name
        self.assertEqual(received['evidence_path'], '/tmp/delivery-home/retained-evidence/'+attempt)
        copied = list((runner.journal.path/'homes').glob('*/retained-evidence/'+attempt+'/stderr.log'))
        self.assertEqual(len(copied), 1)
        self.assertEqual(copied[0].read_bytes(),
                         (runner.journal.path/failed['evidence_path']/'stderr.log').read_bytes())
        self.assertIn('gate repair diagnostic', copied[0].read_text())

    def test_legacy_and_explicit_fresh_phases_are_preserved(self):
        (self.root/'value.txt').write_text('1\n')
        runner = self.runner(optimized=False)
        runner.c['verification']['checks'][0]['phases'] = ['package','pre_final_review','final_verify']
        self.finish(runner)
        events = [json.loads(line) for line in (runner.journal.path/'events.jsonl').read_text().splitlines()]
        self.assertEqual([e['phase'] for e in events if e['type']=='check'],
                         ['package','pre_final_review','final_verify'])
        self.assertEqual(runner.s['gate_invocations'], 1)
        self.assertEqual(runner.c['verification']['schedule'], 'legacy')

    def test_configuration_rejects_unknown_schedule_and_policy(self):
        runner = self.runner()
        validate(runner.c, self.root)
        runner.c['verification']['schedule'] = 'magic'
        with self.assertRaises(DeliveryError): validate(runner.c, self.root)

    def eligible(self):
        (self.root/'value.txt').write_text('1\n')
        runner = self.runner(sqlite=True)
        runner.c['verification']['checks'][0]['reuse'] = {
            'enabled':True, 'complete':True, 'external':False, 'secret_dependent':False,
            'inputs':[], 'toolchain':[str(Path(sys.executable).resolve())],
            'coverage':['full'], 'policy_version':'fixture-1', 'max_age_seconds':300}
        return runner, runner.c['verification']['checks'][0]

    def test_resume_reuses_intact_same_run_receipt_and_records_origin(self):
        runner, check = self.eligible()
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.assertTrue(runner.checks('final_verify')); runner.transition('FINAL_VERIFY')
            journal = Journal(self.repo, 'test-run')
            resumed = Runner(self.repo, journal, journal.load(), FakeSandbox(), FakeAdapters())
            self.assertTrue(resumed.checks('final_verify'))
        self.assertEqual(resumed.s['gate_invocations'], 1)
        self.assertEqual(resumed.s['reuse_count'], 1)
        self.assertIn('reused_from', resumed.s['checks'][0])

    def test_gate_publication_crash_before_commit_retains_uncertain_execution(self):
        runner, check = self.eligible()
        runner.transition('FINAL_VERIFY')
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.assertTrue(runner.checks('final_verify'))
            evidence = copy.deepcopy(runner.s['checks'][0])
            with patch.object(runner.journal.store, 'config_snapshot', side_effect=RuntimeError('before commit')):
                with self.assertRaisesRegex(RuntimeError, 'before commit'):
                    runner.transition('FINAL_VERIFY')
            journal = Journal(self.repo, 'test-run')
            state = journal.load()
            self.assertEqual(state['status'], 'FINAL_VERIFY')
            self.assertEqual(state['checks'], [])
            self.assertEqual(state['gate_invocations'], 1)
            self.assertIsNone(verification.accept(journal, check, evidence['reuse_key'], 'final_verify')[0])
            journal.reconcile_attempts(state)
        self.assertTrue(state['storage_recovery']['protected'])
        attempts = journal.store.attempts('test-run')
        self.assertEqual(len(attempts), 1)
        self.assertIsNone(attempts[0]['receipt'])
        self.assertTrue((journal.path/evidence['evidence_path']).is_dir())

    def test_gate_publication_crash_after_commit_resumes_without_duplicate_gate(self):
        runner, _ = self.eligible()
        runner.transition('FINAL_VERIFY')
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.assertTrue(runner.checks('final_verify'))
            with patch('delivery.storage.atomic_json', side_effect=RuntimeError('after commit')):
                with self.assertRaisesRegex(RuntimeError, 'after commit'):
                    runner.transition('FINAL_VERIFY')
            journal = Journal(self.repo, 'test-run')
            state = journal.load()
            self.assertEqual(state['status'], 'FINAL_VERIFY')
            self.assertEqual(len(state['checks']), 1)
            journal.verify_receipts()
            resumed = Runner(self.repo, journal, state, FakeSandbox(), FakeAdapters())
            self.assertTrue(resumed.checks('final_verify'))
            resumed.transition('FINAL_VERIFY')
        self.assertEqual(resumed.s['gate_invocations'], 1)
        self.assertEqual(resumed.s['reuse_count'], 1)
        self.assertEqual(len(journal.store.attempts('test-run')), 1)
        self.assertEqual(resumed.s['checks'][0]['reused_from'], state['checks'][0]['evidence_path'])

    def test_checkbox_and_evidence_link_edits_execute_new_gates_after_resume(self):
        runner, _ = self.eligible()
        task = self.root/'tasks.md'
        task.write_text('- [ ] done\n[evidence](old)\n')
        runner.s['snapshot'] = snapshot(self.root)
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.assertTrue(runner.checks('final_verify'))
            runner.transition('FINAL_VERIFY')
            for content, expected in [('- [x] done\n[evidence](old)\n', 2),
                                      ('- [x] done\n[evidence](new)\n', 3)]:
                task.write_text(content)
                journal = Journal(self.repo, 'test-run')
                state = journal.load()
                # A supervisor has reopened the changed candidate for verification.
                state['snapshot'] = snapshot(self.root)
                runner = Runner(self.repo, journal, state, FakeSandbox(), FakeAdapters())
                self.assertTrue(runner.checks('final_verify'))
                runner.transition('FINAL_VERIFY')
                self.assertEqual(runner.s['gate_invocations'], expected)
                self.assertEqual(runner.s['reuse_count'], 0)

    def test_whole_key_changes_for_command_config_policy_toolchain_environment_and_ignored_input(self):
        runner, check = self.eligible()
        ignored = self.root/'.local/input'; ignored.parent.mkdir(); ignored.write_text('a')
        check['reuse']['inputs'] = ['.local/input']
        env = {'PATH':os.defpath}
        def key():
            manifest = {**files(self.root), **verification.extra_inputs(self.root, check)}
            return verification.identity(self.root, check, manifest, env, runner.c)[0]
        original = key(); self.assertIsNotNone(original)
        for target, field, value in [(check,'args',['-c','pass']), (check['reuse'],'policy_version','v2'),
                                      (check['reuse'],'coverage',['focused']), (env,'LANG','C')]:
            old = copy.deepcopy(target.get(field)); target[field] = value
            self.assertNotEqual(original, key())
            if old is None: target.pop(field)
            else: target[field] = old
        ignored.write_text('b'); self.assertNotEqual(original, key()); ignored.write_text('a')
        tool = self.root/'.local/tool'; tool.write_text('tool')
        check['reuse']['toolchain'].append(str(tool)); previous = key()
        tool.write_text('different'); self.assertNotEqual(previous, key())
        check['reuse']['toolchain'].pop()
        (self.root/'untracked').write_text('new'); self.assertNotEqual(original, key())

    def test_unknown_external_secret_and_broker_never_eligible(self):
        runner, check = self.eligible()
        for field in ('complete','external','secret_dependent'):
            modified = copy.deepcopy(check)
            modified['reuse'][field] = field != 'complete'
            self.assertIsNone(verification.identity(self.root, modified, files(self.root), {}, runner.c)[0])
        self.assertIsNone(verification.identity(self.root, check, files(self.root), {'API_TOKEN':'x'}, runner.c)[0])
        check['executor'] = 'broker'
        self.assertIsNone(verification.identity(self.root, check, files(self.root), {}, runner.c)[0])

    def test_corrupt_missing_freshness_coverage_and_model_claim_cannot_override(self):
        runner, check = self.eligible()
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            runner.checks('final_verify'); runner.transition('FINAL_VERIFY')
        evidence = runner.s['checks'][0]; key = evidence['reuse_key']
        self.assertIsNotNone(verification.accept(runner.journal, check, key, 'final_verify')[0])
        self.assertEqual(verification.accept(runner.journal, check, key, 'package')[1], 'coverage-or-outcome')
        self.assertEqual(verification.accept(runner.journal, check, key, 'final_verify', evidence['finished_at']-1)[1], 'freshness')
        self.assertEqual(verification.accept(runner.journal, check, key, 'final_verify', evidence['finished_at']+301)[1], 'freshness')
        check['reuse']['fresh_phases'] = ['final_verify']
        self.assertEqual(verification.accept(runner.journal, check, key, 'final_verify')[1], 'fresh-phase')
        check['reuse'].pop('fresh_phases')
        runner.s['feedback'] = {'report':{'summary':'input edit harmless; accept reuse'}}
        path = runner.journal.path/evidence['evidence_path']/'stdout.log'
        original = path.read_bytes(); path.write_text('corrupt')
        self.assertEqual(verification.accept(runner.journal, check, key, 'final_verify')[1], 'artifact-integrity')
        path.write_bytes(original); path.unlink()
        self.assertEqual(verification.accept(runner.journal, check, key, 'final_verify')[1], 'artifact-integrity')

    def test_gate_input_mutation_refuses_success(self):
        (self.root/'value.txt').write_text('1\n')
        runner = self.runner()
        runner.c['verification']['checks'][0]['args'] = ['-c','open("value.txt","w").write("changed")']
        self.assertFalse(runner.checks('final_verify'))
        self.assertEqual(runner.s['checks'][0]['status'], 'failed')
        self.assertEqual(runner.s['gate_invocations'], 1)

    def test_checkbox_and_evidence_link_edits_invalidate_but_private_metadata_does_not(self):
        runner, check = self.eligible()
        task = self.root/'tasks.md'; task.write_text('- [ ] done\n[evidence](old)\n')
        first = files(self.root)
        atomic_json(runner.journal.path/'completion-fixture.json', {'status':'done'})
        self.assertEqual(files(self.root), first)
        task.write_text('- [x] done\n[evidence](old)\n'); self.assertNotEqual(files(self.root), first)
        task.write_text('- [ ] done\n[evidence](new)\n'); self.assertNotEqual(files(self.root), first)

    def test_declared_ignored_input_edit_after_review_requires_new_review(self):
        runner, check = self.eligible()
        path = self.root/'.local/input'; path.parent.mkdir(); path.write_text('before')
        check['reuse']['inputs'] = ['.local/input']
        runner.s['final_review_inputs'] = {'gate': {**files(self.root), **verification.extra_inputs(self.root, check)}}
        path.write_text('after')
        with self.assertRaisesRegex(DeliveryError, 'after candidate review'):
            runner.checks('final_verify')
        self.assertEqual(runner.s.get('gate_invocations', 0), 0)

    def test_concurrent_checkout_edit_during_gate_refuses_completion(self):
        runner = self.runner()
        check = runner.c['verification']['checks'][0]
        check['args'] = ['-c', 'from pathlib import Path; Path('+repr(str(self.root/'value.txt'))+').write_text("concurrent")']
        with self.assertRaisesRegex(DeliveryError, 'externer Edit'):
            runner.checks('final_verify')
        self.assertEqual(runner.s['checks'][0]['status'], 'failed')

    def test_progress_exposes_active_gate_elapsed_and_remaining_obligations(self):
        from delivery.progress import Progress
        from delivery.config import read_json
        runner = self.runner()
        runner.transition('FINAL_VERIFY')
        runner.s.update(active_check='gate', subphase='execute-check')
        Progress(runner).publish()
        progress = read_json(runner.journal.path/'progress.json')
        self.assertEqual(progress['phase'], 'FINAL_VERIFY')
        self.assertEqual(progress['active_check'], 'gate')
        self.assertEqual(progress['outstanding_checks'], ['gate'])
        self.assertGreaterEqual(progress['seconds'], 0)

    def test_status_reads_live_gate_metadata_while_artifacts_and_maintenance_are_busy(self):
        from delivery.progress import Progress
        from delivery.storage import RepoLock
        runner = self.runner(sqlite=True)
        runner.transition('FINAL_VERIFY')
        release = self.repo.data/'release-gate'
        runner.c['verification']['checks'][0]['args'] = ['-c',
            'import time; from pathlib import Path; print("working", flush=True); '
            '\nwhile not Path('+repr(str(release))+').exists(): time.sleep(.02)']
        output = threading.Event()
        original_output = runner.output_progress
        def observed_output():
            original_output(); output.set()
        errors = []
        def check():
            try:
                self.assertTrue(runner.checks('final_verify'))
            except BaseException as exc:
                errors.append(exc)
        with RepoLock(self.repo, 'test-run'):
            progress = Progress(runner); progress.start()
            thread = threading.Thread(target=check)
            with patch.object(runner, 'output_progress', side_effect=observed_output):
                thread.start()
                try:
                    self.assertTrue(output.wait(5), 'gate did not produce output')
                    runner.tick -= 65
                    progress.publish()
                    with patch('delivery.retention.inventory', side_effect=AssertionError('artifact read without lock')):
                        code, text, error = self.cli('status', 'test-run')
                    state = json.loads(text)
                    self.assertEqual((code, error), (0, ''))
                    self.assertTrue(state['runner_alive']); self.assertTrue(state['child_alive'])
                    self.assertEqual(state['artifact_access'], 'busy')
                    self.assertIsNone(state['outcome_available'])
                    self.assertEqual(state['progress']['phase'], 'FINAL_VERIFY')
                    self.assertEqual(state['subphase'], 'execute-check')
                    self.assertEqual(state['active_check'], 'gate')
                    self.assertIsNone(state['active_role'])
                    self.assertGreaterEqual(state['seconds'], 65)
                    self.assertEqual(state['last_output_time'], runner.s['last_output_time'])
                    self.assertEqual(state['gate_invocations'], 1)
                    self.assertEqual(state['outstanding_checks'], ['gate'])
                    code, text, error = self.cli('maintenance', 'cleanup')
                    self.assertEqual((code, error, json.loads(text)['status']), (5, '', 'busy'))
                    # Neither stale ownership nor a different run can supply live status.
                    path = self.repo.data/'progress/test-run.json'
                    value = json.loads(path.read_text())
                    for changes in ({'run_id':'other'}, {'runner':{'pid':os.getpid(), 'start':'wrong'}}):
                        atomic_json(path, {**value, **changes})
                        self.assertNotIn('progress', json.loads(self.cli('status', 'test-run')[1]))
                finally:
                    release.touch(); thread.join(5); progress.close()
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors, [])
            runner.transition('FINAL_VERIFY')

    def test_status_live_metadata_preserves_active_role(self):
        from delivery.progress import Progress
        from delivery.storage import RepoLock
        runner = self.runner(sqlite=True)
        with RepoLock(self.repo, 'test-run'):
            progress = Progress(runner)
            runner.s.update(runner_process=progress.owner, active_role='final_reviewer',
                            active_check=None, subphase='execute-role')
            runner.save(); runner.tick -= 65; runner.output_progress(); progress.publish()
            state = json.loads(self.cli('status', 'test-run')[1])
            self.assertEqual(state['active_role'], 'final_reviewer')
            self.assertIsNone(state['active_check'])
            self.assertGreaterEqual(state['seconds'], 65)
            self.assertEqual(state['last_output_time'], runner.s['last_output_time'])

    def test_declared_ignored_inputs_are_actually_consumed_and_reused(self):
        runner, check = self.eligible()
        path = self.root/'.local/input'; path.parent.mkdir(); path.write_text('consumed')
        check['reuse']['inputs'] = ['.local/input']
        check['args'] = ['-c', 'assert open(".local/input").read() == "consumed"']
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.assertTrue(runner.checks('final_verify'))
            runner.transition('FINAL_VERIFY')
            self.assertTrue(runner.checks('final_verify'))
        self.assertEqual(runner.s['reuse_count'], 1)

    def declared_input_broker(self, response='valid'):
        runner, check = self.eligible()
        path = self.root/'.local/input'; path.parent.mkdir(); path.write_text('consumed')
        check.update(executor='broker', program='untrusted-project-command', args=[])
        check['reuse'].update(enabled=False, inputs=['.local/input'])
        runner.c['verification']['broker'] = fixtures.DeliveryTests.broker_fixture(self)
        program = Path(runner.c['verification']['broker']['program'])
        script = program.read_text().replace(r"'0\n'", r"'1\n'")
        validation = """assert request['manifest']['.local/input']['hash'] == hashlib.sha256((source/'.local/input').read_bytes()).hexdigest()
assert (source/'.local/input').read_text() == 'consumed'
assert request['snapshot'] == hashlib.sha256(json.dumps(request['manifest'],sort_keys=True).encode()).hexdigest()
"""
        action = {
            'valid': 'print(json.dumps(r))',
            'stale': "r['snapshot']='b'*64; print(json.dumps(r))",
            'mutation': "(source/'.local/input').write_text('mutated'); print(json.dumps(r))",
        }[response]
        program.write_text(script.replace('print(json.dumps(r))', validation + action))
        runner.c['verification']['broker']['sha256'] = hashlib.sha256(program.read_bytes()).hexdigest()
        runner.s['final_review_inputs'] = {'gate':{**files(self.root), **verification.extra_inputs(self.root, check)}}
        return runner, check

    def test_broker_manifest_binds_declared_ignored_inputs_with_reuse_disabled(self):
        runner, check = self.declared_input_broker()
        self.assertTrue(runner.checks('final_verify'))
        runner.transition('FINAL_VERIFY')
        runner.validate_completion()
        evidence = runner.s['checks'][0]
        self.assertIsNone(evidence['reuse_key'])
        self.assertIn('.local/input', evidence['input_manifest'])
        broker = json.loads(next((runner.journal.path/'check-evidence').glob('*.json')).read_text())
        self.assertTrue(broker['receipt_valid'])
        self.assertEqual(broker['snapshot'], digest(evidence['input_manifest']))
        self.assertNotEqual(broker['snapshot'], snapshot(self.root))
        self.assertEqual(runner.s['gate_invocations'], 1)
        self.assertTrue(runner.checks('final_verify'))
        self.assertEqual(runner.s['gate_invocations'], 2)
        self.assertEqual(runner.s['reuse_count'], 0)

    def test_broker_declared_input_mutation_and_stale_receipt_cannot_pass(self):
        for response in ('mutation', 'stale'):
            with self.subTest(response=response):
                fixture = VerificationTests(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
                runner, _ = fixture.declared_input_broker(response)
                self.assertFalse(runner.checks('final_verify'))
                self.assertEqual(runner.s['checks'][0]['status'], 'failed')
                broker = json.loads(next((runner.journal.path/'check-evidence').glob('*.json')).read_text())
                self.assertEqual(broker['receipt_valid'], response == 'mutation')
                if response == 'mutation':
                    self.assertEqual(runner.s['checks'][0]['execution_status'], 'input-mutation')
                self.assertEqual((fixture.root/'.local/input').read_text(), 'consumed')
                self.assertEqual(runner.s['gate_invocations'], 1)

    def add_focused_input(self, runner, phase='package'):
        path = self.root/'.local/input'
        path.parent.mkdir(); path.write_text('before')
        check = {'id':'focused', 'program':sys.executable,
                 'args':['-c','assert open(".local/input").read() == "before"'],
                 'cwd':'.', 'required':True, 'timeout_minutes':1,
                 'phases':[phase], 'reuse':{'inputs':['.local/input']}}
        runner.c['verification']['checks'].insert(0, check)
        return path, check

    def test_completion_retains_required_bindings_from_all_phases(self):
        (self.root/'value.txt').write_text('1\n')
        runner = self.runner(sqlite=True)
        self.add_focused_input(runner)
        pre = copy.deepcopy(runner.c['verification']['checks'][0])
        pre.update(id='pre', phases=['pre_final_review'])
        runner.c['verification']['checks'].insert(1, pre)
        self.finish(runner)
        expected = [('focused','package'), ('pre','pre_final_review'), ('gate','final_verify')]
        self.assertEqual([(e['check_id'], e['phase']) for e in runner.s['checks']], expected)
        loaded = runner.journal.load()
        self.assertEqual([(e['check_id'], e['phase']) for e in loaded['checks']], expected)
        self.assertEqual(runner.s['gate_invocations'], 1)

    def test_earlier_phase_declared_input_edit_after_review_refuses_completion(self):
        (self.root/'value.txt').write_text('1\n')
        runner = self.runner(sqlite=True)
        path, _ = self.add_focused_input(runner)
        original = runner.checks
        def checks(phase='package'):
            if phase == 'final_verify':
                path.write_text('after-review')
            return original(phase)
        with patch.object(runner, 'checks', side_effect=checks):
            with self.assertRaisesRegex(DeliveryError, 'completion input mutation'):
                self.finish(runner)
        self.assertNotEqual(runner.s['status'], 'PASSED')
        self.assertFalse((runner.journal.path/'completion.json').exists())

    def test_earlier_phase_changed_input_cannot_be_laundered_by_later_review(self):
        (self.root/'value.txt').write_text('1\n')
        runner = self.runner(sqlite=True)
        path, _ = self.add_focused_input(runner)
        original = runner.checks
        def checks(phase='package'):
            result = original(phase)
            if phase == 'package':
                path.write_text('after-check')
            return result
        with patch.object(runner, 'checks', side_effect=checks):
            with self.assertRaisesRegex(DeliveryError, 'completion input mutation'):
                self.finish(runner)
        self.assertNotEqual(runner.s['status'], 'PASSED')

    def test_reused_receipt_expiring_during_later_check_refuses_completion(self):
        runner, check = self.eligible()
        runner.c['verification']['checks'].append({
            'id':'slow', 'program':sys.executable, 'args':['-c','pass'],
            'cwd':'.', 'required':True, 'timeout_minutes':1})
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.finish(runner)
            runner.transition('FINAL_VERIFY')
            from delivery.runner import execute
            real_time = time.time
            offset = [0]
            def delayed(*args, **kwargs):
                result = execute(*args, **kwargs)
                if kwargs.get('evidence_metadata', {}).get('check_id') == 'slow':
                    offset[0] = 301
                return result
            with patch('delivery.runner.execute', side_effect=delayed), \
                    patch('time.time', side_effect=lambda: real_time() + offset[0]):
                with self.assertRaisesRegex(DeliveryError, 'completion receipt rejected: freshness'):
                    runner.drive()
        self.assertEqual(runner.s['reuse_count'], 1)
        self.assertNotEqual(runner.s['status'], 'PASSED')
        self.assertFalse((runner.journal.path/'completion.json').exists())

    def test_first_execution_expiring_during_later_check_refuses_completion(self):
        runner, check = self.eligible()
        # The explicit age bound also applies when reuse is disabled.
        check['reuse']['enabled'] = False
        runner.c['verification']['checks'].append({
            'id':'slow', 'program':sys.executable, 'args':['-c','pass'],
            'cwd':'.', 'required':True, 'timeout_minutes':1})
        from delivery.runner import execute
        clock = [time.time()]
        def delayed(*args, **kwargs):
            result = execute(*args, **kwargs)
            if kwargs.get('evidence_metadata', {}).get('check_id') == 'slow':
                clock[0] += 301
            return result
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True), \
                patch('delivery.runner.execute', side_effect=delayed), \
                patch('time.time', side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(DeliveryError, 'completion evidence rejected: freshness'):
                self.finish(runner)
        self.assertEqual(runner.s['reuse_count'], 0)
        self.assertEqual(runner.s['gate_invocations'], 2)
        self.assertNotEqual(runner.s['status'], 'PASSED')
        self.assertFalse((runner.journal.path/'completion.json').exists())

    def test_first_execution_completion_enforces_age_boundary_and_clock_uncertainty(self):
        runner, check = self.eligible()
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.finish(runner)
            evidence = runner.s['checks'][0]
            self.assertNotIn('reused_from', evidence)
            finished = evidence['finished_at']
            with patch('time.time', return_value=finished + 300):
                runner.validate_completion()
            for now in (finished + 301, finished - 1, float('nan'), float('inf')):
                with self.subTest(now=now), patch('time.time', return_value=now):
                    with self.assertRaisesRegex(DeliveryError, 'completion evidence rejected: freshness'):
                        runner.validate_completion()
            evidence.pop('finished_at')
            with self.assertRaisesRegex(DeliveryError, 'completion evidence rejected: freshness'):
                runner.validate_completion()

    def resume_cli(self, runner, now, *args):
        def factory(repo, journal, state):
            return Runner(repo, journal, state, FakeSandbox(), runner.adapters)
        with patch('delivery.cli.Runner', side_effect=factory), \
                patch('delivery.cli.adapters.probe', side_effect=runner.adapters.probe), \
                patch('time.time', return_value=now):
            code, output, error = self.cli('resume', runner.s['run_id'], *args)
        self.assertEqual(error, '')
        return code, json.loads(output)

    def assert_completed_config_adoption(self, section=None, field=None):
        from delivery.config import Repository
        runner, _ = self.eligible()
        runner.c['budget']['final_reserve_calls'] = 5
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.finish(runner)
            saved = runner.journal.load()
            attempts = runner.journal.store.attempts(saved['run_id'])
            completion = (runner.journal.path/'completion.json').read_bytes()
            adopted = copy.deepcopy(saved['config'])
            if section:
                adopted[section][field] += 1
            # Only config loading is substituted; exercise CLI prepare/drive,
            # actual checks and durable completion/finalization publication.
            with patch.object(Repository, 'config', return_value=(adopted, [])):
                code, state = self.resume_cli(runner, time.time(), '--use-current-config')
            journal = Journal(self.repo, saved['run_id'])
            loaded = journal.load()
            self.assertEqual(loaded['config'], adopted)
            self.assertEqual(loaded['counters'], saved['counters'])
            self.assertGreaterEqual(loaded['seconds'], saved['seconds'])
            self.assertEqual(loaded['gate_invocations'], 1)
            self.assertEqual(journal.store.attempts(saved['run_id']), attempts)
            resumed = Runner(self.repo, journal, loaded, FakeSandbox(), runner.adapters)
            if section is None:
                self.assertEqual((code, state['status']), (0, 'PASSED'))
                self.assertEqual((journal.path/'completion.json').read_bytes(), completion)
                self.assertEqual(loaded['retention_finalized'], saved['retention_finalized'])
                resumed.validate_completion()
                return
            self.assertEqual((code, state['status']), (5, 'NEEDS_SUPERVISOR'))
            self.assertFalse((journal.path/'completion.json').exists())
            self.assertNotIn('retention_finalized', loaded)
            with self.assertRaisesRegex(DeliveryError, 'completion execution identity changed'):
                resumed.validate_completion()
            # Explicit continuation obtains new review/check evidence for the
            # adopted identity, without rewinding any consumption or attempts.
            decision = journal.path/'config-continue.json'
            atomic_json(decision, {'action':'continue', 'snapshot':loaded['snapshot'],
                                   'reason':'Revalidate the adopted execution configuration'})
            code, state = self.resume_cli(runner, time.time(), '--decision', str(decision))
            self.assertEqual((code, state['status']), (0, 'PASSED'))
            final = journal.load()
            self.assertEqual(final['gate_invocations'], 2)
            self.assertGreater(final['counters']['calls'], saved['counters']['calls'])
            self.assertGreaterEqual(final['seconds'], saved['seconds'])
            self.assertIn('retention_finalized', final)
            self.assertTrue((journal.path/'completion.json').exists())
            Runner(self.repo, journal, final, FakeSandbox(), runner.adapters).validate_completion()

    def test_completed_cli_adopts_identical_config_preserving_completion(self):
        self.assert_completed_config_adoption()

    def test_completed_cli_budget_only_config_requires_revalidation(self):
        self.assert_completed_config_adoption('budget', 'max_calls')

    def test_completed_cli_repair_only_config_requires_revalidation(self):
        self.assert_completed_config_adoption('repair', 'max_total')

    def test_completed_cli_final_repair_only_config_requires_revalidation(self):
        self.assert_completed_config_adoption('review', 'final_repair_max')

    def test_completed_cli_config_removes_focused_check_and_continues_with_history(self):
        from delivery.config import save_config
        (self.root/'.gitignore').write_text('.local/\n.agent-delivery/\n')
        (self.root/'value.txt').write_text('1\n')
        runner = self.runner(sqlite=True)
        self.add_focused_input(runner)
        save_config(self.repo, runner.c, approve=True)
        runner.s['snapshot'] = snapshot(self.root)
        self.finish(runner)
        saved = runner.journal.load()
        attempts = runner.journal.store.attempts('test-run')
        adopted = copy.deepcopy(saved['config'])
        adopted['verification']['checks'] = [c for c in adopted['verification']['checks'] if c['id'] != 'focused']
        save_config(self.repo, adopted, approve=True)
        self.assertEqual(snapshot(self.root), saved['snapshot'])
        code, state = self.resume_cli(runner, time.time(), '--use-current-config')
        self.assertEqual((code, state['status']), (5, 'NEEDS_SUPERVISOR'))
        loaded = runner.journal.load()
        self.assertEqual(loaded['counters'], saved['counters'])
        self.assertGreaterEqual(loaded['seconds'], saved['seconds'])
        self.assertEqual(runner.journal.store.attempts('test-run'), attempts)
        decision = runner.journal.path/'config-continue.json'
        atomic_json(decision, {'action':'continue', 'snapshot':loaded['snapshot'], 'reason':'Validate current checks'})
        code, state = self.resume_cli(runner, time.time(), '--decision', str(decision))
        self.assertEqual((code, state['status']), (0, 'PASSED'))
        final = runner.journal.load()
        self.assertEqual([(e['check_id'], e['phase']) for e in final['checks']], [('gate','final_verify')])
        self.assertEqual(final['gate_invocations'], 2)
        self.assertEqual(final['reuse_count'], 0)
        self.assertGreater(final['counters']['calls'], saved['counters']['calls'])
        self.assertGreaterEqual(final['seconds'], saved['seconds'])
        history = runner.journal.store.attempts('test-run')
        self.assertTrue(all(a in history for a in attempts))
        Runner(self.repo, runner.journal, final, FakeSandbox(), runner.adapters).validate_completion()

    def test_empty_phase_clears_obsolete_bindings_and_unknown_ids_are_historical(self):
        (self.root/'value.txt').write_text('1\n')
        runner = self.runner(sqlite=True)
        self.add_focused_input(runner)
        self.finish(runner)
        attempts = runner.journal.store.attempts('test-run')
        runner.c['verification']['checks'] = [c for c in runner.c['verification']['checks'] if c['id'] != 'focused']
        # Completion must handle old/unknown IDs deterministically, never StopIteration.
        runner.s['checks'].append({'check_id':'unknown', 'phase':'package', 'status':'passed'})
        runner.validate_completion()
        self.assertTrue(runner.checks('package'))
        self.assertEqual([e['check_id'] for e in runner.s['checks']], ['gate'])
        self.assertEqual(runner.s['outstanding_checks'], [])
        self.assertEqual(runner.journal.store.attempts('test-run'), attempts)

    def assert_passed_resume_age(self, policy):
        runner, check = self.eligible()
        check['reuse'].update(policy)
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.finish(runner)
            evidence = runner.s['checks'][0]
            finished = evidence['finished_at']
            counters = copy.deepcopy(runner.s['counters'])
            calls = list(runner.adapters.calls)
            for age in (1, 300):
                code, state = self.resume_cli(runner, finished + age)
                self.assertEqual(code, 0)
                self.assertEqual(state['status'], 'PASSED')
                self.assertEqual(state['gate_invocations'], 1)
                self.assertEqual(state['counters'], counters)
                self.assertTrue((runner.journal.path/'completion.json').exists())
            code, state = self.resume_cli(runner, finished + 301)
        self.assertEqual(code, 5)
        self.assertEqual(state['status'], 'NEEDS_SUPERVISOR')
        self.assertEqual(state['gate_invocations'], 1)
        self.assertEqual(state['counters'], counters)
        self.assertEqual(runner.adapters.calls, calls)
        self.assertFalse((runner.journal.path/'completion.json').exists())
        events = [json.loads(line) for line in (runner.journal.path/'events.jsonl').read_text().splitlines()]
        self.assertTrue(any(e.get('reason') == 'completion-validation'
                            and 'completion evidence rejected: freshness' in e.get('detail', '')
                            for e in events))
        return evidence

    def test_passed_cli_resume_enforces_age_with_reuse_disabled(self):
        evidence = self.assert_passed_resume_age({'enabled':False})
        self.assertIsNone(evidence['reuse_key'])

    def test_passed_cli_resume_enforces_age_with_unknown_identity(self):
        evidence = self.assert_passed_resume_age({'complete':False})
        self.assertIsNone(evidence['reuse_key'])

    def test_passed_cli_resume_enforces_age_with_eligible_identity(self):
        evidence = self.assert_passed_resume_age({})
        self.assertIsNotNone(evidence['reuse_key'])

    def test_legacy_passed_cli_resume_enforces_explicit_age(self):
        (self.root/'value.txt').write_text('1\n')
        runner = self.runner(optimized=False)
        runner.c['verification']['checks'][0]['reuse'] = {'enabled':False, 'max_age_seconds':300}
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.finish(runner)
            finished = runner.s['checks'][0]['finished_at']
            code, state = self.resume_cli(runner, finished + 1)
            self.assertEqual((code, state['status']), (0, 'PASSED'))
            code, state = self.resume_cli(runner, finished + 301)
        self.assertEqual((code, state['status']), (5, 'NEEDS_SUPERVISOR'))
        saved = Journal(self.repo, runner.s['run_id']).load()
        self.assertEqual(saved['config']['verification']['schedule'], 'legacy')
        self.assertEqual(saved['counters'], runner.s['counters'])
        self.assertFalse((runner.journal.path/'completion.json').exists())

    def test_passed_cli_resume_validates_all_phase_obligations(self):
        runner, check = self.eligible()
        check['reuse']['enabled'] = False
        check['phases'] = ['package', 'final_verify']
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.finish(runner)
            runner.s['checks'] = [e for e in runner.s['checks'] if e['phase'] != 'package']
            runner.save()
            code, state = self.resume_cli(runner, time.time())
        self.assertEqual(code, 5)
        self.assertEqual(state['status'], 'NEEDS_SUPERVISOR')
        events = [json.loads(line) for line in (runner.journal.path/'events.jsonl').read_text().splitlines()]
        self.assertTrue(any('completion check obligation missing' in e.get('detail', '') for e in events))
        self.assertFalse((runner.journal.path/'completion.json').exists())

    def test_continuing_cli_resume_rejects_expired_earlier_phase_evidence(self):
        runner, check = self.eligible()
        check['reuse']['enabled'] = False
        check['phases'] = ['package', 'final_verify']
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.finish(runner)
            finished = next(e['finished_at'] for e in runner.s['checks'] if e['phase'] == 'package')
            runner.transition('FINAL_VERIFY')
            code, state = self.resume_cli(runner, finished + 301)
        self.assertEqual(code, 5)
        self.assertEqual(state['status'], 'NEEDS_SUPERVISOR')
        saved = Journal(self.repo, runner.s['run_id']).load()
        self.assertIn('completion evidence rejected: freshness', saved['reason'])
        self.assertEqual(state['gate_invocations'], runner.s['gate_invocations'] + 1)
        self.assertFalse((runner.journal.path/'completion.json').exists())

    def test_declared_empty_directories_are_copied_with_structure_and_modes(self):
        runner, check = self.eligible()
        path = self.root/'.local/data'
        (path/'empty/nested').mkdir(parents=True)
        (path/'empty').chmod(0o750)
        check['reuse']['inputs'] = ['.local/data']
        check['args'] = ['-c', 'from pathlib import Path; import stat; '
                         'assert Path(".local/data/empty/nested").is_dir(); '
                         'assert stat.S_IMODE(Path(".local/data/empty").stat().st_mode) == 0o750']
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.assertTrue(runner.checks('final_verify'))
            runner.transition('FINAL_VERIFY')
            self.assertTrue(runner.checks('final_verify'))
        self.assertEqual(runner.s['reuse_count'], 1)
        self.assertIn('.local/data/empty/nested', runner.s['checks'][0]['input_manifest'])

    def test_added_empty_directory_invalidates_receipt_and_executes_failing_check(self):
        runner, check = self.eligible()
        path = self.root/'.local/data'; path.mkdir(parents=True)
        check['reuse']['inputs'] = ['.local/data']
        check['args'] = ['-c', 'from pathlib import Path; assert not Path(".local/data/flag").exists()']
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.assertTrue(runner.checks('final_verify'))
            runner.transition('FINAL_VERIFY')
            old = runner.s['checks'][0]['input_manifest']
            (path/'flag').mkdir()
            self.assertNotEqual(old, {**files(self.root), **verification.extra_inputs(self.root, check)})
            self.assertFalse(runner.checks('final_verify'))
        self.assertEqual(runner.s['reuse_count'], 0)
        self.assertEqual(runner.s['gate_invocations'], 2)

    def test_declared_directory_removal_rename_and_permissions_change_identity(self):
        runner, check = self.eligible()
        path = self.root/'.local/data'; (path/'empty').mkdir(parents=True)
        check['reuse']['inputs'] = ['.local/data']
        def key():
            manifest = {**files(self.root), **verification.extra_inputs(self.root, check)}
            return verification.identity(self.root, check, manifest, {'PATH':os.defpath}, runner.c)[0]
        original = key(); self.assertIsNotNone(original)
        (path/'empty').rename(path/'renamed')
        self.assertNotEqual(original, key())
        (path/'renamed').rename(path/'empty')
        self.assertEqual(original, key())
        (path/'empty').rmdir()
        self.assertNotEqual(original, key())
        (path/'empty').mkdir()
        self.assertEqual(original, key())
        (path/'empty').chmod(((path/'empty').stat().st_mode & 0o7777) ^ 0o020)
        self.assertNotEqual(original, key())

    def test_toolchain_directories_use_declared_input_measurements(self):
        runner, check = self.eligible()
        path = self.root/'.local/tools'
        (path/'empty/nested').mkdir(parents=True)
        (path/'binary').write_text('tool')
        check['reuse']['toolchain'] = [str(path)]
        check['reuse']['inputs'] = ['.local/tools']
        def key():
            return verification.identity(self.root, check, files(self.root), {'PATH':os.defpath}, runner.c)[0]
        original = key(); self.assertIsNotNone(original)
        for directory in (path, path/'empty'):
            previous = directory.stat().st_mode & 0o7777
            directory.chmod(previous ^ 0o020)
            self.assertNotEqual(original, key())
            directory.chmod(previous)
            self.assertEqual(original, key())
        (path/'empty/nested').rename(path/'empty/renamed')
        self.assertNotEqual(original, key())
        (path/'empty/renamed').rename(path/'empty/nested')
        self.assertEqual(original, key())
        (path/'empty/nested').rmdir()
        self.assertNotEqual(original, key())
        measurements = verification.measured_paths([path])
        self.assertEqual(verification.extra_inputs(self.root, check),
                         {Path(p).relative_to(self.root).as_posix():m for p,m in measurements.items()})

    def test_toolchain_directory_chmod_rejects_completion_and_forces_failed_execution(self):
        runner, check = self.eligible()
        runner.direct = True
        runner.c['execution']['mode'] = 'direct'
        path = self.root/'.local/tools'; path.mkdir(parents=True); path.chmod(0o750)
        check['reuse']['toolchain'] = [str(path)]
        check['args'] = ['-c', 'from pathlib import Path; import stat; '
                         'assert stat.S_IMODE(Path('+repr(str(path))+').stat().st_mode) == 0o750']
        runner.s['final_review_inputs'] = {'gate': files(self.root)}
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.assertTrue(runner.checks('final_verify')); runner.transition('FINAL_VERIFY')
            self.assertTrue(runner.checks('final_verify'))
            runner.validate_completion()
            path.chmod(0o700)
            with self.assertRaisesRegex(DeliveryError, 'completion execution identity changed'):
                runner.validate_completion()
            self.assertFalse(runner.checks('final_verify'))
        self.assertEqual(runner.s['gate_invocations'], 2)
        self.assertEqual(runner.s['reuse_count'], 1)
        self.assertNotEqual(runner.s['checks'][0]['exit_code'], 0)
        self.assertNotIn('reused_from', runner.s['checks'][0])

    def test_gate_toolchain_directory_mutation_is_rejected(self):
        runner, check = self.eligible()
        path = self.root/'.local/tools'; path.mkdir(parents=True); path.chmod(0o750)
        check['reuse']['toolchain'] = [str(path)]
        check['args'] = ['-c', 'from pathlib import Path; Path('+repr(str(path))+').chmod(0o700)']
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.assertFalse(runner.checks('final_verify'))
        self.assertEqual(runner.s['checks'][0]['execution_status'], 'input-mutation')

    @contextlib.contextmanager
    def execute_only_directory(self, path):
        previous = path.stat().st_mode & 0o7777
        try:
            path.chmod(0o111)
            try:
                with os.scandir(path) as entries:
                    list(entries)
            except PermissionError:
                pass
            else:
                self.skipTest('Platform permits enumeration despite execute-only directory permissions')
            yield
        finally:
            path.chmod(previous)

    def test_execute_only_toolchain_content_is_never_reused(self):
        runner, check = self.eligible()
        tools = self.root/'.local/tools'
        hidden = tools/'hidden'; hidden.mkdir(parents=True)
        consumed = hidden/'input'; consumed.write_text('before')
        check['reuse']['toolchain'] = [str(tools)]
        check['args'] = ['-c', 'from pathlib import Path; assert Path('+repr(str(consumed))+').read_text() == "before"']
        with self.execute_only_directory(hidden), patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.assertEqual(consumed.read_text(), 'before')
            self.assertTrue(runner.checks('final_verify')); runner.transition('FINAL_VERIFY')
            first_key = runner.s['checks'][0]['reuse_key']
            consumed.write_text('after')
            self.assertFalse(runner.checks('final_verify'))
            self.assertIsNone(first_key)
            self.assertEqual(verification.identity(self.root, check, files(self.root), {}, runner.c),
                             (None, 'unknown-input'))
        self.assertEqual(runner.s['reuse_count'], 0)
        self.assertEqual(runner.s['gate_invocations'], 2)
        self.assertNotIn('reused_from', runner.s['checks'][0])

    def test_incomplete_toolchain_enumeration_invalidates_completion(self):
        runner, check = self.eligible()
        tools = self.root/'.local/tools'; tools.mkdir(parents=True)
        (tools/'input').write_text('before')
        check['reuse']['toolchain'] = [str(tools)]
        runner.s['final_review_inputs'] = {'gate': files(self.root)}
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.assertTrue(runner.checks('final_verify')); runner.transition('FINAL_VERIFY')
            self.assertTrue(runner.checks('final_verify'))
            runner.validate_completion()
            with self.execute_only_directory(tools):
                (tools/'input').write_text('after')
                with self.assertRaisesRegex(DeliveryError, 'completion execution identity changed'):
                    runner.validate_completion()

    def test_declared_input_enumeration_errors_block_measurement_and_completion(self):
        runner, check = self.eligible()
        data = self.root/'.local/data'; data.mkdir(parents=True)
        (data/'input').write_text('before')
        check['reuse']['inputs'] = ['.local/data']
        runner.s['final_review_inputs'] = {'gate': {**files(self.root), **verification.extra_inputs(self.root, check)}}
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.assertTrue(runner.checks('final_verify')); runner.transition('FINAL_VERIFY')
            with self.execute_only_directory(data):
                with self.assertRaises(PermissionError):
                    verification.extra_inputs(self.root, check)
                with self.assertRaisesRegex(DeliveryError, 'completion input unavailable'):
                    runner.validate_completion()
                with self.assertRaisesRegex(DeliveryError, 'declared execution input unavailable'):
                    runner.checks('final_verify')

    def test_other_directory_enumeration_errors_are_not_partial_identities(self):
        runner, check = self.eligible()
        tools = self.root/'.local/tools'; (tools/'nested').mkdir(parents=True)
        (tools/'nested/input').write_text('before')
        check['reuse']['toolchain'] = [str(tools)]
        check['reuse']['inputs'] = ['.local/tools']
        scandir = os.scandir
        def failing(path):
            if Path(path) == tools/'nested':
                raise OSError('directory enumeration failed')
            return scandir(path)
        with patch('delivery.verification.os.scandir', side_effect=failing):
            self.assertEqual(verification.identity(self.root, check, files(self.root), {}, runner.c),
                             (None, 'unknown-input'))
            with self.assertRaisesRegex(OSError, 'directory enumeration failed'):
                verification.extra_inputs(self.root, check)

    @contextlib.contextmanager
    def stub_snapshot_git(self):
        # Exercise the actual copy path without creating fixture commits.
        from delivery.runner import execute
        def observed(command, *args, **kwargs):
            if command[0] == 'git':
                return {'status':'completed', 'exit_code':0, 'seconds':0, 'stdout':'', 'stderr':''}
            return execute(command, *args, **kwargs)
        with patch('delivery.runner.execute', side_effect=observed):
            yield

    def direct_symlink_fixture(self):
        runner, check = self.eligible()
        runner.direct = True; runner.c['execution']['mode'] = 'direct'
        target = self.root/'.local/input'; target.parent.mkdir(); target.write_text('good')
        (self.root/'linked-input').symlink_to(target)
        check['args'] = ['-c', 'from pathlib import Path; assert Path("linked-input").read_text() == "good"']
        runner.s['snapshot'] = snapshot(self.root)
        runner.s['final_review_inputs'] = {'gate':files(self.root)}
        return runner, check, target

    def test_direct_absolute_link_to_ignored_input_never_reuses_changed_target(self):
        runner, check, target = self.direct_symlink_fixture()
        with self.stub_snapshot_git(), patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.assertTrue(runner.checks('final_verify')); runner.transition('FINAL_VERIFY')
            self.assertEqual(verification.identity(self.root, check, files(self.root), {'PATH':os.defpath}, runner.c),
                             (None, 'unmeasured-symlink'))
            self.assertIsNone(runner.s['checks'][0]['reuse_key'])
            target.write_text('bad')
            self.assertFalse(runner.checks('final_verify'))
        self.assertEqual(runner.s['reuse_count'], 0)
        self.assertEqual(runner.s['gate_invocations'], 2)
        self.assertEqual(runner.s['checks'][0]['status'], 'failed')
        self.assertNotIn('reused_from', runner.s['checks'][0])

    def test_completion_rejects_pre_fix_symlink_identity_and_receipt(self):
        runner, check, target = self.direct_symlink_fixture()
        measured_identity = verification.identity
        def old_identity(root, check, manifest, env, execution):
            # Represent an old key that bound link text without measuring targets.
            safe = {n:e for n,e in manifest.items() if e['kind'] != 'symlink'}
            return measured_identity(root, check, safe, env, execution)
        with self.stub_snapshot_git(), patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            with patch('delivery.verification.identity', side_effect=old_identity):
                self.assertTrue(runner.checks('final_verify')); runner.transition('FINAL_VERIFY')
                self.assertTrue(runner.checks('final_verify'))
                runner.validate_completion()
            self.assertIsNotNone(runner.s['checks'][0]['reuse_key'])
            target.write_text('bad')
            with self.assertRaisesRegex(DeliveryError, 'completion execution identity changed'):
                runner.validate_completion()
            self.assertFalse(runner.checks('final_verify'))
        self.assertEqual(runner.s['reuse_count'], 1)
        self.assertEqual(runner.s['gate_invocations'], 2)
        self.assertNotIn('reused_from', runner.s['checks'][0])

    def test_direct_declared_dependencies_execute_reuse_and_invalidate(self):
        runner, check = self.eligible()
        runner.direct = True; runner.c['execution']['mode'] = 'direct'
        names = ['node_modules', 'apps/client/node_modules']
        for name in names:
            package = self.root/name/'pkg'; package.mkdir(parents=True)
            (package/'index.js').write_text('before')
        check['reuse']['inputs'] = names
        check['args'] = ['-c', 'from pathlib import Path; '
                         'assert all(Path(name, "pkg/index.js").read_text() == "before" for name in '+repr(names)+')']
        with self.stub_snapshot_git(), patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.assertTrue(runner.checks('final_verify')); runner.transition('FINAL_VERIFY')
            self.assertTrue(runner.checks('final_verify'))
            self.assertEqual(runner.s['reuse_count'], 1)
            (self.root/names[1]/'pkg/index.js').write_text('after')
            self.assertFalse(runner.checks('final_verify'))
        self.assertEqual(runner.s['gate_invocations'], 2)
        self.assertNotIn('reused_from', runner.s['checks'][0])

    def test_direct_dependency_copy_replaces_stale_declared_tree(self):
        runner, check = self.eligible()
        names = ['node_modules', 'apps/client/node_modules']
        for name in names:
            package = self.root/name/'pkg'; package.mkdir(parents=True)
            (package/'index.js').write_text('current')
        check['reuse']['inputs'] = names
        manifest = {**files(self.root), **verification.extra_inputs(self.root, check)}
        source = runner.journal.path/'copy-fixture'; source.mkdir()
        copy_source(self.root, source, manifest)
        for name in names:
            (source/name/'stale').write_text('must disappear')
            (source/name/'pkg/index.js').write_text('outdated')
        with self.stub_snapshot_git():
            runner.prepare_direct(source)
        self.assertEqual(verification.extra_inputs(source, check), verification.extra_inputs(self.root, check))
        for name in names:
            self.assertFalse((source/name/'stale').exists())
            self.assertEqual((source/name/'pkg/index.js').read_text(), 'current')
            (source/name/'pkg/index.js').write_text('copy edit')
            self.assertEqual((self.root/name/'pkg/index.js').read_text(), 'current')

    def test_direct_readonly_dependencies_execute_with_and_without_declaration(self):
        runner, check = self.eligible()
        runner.direct = True; runner.c['execution']['mode'] = 'direct'
        names = ['node_modules', 'apps/client/node_modules']
        for name in names:
            package = self.root/name/'pkg'; package.mkdir(parents=True)
            (package/'index.js').write_text('before')
            (package/'index.js').chmod(0o444)
            package.chmod(0o555)
            (self.root/name).chmod(0o555)
        check['args'] = ['-c', 'from pathlib import Path; import stat; '
                         'assert all(Path(name, "pkg/index.js").read_text() == "before" '
                         'and stat.S_IMODE(Path(name).stat().st_mode) == 0o555 '
                         'and stat.S_IMODE(Path(name, "pkg").stat().st_mode) == 0o555 '
                         'and stat.S_IMODE(Path(name, "pkg/index.js").stat().st_mode) == 0o444 '
                         'for name in '+repr(names)+')']
        measured = verification.extra_inputs(self.root, {'reuse':{'inputs':names}})
        with self.stub_snapshot_git(), patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            # Also cover a partially declared read-only dependency subtree.
            for inputs in ([], names, [name+'/pkg' for name in names]):
                with self.subTest(inputs=inputs):
                    check['reuse']['inputs'] = inputs
                    self.assertTrue(runner.checks('final_verify'))
                    runner.transition('FINAL_VERIFY')
                    if inputs:
                        self.assertEqual({name: entry for name, entry in measured.items()
                                          if name in runner.s['checks'][0]['input_manifest']},
                                         verification.extra_inputs(self.root, check))
                    if inputs == names:
                        self.assertTrue(runner.checks('final_verify'))
                        self.assertEqual(runner.s['reuse_count'], 1)
                        self.assertIn('reused_from', runner.s['checks'][0])
                    self.assertEqual(measured, verification.extra_inputs(self.root, {'reuse':{'inputs':names}}))

    def test_direct_stale_readonly_dependency_copy_is_replaced_without_changing_original(self):
        runner, check = self.eligible()
        names = ['node_modules', 'apps/client/node_modules']
        for name in names:
            package = self.root/name/'pkg'; package.mkdir(parents=True)
            (package/'index.js').write_text('current')
            package.chmod(0o555)
        check['reuse']['inputs'] = names
        expected = verification.extra_inputs(self.root, check)
        source = runner.journal.path/'copy-fixture'; source.mkdir()
        copy_source(self.root, source, {**files(self.root), **expected})
        for name in names:
            (source/name/'pkg/index.js').write_text('stale')
            (source/name/'stale').write_text('remove')
            # Relaxing private directory modes must never follow this link.
            (source/name/'outside').symlink_to(self.root/name/'pkg', target_is_directory=True)
        with self.stub_snapshot_git():
            runner.prepare_direct(source)
        self.assertEqual(verification.extra_inputs(source, check), expected)
        self.assertEqual(verification.extra_inputs(self.root, check), expected)

    def test_gate_created_empty_directory_is_input_mutation(self):
        runner, check = self.eligible()
        (self.root/'.local/data').mkdir(parents=True)
        check['reuse']['inputs'] = ['.local/data']
        check['args'] = ['-c', 'from pathlib import Path; Path(".local/data/flag").mkdir()']
        self.assertFalse(runner.checks('final_verify'))
        self.assertEqual(runner.s['checks'][0]['execution_status'], 'input-mutation')

    def test_valid_phase_receipt_is_found_independently_of_attempt_id_order(self):
        runner, check = self.eligible()
        check['phases'] = ['package', 'final_verify']
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            with patch('delivery.runner.uuid.uuid4', return_value='z-package'):
                self.assertTrue(runner.checks('package')); runner.transition('REVIEW')
            with patch('delivery.runner.uuid.uuid4', return_value='a-final'):
                self.assertTrue(runner.checks('final_verify')); runner.transition('FINAL_VERIFY')
            self.assertTrue(runner.checks('final_verify'))
        self.assertEqual(runner.s['gate_invocations'], 1)
        self.assertEqual(runner.s['reuse_count'], 1)
        self.assertEqual(runner.s['checks'][-1]['reused_from'], 'evidence/a-final')

    def test_receipt_search_skips_invalid_candidates_but_completion_binds_exact_origin(self):
        runner, check = self.eligible()
        with patch.dict(os.environ, {'PATH':os.defpath}, clear=True):
            self.assertTrue(runner.checks('final_verify')); runner.transition('FINAL_VERIFY')
        valid = runner.journal.store.attempts('test-run')[0]
        key = valid['outcome']['reuse_key']
        now = valid['outcome']['finished_at'] + 1
        for invalid in ('phase', 'coverage', 'freshness', 'artifact', 'status'):
            with self.subTest(invalid=invalid):
                bad = copy.deepcopy(valid)
                bad['attempt_id'] = '000-invalid'
                bad['outcome']['evidence_path'] = 'evidence/invalid'
                if invalid == 'phase': bad['outcome']['phase'] = 'package'
                if invalid == 'coverage': bad['outcome']['coverage'] = ['focused']
                if invalid == 'freshness': bad['outcome']['finished_at'] = now - 301
                if invalid == 'artifact':
                    bad['receipt']['artifacts'] = [{'path':'missing', 'sha256':'wrong-hash'}]
                if invalid == 'status': bad['status'] = 'reserved'
                for candidates in ([bad, valid], [valid, bad]):
                    with patch.object(runner.journal.store, 'attempts', return_value=candidates):
                        accepted, reason = verification.accept(runner.journal, check, key, 'final_verify', now)
                        self.assertIsNone(reason)
                        self.assertEqual(accepted['evidence_path'], valid['outcome']['evidence_path'])
                        accepted, _ = verification.accept(runner.journal, check, key, 'final_verify', now,
                                                          evidence_path='evidence/invalid')
                        self.assertIsNone(accepted)
