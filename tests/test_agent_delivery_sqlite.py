"""Focused new-run backend, crash boundaries and legacy authority regressions."""
import copy
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'template/.agents/skills/delegate-change/scripts'))
from delivery.config import DeliveryError, atomic_json
from delivery.storage import Journal
from delivery.evidence import Evidence, verify_artifacts
from delivery.sqlite_store import SQLiteStore


class SQLiteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = SimpleNamespace(data=Path(self.temp.name)/'agent-delivery')
        self.state = {'run_id':'new', 'state_version':2, 'status':'CHECK', 'config':{'schedule':'old'},
                      'counters':{'calls':0}, 'seconds':0, 'known_cost':0, 'unknown_cost_calls':0, 'checks':[]}
        self.journal = Journal.create(self.repo, self.state)

    def evidence(self, attempt='attempt'):
        relative = 'evidence/'+attempt
        capture = Evidence(self.journal.path/relative)
        capture.append('stdout', b'observed execution\n')
        capture.finish('completed', 0, 1)
        return relative

    def reserve(self):
        self.state['counters']['calls'] += 1
        self.state['unknown_cost_calls'] += 1
        self.journal.reserve_attempt(self.state, 'attempt', 30, 'worker')

    def test_private_schema_and_durability(self):
        self.assertEqual(self.journal.store.path.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.journal.store.path.is_relative_to(self.journal.path))
        with self.journal.store.connection() as db:
            self.assertEqual(db.execute('PRAGMA foreign_keys').fetchone()[0], 1)
            self.assertEqual(db.execute('PRAGMA synchronous').fetchone()[0], 2)
            self.assertEqual(db.execute('PRAGMA journal_mode').fetchone()[0], 'delete')
            self.assertIn('deletion_intents', {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")})

    def test_state_compare_and_swap_rejects_stale_writer(self):
        other = Journal(self.repo, 'new'); stale = other.load()
        self.state['status'] = 'REVIEW'; self.journal.save(self.state)
        stale['status'] = 'PASSED'
        with self.assertRaisesRegex(DeliveryError, 'STALE_REVISION'):
            other.save(stale)
        self.assertEqual(other.load()['status'], 'REVIEW')

    def test_failed_reservation_rolls_back_state_and_budget(self):
        self.reserve()
        before = self.journal.load()
        self.state['counters']['calls'] += 1
        with self.assertRaisesRegex(DeliveryError, 'STORAGE_FAILED'):
            self.journal.reserve_attempt(self.state, 'attempt', 30, 'worker')
        self.assertEqual(self.journal.load(), before)
        self.assertEqual(len(self.journal.store.attempts('new')), 1)

    def test_crash_before_commit_has_no_success_and_protects_uncertain_attempt(self):
        self.reserve(); relative = self.evidence()
        self.journal.queue_attempt('attempt', {'status':'passed'}, [relative])
        self.state.update(status='REVIEW', checks=[{'status':'passed'}])
        with patch.object(SQLiteStore, 'config_snapshot', side_effect=RuntimeError('before commit')):
            with self.assertRaises(RuntimeError): self.journal.save(self.state, publish=True)
        resumed = Journal(self.repo, 'new'); state = resumed.load()
        self.assertEqual(state['status'], 'CHECK')
        self.assertEqual(state['checks'], [])
        self.assertEqual(resumed.store.attempts('new')[0]['status'], 'reserved')
        resumed.reconcile_attempts(state)
        self.assertEqual(state['seconds'], 30)
        self.assertEqual(state['counters']['calls'], 1)
        self.assertEqual(state['unknown_cost_calls'], 1)
        self.assertTrue(state['storage_recovery']['protected'])
        resumed.reconcile_attempts(state)
        self.assertEqual(state['seconds'], 30)
        self.assertTrue((resumed.path/relative).exists())

    def test_failure_mid_transaction_rolls_back_receipt_outcome_and_state(self):
        self.reserve(); relative = self.evidence()
        self.journal.queue_attempt('attempt', {'status':'passed'}, [relative])
        self.state['status'] = 'REVIEW'
        # Trigger abort after attempt publication has executed, before state update.
        with self.journal.store.connection(True) as db:
            db.execute("CREATE TRIGGER fail_state BEFORE UPDATE ON runs BEGIN SELECT RAISE(ABORT,'full'); END")
        with self.assertRaises(DeliveryError): self.journal.save(self.state, publish=True)
        self.assertEqual(self.journal.load()['status'], 'CHECK')
        self.assertIsNone(self.journal.store.attempts('new')[0]['receipt'])

    def test_crash_after_commit_exposes_complete_idempotent_publication(self):
        self.reserve(); relative = self.evidence()
        self.journal.queue_attempt('attempt', {'status':'passed'}, [relative])
        publication = copy.deepcopy(self.journal.pending)
        self.state['status'] = 'REVIEW'
        self.journal.pending_outcome = {'generation':'g', 'status':'REVIEW'}
        with patch('delivery.storage.atomic_json', side_effect=RuntimeError('crash after commit')):
            with self.assertRaises(RuntimeError): self.journal.save(self.state, publish=True)
        resumed = Journal(self.repo, 'new'); state = resumed.load()
        self.assertEqual(state['status'], 'REVIEW')
        resumed.verify_receipts()
        with resumed.store.connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM outcomes').fetchone()[0], 1)
        resumed.store.update(state, resumed.revision, publications=publication)
        self.assertEqual(len(resumed.store.attempts('new')), 1)

    def test_conflicting_republication_rejected(self):
        self.reserve(); relative = self.evidence()
        self.journal.queue_attempt('attempt', {'status':'passed'}, [relative])
        self.journal.save(self.state, publish=True)
        with self.assertRaisesRegex(DeliveryError, 'PUBLICATION_CONFLICT'):
            self.journal.store.update(self.state, self.journal.revision,
                                      publications=[('attempt', {'status':'failed'}, None)])

    def test_artifact_mutation_before_and_after_commit_blocks_success(self):
        self.reserve(); relative = self.evidence()
        self.journal.queue_attempt('attempt', {'status':'passed'}, [relative])
        path = self.journal.path/relative/'stdout.log'
        original = path.read_bytes(); path.write_bytes(b'changed')
        with self.assertRaisesRegex(DeliveryError, 'EVIDENCE_INVALID'): self.journal.save(self.state, publish=True)
        path.write_bytes(original); self.journal.save(self.state, publish=True)
        path.unlink()
        with self.assertRaisesRegex(DeliveryError, 'EVIDENCE_INVALID'): self.journal.verify_receipts()

    def test_stream_hash_checked_before_sealing(self):
        self.reserve(); relative = self.evidence()
        (self.journal.path/relative/'stdout.log').write_text('tampered')
        with self.assertRaisesRegex(DeliveryError, 'hash mismatch'):
            self.journal.queue_attempt('attempt', {'status':'passed'}, [relative])

    def test_missing_database_never_loads_export_or_creates_replacement(self):
        self.journal.store.path.unlink()
        with self.assertRaisesRegex(DeliveryError, 'STORAGE_FAILED'): Journal(self.repo, 'new').load()
        self.assertFalse(self.journal.store.path.exists())
        new = copy.deepcopy(self.state); new['run_id'] = 'another'
        with self.assertRaisesRegex(DeliveryError, 'missing database'): Journal.create(self.repo, new)
        self.assertFalse(self.journal.store.path.exists())

    def test_corruption_and_unknown_schema_do_not_reset(self):
        for corruption in (False, True):
            with self.subTest(corruption=corruption):
                if corruption:
                    self.journal.store.path.write_bytes(b'corrupt database')
                else:
                    with closing(sqlite3.connect(self.journal.store.path)) as db: db.execute('PRAGMA user_version=999')
                before = self.journal.store.path.read_bytes()
                with self.assertRaises(DeliveryError): Journal(self.repo, 'new').load()
                self.assertEqual(self.journal.store.path.read_bytes(), before)

    def test_missing_or_unknown_marker_cannot_downgrade_known_run(self):
        self.journal.marker.unlink()
        with self.assertRaisesRegex(DeliveryError, 'MARKER_MISSING'): Journal(self.repo, 'new')
        atomic_json(self.journal.marker, {'backend':'unknown'})
        with self.assertRaisesRegex(DeliveryError, 'MARKER_INVALID'): Journal(self.repo, 'new')

    def test_json_export_is_never_authoritative(self):
        fake = copy.deepcopy(self.state); fake['counters']['calls'] = 999
        atomic_json(self.journal.state_path, fake)
        self.assertEqual(Journal(self.repo, 'new').load()['counters']['calls'], 0)

    def test_known_sqlite_run_never_loads_unmarked_json_export(self):
        stale = copy.deepcopy(self.state)
        stale.pop('state_backend')
        self.reserve()
        atomic_json(self.journal.state_path, stale)
        self.journal.marker.unlink()
        with self.assertRaisesRegex(DeliveryError, 'MARKER_MISSING'):
            Journal(self.repo, 'new')
        stored, _ = self.journal.store.load('new')
        self.assertEqual(stored['counters']['calls'], 1)
        self.assertEqual(json.loads(self.journal.state_path.read_text())['counters']['calls'], 0)

    def test_unmarked_export_cannot_hide_unavailable_sqlite_authority(self):
        stale = copy.deepcopy(self.state)
        stale.pop('state_backend')
        atomic_json(self.journal.state_path, stale)
        self.journal.marker.unlink()
        before = b'corrupt database'
        self.journal.store.path.write_bytes(before)
        with self.assertRaisesRegex(DeliveryError, 'STORAGE_FAILED'):
            Journal(self.repo, 'new')
        self.assertEqual(self.journal.store.path.read_bytes(), before)

    def test_legacy_json_keeps_schedule_counters_and_no_marker(self):
        state = copy.deepcopy(self.state); state.pop('state_backend'); state['run_id'] = 'legacy'; state['counters']['calls'] = 9
        state['seconds'] = 12
        for repo in (self.repo, SimpleNamespace(data=Path(self.temp.name)/'legacy-only')):
            with self.subTest(sqlite_exists=(repo.data/'state.sqlite3').exists()):
                # A readable unrelated store, or no store, establishes legacy identity.
                before = self.journal.store.path.read_bytes()
                journal = Journal(repo, 'legacy'); journal.save(state)
                self.assertEqual(Journal(repo, 'legacy').load(), state)
                self.assertEqual(journal.backend, 'json')
                self.assertFalse(journal.marker.exists())
                self.assertEqual(self.journal.store.path.read_bytes(), before)
                if repo is not self.repo:
                    self.assertFalse((repo.data/'state.sqlite3').exists())

    def test_ambiguous_legacy_identity_blocks_without_mutation(self):
        state = copy.deepcopy(self.state); state.pop('state_backend'); state['run_id'] = 'legacy'; state['counters']['calls'] = 9
        journal = Journal(self.repo, 'legacy'); journal.save(state)
        self.reserve()
        healthy = self.journal.store.path.read_bytes()
        for fault in ('corrupt', 'locked'):
            with self.subTest(fault=fault):
                self.journal.store.path.write_bytes(healthy)
                with closing(sqlite3.connect(self.journal.store.path)) as db:
                    if fault == 'corrupt':
                        self.journal.store.path.write_bytes(b'corrupt new-run store')
                    else:
                        db.execute('BEGIN EXCLUSIVE')
                    before = {p.relative_to(self.repo.data): p.read_bytes()
                              for p in self.repo.data.rglob('*') if p.is_file()}
                    with self.assertRaisesRegex(DeliveryError, 'STORAGE_FAILED'):
                        Journal(self.repo, 'legacy').load()
                    self.assertEqual({p.relative_to(self.repo.data): p.read_bytes()
                                      for p in self.repo.data.rglob('*') if p.is_file()}, before)
                    self.assertEqual(json.loads(journal.state_path.read_text()), state)
                    self.assertFalse(journal.marker.exists())
                self.journal.store.path.write_bytes(healthy)
                self.assertEqual(self.journal.load()['counters']['calls'], 1)
                self.assertEqual(Journal(self.repo, 'legacy').load(), state)

    def test_config_rollback_preserves_consumption_and_history(self):
        self.reserve()
        self.state['config'] = {'schedule':'new'}; self.journal.save(self.state)
        self.state['config'] = {'schedule':'old'}; self.journal.save(self.state)
        self.assertEqual(self.journal.load()['counters']['calls'], 1)
        self.assertEqual(len(self.journal.store.attempts('new')), 1)
        with self.journal.store.connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM config_snapshots').fetchone()[0], 2)
        self.state['counters']['calls'] = 0
        with self.assertRaisesRegex(DeliveryError, 'BUDGET_REWIND'): self.journal.save(self.state)

    def test_backup_api_preserves_complete_state(self):
        backup = Path(self.temp.name)/'backup.sqlite3'
        self.journal.store.backup(backup)
        with closing(sqlite3.connect(backup)) as db:
            self.assertEqual(json.loads(db.execute('SELECT state FROM runs').fetchone()[0]), self.state)
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)

    def test_unsupported_filesystem_blocks_without_mutation(self):
        before = self.journal.store.path.read_bytes()
        with patch('delivery.sqlite_store.local_filesystem', side_effect=DeliveryError('STORAGE_UNSUPPORTED')):
            with self.assertRaises(DeliveryError): self.journal.load()
        self.assertEqual(self.journal.store.path.read_bytes(), before)

    def test_reader_does_not_initialize_missing_store(self):
        self.journal.store.path.unlink()
        with self.assertRaises(DeliveryError): self.journal.load()
        self.assertFalse(self.journal.store.path.exists())

    def test_sqlite_full_or_locked_error_does_not_reset(self):
        before = self.journal.store.path.read_bytes()
        with patch('delivery.sqlite_store.sqlite3.connect', side_effect=sqlite3.OperationalError('database or disk is full')):
            with self.assertRaises(DeliveryError): self.journal.save(self.state)
        self.assertEqual(self.journal.store.path.read_bytes(), before)


class SQLiteRunnerTests(unittest.TestCase):
    def setUp(self):
        from tests.test_agent_delivery import DeliveryTests, FakeAdapters, FakeSandbox
        from delivery.runner import new_state, Runner
        self.fixture = DeliveryTests(); self.fixture.setUp()
        self.addCleanup(self.fixture.temp.cleanup)
        self.state = new_state(self.fixture.repo, self.fixture.config, copy.deepcopy(self.fixture.task), 'sqlite-fixture')
        self.journal = Journal.create(self.fixture.repo, self.state)
        self.runner = Runner(self.fixture.repo, self.journal, self.state, FakeSandbox(), FakeAdapters())

    def live_probe_failure(self, adapter, *, fail_commit=False):
        from delivery.cli import live_probe
        from delivery.runner import Runner
        from tests.test_agent_delivery import FakeSandbox
        runners = []
        def create_runner(repo, journal, state):
            runner = Runner(repo, journal, state, FakeSandbox(), adapter)
            runners.append(runner)
            if fail_commit:
                with journal.store.connection(True) as db:
                    db.execute("""CREATE TRIGGER fail_smoke_stop BEFORE UPDATE ON runs
                        WHEN json_extract(NEW.state,'$.status')='FAILED'
                        BEGIN SELECT RAISE(ABORT,'injected publication failure'); END""")
            return runner
        with patch.object(self.fixture.repo, 'config', return_value=(self.fixture.config, {})), \
                patch('delivery.cli.Runner', side_effect=create_runner), \
                patch('delivery.cli.emit'):
            with self.assertRaises(DeliveryError) as error:
                live_probe(self.fixture.repo, SimpleNamespace(resource='cheap'))
        runner = runners[0]
        self.assertFalse(self.fixture.repo.local_config_path.exists())
        resumed = Journal(self.fixture.repo, runner.s['run_id'])
        return resumed, resumed.load(), error.exception

    def assert_live_failure_is_settled(self, adapter):
        resumed, state, error = self.live_probe_failure(adapter)
        attempts = resumed.store.attempts(state['run_id'])
        self.assertEqual(state['status'], 'FAILED')
        self.assertEqual(state['exit_code'], error.code)
        self.assertEqual(state['reason_code'], getattr(error, 'kind', 'DELIVERY_ERROR'))
        self.assertEqual(len(attempts), 1)
        attempt = attempts[0]
        self.assertEqual(attempt['status'], 'published')
        self.assertEqual(attempt['outcome']['status'], 'failed')
        self.assertIsNone(attempt['receipt'])
        with resumed.store.connection() as db:
            outcome = json.loads(db.execute('SELECT payload FROM outcomes WHERE run_id=? AND generation=?',
                (state['run_id'], state['outcome_generation'])).fetchone()[0])
        self.assertEqual(outcome['status'], 'FAILED')
        self.assertEqual(outcome['reason_code'], state['reason_code'])
        self.assertEqual(outcome['counters'], state['counters'])
        before = copy.deepcopy(state)
        resumed.reconcile_attempts(state)
        self.assertEqual(state, before)
        self.assertEqual(state['counters']['calls'], 1)
        self.assertFalse(state.get('storage_recovery'))
        return attempt['outcome']

    def test_live_probe_nonzero_publishes_failure_without_crash_charge(self):
        from tests.test_agent_delivery import FakeAdapters
        outcome = self.assert_live_failure_is_settled(FakeAdapters('nonzero'))
        self.assertEqual(outcome['exit_code'], 9)
        self.assertEqual(outcome['native_status'], 'completed')

    def test_live_probe_invalid_report_publishes_failure_without_crash_charge(self):
        from tests.test_agent_delivery import FakeAdapters
        self.assert_live_failure_is_settled(FakeAdapters('invalid'))

    def test_live_probe_provider_failure_publishes_failure_without_crash_charge(self):
        from tests.test_agent_delivery import FakeAdapters
        adapter = FakeAdapters()
        parse = adapter.parse
        def provider_error(*args):
            outcome = parse(*args)
            outcome.update(native_error=True, failure_kind='permanent-provider')
            return outcome
        adapter.parse = provider_error
        self.assert_live_failure_is_settled(adapter)

    def test_live_probe_timeout_publishes_failure_without_crash_charge(self):
        from tests.test_agent_delivery import FakeAdapters
        adapter = FakeAdapters()
        self.fixture.config['budget']['max_call_minutes'] = .001
        with patch.object(adapter, 'argv', return_value=[sys.executable, '-c', 'import time; time.sleep(5)']):
            outcome = self.assert_live_failure_is_settled(adapter)
        self.assertEqual(outcome['native_status'], 'timed-out')

    def test_live_probe_failed_commit_preserves_uncertain_attempt(self):
        from tests.test_agent_delivery import FakeAdapters
        resumed, state, error = self.live_probe_failure(FakeAdapters('nonzero'), fail_commit=True)
        self.assertIn('STORAGE_FAILED', str(error))
        self.assertEqual(state['status'], 'PREFLIGHT')
        attempt = resumed.store.attempts(state['run_id'])[0]
        self.assertEqual(attempt['status'], 'reserved')
        self.assertIsNone(attempt['outcome'])
        with resumed.store.connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM outcomes WHERE run_id=?', (state['run_id'],)).fetchone()[0], 0)
        seconds = state['seconds']
        resumed.reconcile_attempts(state)
        self.assertEqual(state['seconds'], seconds + attempt['reservation']['seconds'])
        self.assertTrue(state['storage_recovery']['protected'])
        resumed.reconcile_attempts(state)
        self.assertEqual(state['seconds'], seconds + attempt['reservation']['seconds'])

    def test_live_probe_unknown_execution_preserves_conservative_reconciliation(self):
        from tests.test_agent_delivery import FakeAdapters
        with patch('delivery.runner.execute', side_effect=DeliveryError('Execution unknown', 7)):
            resumed, state, error = self.live_probe_failure(FakeAdapters())
        self.assertEqual(state['status'], 'FAILED')
        attempt = resumed.store.attempts(state['run_id'])[0]
        self.assertEqual(attempt['status'], 'reserved')
        self.assertIsNone(attempt['outcome'])
        seconds = state['seconds']
        resumed.reconcile_attempts(state)
        self.assertEqual(state['seconds'], seconds + attempt['reservation']['seconds'])
        self.assertTrue(state['storage_recovery']['protected'])
        resumed.reconcile_attempts(state)
        self.assertEqual(state['seconds'], seconds + attempt['reservation']['seconds'])

    def assert_observed_failure_is_settled(self):
        with self.assertRaises(DeliveryError):
            self.runner.invoke('implementer', copy.deepcopy(self.fixture.task))
        # Publication waits for the corresponding error-state transition.
        self.assertTrue(all(a['status'] == 'reserved'
                            for a in self.journal.store.attempts(self.state['run_id'])))
        self.runner.transition('FAILED', 'Observed worker failure')
        resumed = Journal(self.fixture.repo, self.state['run_id'])
        state = resumed.load()
        attempts = resumed.store.attempts(state['run_id'])
        self.assertEqual(len(attempts), 1)
        self.assertEqual(attempts[0]['status'], 'published')
        self.assertEqual(attempts[0]['outcome']['status'], 'failed')
        self.assertIsNone(attempts[0]['receipt'])
        self.assertEqual(state['status'], 'FAILED')
        before = copy.deepcopy(state)
        resumed.reconcile_attempts(state)
        self.assertEqual(state, before)
        self.assertEqual(state['counters']['calls'], 1)
        self.assertFalse(state.get('storage_recovery'))
        return attempts[0]['outcome']

    def test_observed_failed_worker_is_settled_without_extra_crash_charge(self):
        from tests.test_agent_delivery import FakeAdapters
        self.runner.adapters = FakeAdapters('nonzero')
        outcome = self.assert_observed_failure_is_settled()
        self.assertEqual(outcome['exit_code'], 9)
        self.assertEqual(outcome['native_status'], 'completed')

    def test_guarded_failed_worker_publishes_error_state_and_attempt_together(self):
        from delivery.runner import run_guarded
        from tests.test_agent_delivery import FakeAdapters
        self.runner.drive()
        self.fixture.plan(self.runner)
        self.runner.adapters = FakeAdapters('nonzero')
        self.assertEqual(run_guarded(self.runner)['status'], 'FAILED')
        resumed = Journal(self.fixture.repo, self.state['run_id'])
        state = resumed.load()
        attempt = resumed.store.attempts(state['run_id'])[0]
        self.assertEqual(attempt['status'], 'published')
        self.assertEqual(attempt['outcome']['exit_code'], 9)
        self.assertEqual(attempt['outcome']['status'], 'failed')
        self.assertIsNone(attempt['receipt'])
        self.assertIsNotNone(state['writer_candidate'])
        before = copy.deepcopy(state)
        resumed.reconcile_attempts(state)
        self.assertEqual(state, before)

    def test_observed_invalid_report_is_settled_without_extra_crash_charge(self):
        from tests.test_agent_delivery import FakeAdapters
        self.runner.adapters = FakeAdapters('invalid')
        self.assert_observed_failure_is_settled()

    def test_observed_timeout_is_settled_without_extra_crash_charge(self):
        command = [sys.executable, '-c', 'import time; time.sleep(5)']
        with patch.object(self.runner.adapters, 'argv', return_value=command), \
                patch.object(self.runner, 'reserve', wraps=self.runner.reserve) as reserve:
            self.runner.c['budget']['max_call_minutes'] = .001
            outcome = self.assert_observed_failure_is_settled()
        self.assertEqual(reserve.call_count, 1)
        self.assertEqual(outcome['native_status'], 'timed-out')

    def test_observed_provider_error_is_settled_without_extra_crash_charge(self):
        parse = self.runner.adapters.parse
        def provider_error(*args):
            outcome = parse(*args)
            outcome.update(native_error=True, failure_kind='permanent-provider')
            return outcome
        with patch.object(self.runner.adapters, 'parse', side_effect=provider_error):
            self.assert_observed_failure_is_settled()

    def test_observed_wrong_report_binding_is_settled_without_extra_crash_charge(self):
        parse = self.runner.adapters.parse
        def wrong_task(*args):
            outcome = parse(*args)
            outcome['report']['task_id'] = 'another-task'
            return outcome
        with patch.object(self.runner.adapters, 'parse', side_effect=wrong_task):
            self.assert_observed_failure_is_settled()

    def test_failed_outcome_commit_failure_remains_uncertain_and_charged_once(self):
        from tests.test_agent_delivery import FakeAdapters
        self.runner.adapters = FakeAdapters('nonzero')
        with self.assertRaises(DeliveryError):
            self.runner.invoke('implementer', copy.deepcopy(self.fixture.task))
        with patch.object(SQLiteStore, 'config_snapshot', side_effect=RuntimeError('before commit')):
            with self.assertRaises(RuntimeError):
                self.runner.transition('FAILED', 'Observed worker failure')
        resumed = Journal(self.fixture.repo, self.state['run_id'])
        state = resumed.load()
        attempt = resumed.store.attempts(state['run_id'])[0]
        self.assertEqual(attempt['status'], 'reserved')
        self.assertIsNone(attempt['outcome'])
        self.assertNotEqual(state['status'], 'FAILED')
        seconds = state['seconds']
        resumed.reconcile_attempts(state)
        self.assertEqual(state['seconds'], seconds + attempt['reservation']['seconds'])
        self.assertTrue(state['storage_recovery']['protected'])
        resumed.reconcile_attempts(state)
        self.assertEqual(state['seconds'], seconds + attempt['reservation']['seconds'])

    def test_execute_exception_keeps_conservative_crash_reconciliation(self):
        with patch('delivery.runner.execute', side_effect=RuntimeError('execution unknown')):
            with self.assertRaisesRegex(RuntimeError, 'execution unknown'):
                self.runner.invoke('implementer', copy.deepcopy(self.fixture.task))
        self.runner.transition('FAILED', 'Execution unknown')
        resumed = Journal(self.fixture.repo, self.state['run_id'])
        state = resumed.load()
        attempt = resumed.store.attempts(state['run_id'])[0]
        self.assertEqual(attempt['status'], 'reserved')
        self.assertIsNone(attempt['outcome'])
        seconds = state['seconds']
        resumed.reconcile_attempts(state)
        self.assertEqual(state['seconds'], seconds + attempt['reservation']['seconds'])

    def test_readonly_retry_failures_all_settle_without_crash_charges(self):
        parse = self.runner.adapters.parse
        def transient_error(*args):
            outcome = parse(*args)
            outcome.update(native_error=True, failure_kind='transient-provider')
            return outcome
        with patch.object(self.runner.adapters, 'parse', side_effect=transient_error), \
                patch('delivery.runner.time.sleep'):
            with self.assertRaisesRegex(DeliveryError, 'RECOVERY_EXHAUSTED'):
                self.runner.invoke('reviewer', copy.deepcopy(self.fixture.task))
        self.runner.transition('FAILED', 'Retry limit reached')
        resumed = Journal(self.fixture.repo, self.state['run_id'])
        state = resumed.load()
        attempts = resumed.store.attempts(state['run_id'])
        self.assertGreater(len(attempts), 1)
        self.assertEqual(len(attempts), state['counters']['calls'])
        self.assertTrue(all(a['status'] == 'published' and a['outcome']['status'] == 'failed'
                            and a['receipt'] is None for a in attempts))
        before = copy.deepcopy(state)
        resumed.reconcile_attempts(state)
        self.assertEqual(state, before)

    def test_fixture_runs_to_atomic_completion_with_receipts_and_review_bindings(self):
        self.runner.drive()
        for _ in range(8):
            if self.state['status'] == 'PASSED': break
            if not self.state['tasks']: self.fixture.plan(self.runner)
            else: self.fixture.continue_(self.runner)
            self.runner.drive()
        self.assertEqual(self.state['status'], 'PASSED')
        resumed = Journal(self.fixture.repo, self.state['run_id'])
        loaded = resumed.load(); resumed.verify_receipts()
        self.assertEqual(loaded['status'], 'PASSED')
        self.assertEqual(loaded['counters'], self.state['counters'])
        with resumed.store.connection() as db:
            outcome = json.loads(db.execute('SELECT payload FROM outcomes WHERE generation=?', (loaded['outcome_generation'],)).fetchone()[0])
            self.assertEqual(outcome['status'], 'PASSED')
            self.assertEqual(db.execute('SELECT count(*) FROM review_bindings').fetchone()[0], 2)
        self.assertTrue(all(a['status']=='published' and a['receipt'] for a in resumed.store.attempts(loaded['run_id'])))

    def test_budget_denial_does_not_launch_or_reserve(self):
        self.runner.s['counters']['calls'] = self.runner.c['budget']['max_calls']
        self.runner.save()
        with self.assertRaisesRegex(DeliveryError, 'BUDGET_EXHAUSTED'):
            self.runner.reserve('implementer', attempt_id='denied')
        self.assertEqual(self.journal.store.attempts(self.state['run_id']), [])

    def test_check_success_is_not_visible_before_receipt_stage_commit(self):
        self.runner.c['verification']['checks'] = [{'id':'focused', 'program':sys.executable,
            'args':['-c','print("observed")'], 'cwd':'.', 'required':True, 'timeout_minutes':1}]
        self.assertTrue(self.runner.checks())
        self.assertEqual(Journal(self.fixture.repo, self.state['run_id']).load()['checks'], [])
        self.assertEqual(self.journal.store.attempts(self.state['run_id'])[0]['status'], 'reserved')
        self.runner.transition('REVIEW')
        self.assertEqual(self.journal.load()['checks'][0]['status'], 'passed')
        self.assertIsNotNone(self.journal.store.attempts(self.state['run_id'])[0]['receipt'])

    def test_multiple_check_reservations_do_not_publish_earlier_success(self):
        checks = [{'id':name, 'program':sys.executable, 'args':['-c','print("observed")'],
                   'cwd':'.', 'required':True, 'timeout_minutes':1} for name in ('one','two')]
        self.runner.c['verification']['checks'] = checks
        reserve = self.journal.reserve_attempt
        observed = []
        def inspect(*args):
            reserve(*args)
            observed.append(Journal(self.fixture.repo, self.state['run_id']).load()['checks'])
        with patch.object(self.journal, 'reserve_attempt', side_effect=inspect):
            self.assertTrue(self.runner.checks())
        self.assertEqual(observed, [[], []])
        self.runner.transition('REVIEW')
        self.assertEqual(len(self.journal.load()['checks']), 2)
