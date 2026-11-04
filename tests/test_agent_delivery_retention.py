"""Whole-run eligibility, crash recovery, lock and reserve fixtures (no live data)."""
import copy
import errno
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'template/.agents/skills/delegate-change/scripts'))
from delivery.config import DeliveryError
from delivery.storage import Journal, RepoLock, identity
from delivery.sqlite_store import SQLiteStore
from delivery import retention


def crash_with_hot_journal(repo):
    """Exit without closing SQLite after dirty pages have spilled to disk."""
    code = """import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute('PRAGMA cache_size=1')
db.execute('BEGIN IMMEDIATE')
db.execute("UPDATE runs SET state=json_set(state,'$.uncommitted',?)", ('x'*2000000,))
os._exit(23)
"""
    result = subprocess.run([sys.executable, '-c', code, str(repo.data/'state.sqlite3')],
                            capture_output=True, timeout=15)
    if result.returncode != 23:
        raise AssertionError(result.stderr.decode())
    journal = repo.data/'state.sqlite3-journal'
    if journal.read_bytes()[:8] != bytes.fromhex('d9d505f920a163d7'):
        raise AssertionError('SQLite did not produce a hot rollback journal')


class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = SimpleNamespace(data=Path(self.temp.name)/'agent-delivery')

    def run_record(self, name, status='PASSED', finalized=True, **fields):
        state = {'run_id':name, 'state_version':2, 'status':status, 'config':{},
                 'counters':{'calls':0}, 'seconds':0, 'known_cost':0, **fields}
        journal = Journal.create(self.repo, state)
        (journal.path/'evidence').mkdir()
        (journal.path/'evidence'/'report').write_bytes(b'identical report\n')
        if finalized:
            retention.finalize(self.repo, name)
        return journal

    def test_defaults_keep_two_success_and_five_finalized_failures(self):
        for i in range(4): self.run_record('success'+str(i))
        for i in range(7): self.run_record('failed'+str(i), 'FAILED')
        view = retention.inventory(self.repo)
        self.assertEqual(set(view['candidates']), {'success0','success1','failed0','failed1'})
        with RepoLock(self.repo, 'maintenance'):
            result = retention.sweep(self.repo)
        self.assertEqual(len(result), 4)
        self.assertTrue((self.repo.data/'runs/success3/evidence/report').exists())
        self.assertFalse((self.repo.data/'runs/success0').exists())
        self.assertEqual(len(retention.inventory(self.repo)['candidates']), 0)

    def test_unknown_legacy_and_failed_candidates_remain_protected(self):
        self.run_record('failed', 'FAILED', False, pending_import={'source':'candidate'})
        self.run_record('unfinished', 'CHECK', False)
        root = self.repo.data/'runs'
        (root/'legacy').mkdir(); (root/'unknown').mkdir()
        view = retention.inventory(self.repo, keep_success=0, keep_failed=0)
        self.assertFalse(view['candidates'])
        self.assertIn('pending_import', next(r for r in view['runs'] if r['run_id']=='failed')['reasons'])
        self.assertIn('legacy-or-unknown', next(r for r in view['runs'] if r['run_id']=='legacy')['reasons'])
        with self.assertRaisesRegex(DeliveryError, 'PROTECTED'):
            retention.finalize(self.repo, 'failed')

    def test_pins_processes_recovery_and_unfinished_attempts_protect_whole_run(self):
        for key, value in [('pin',True), ('pending_import',True), ('storage_recovery',{'protected':True}),
                           ('writer_candidate',{'source':'work'}), ('inflight_phase','CHECK'),
                           ('runner_process',{'pid':os.getpid(),'start':identity(os.getpid())}),
                           ('active_process',{'pid':os.getpid(),'start':identity(os.getpid())})]:
            journal = self.run_record(key)
            state = journal.load(); state[key] = value; journal.save(state)
        journal = self.run_record('reserved')
        journal.reserve_attempt(journal.load(), 'unfinished', 5, 'check')
        view = retention.inventory(self.repo, keep_success=0, keep_failed=0)
        self.assertFalse(view['candidates'])
        self.assertTrue(all(r['reasons'] for r in view['runs']))

    def test_active_run_and_pid_reuse_are_handled_conservatively(self):
        self.run_record('active')
        journal = self.run_record('old-process')
        state = journal.load(); state['active_process'] = {'pid':os.getpid(), 'start':'different-start'}
        journal.save(state)
        view = retention.inventory(self.repo, 'active', keep_success=0)
        self.assertEqual(view['candidates'], ['old-process'])

    def test_sweep_has_a_fixed_run_bound(self):
        for i in range(3): self.run_record('bounded'+str(i))
        with patch.object(retention, 'MAX_SWEEP_RUNS', 1):
            self.assertEqual(len(retention.sweep(self.repo, keep_success=0)), 1)
        self.assertEqual(len(retention.inventory(self.repo, keep_success=0)['candidates']), 2)

    def test_accounting_counts_hardlinks_once_and_protects_database_journal_backup(self):
        journal = self.run_record('one')
        source = journal.path/'evidence/report'
        before = retention.accounting(self.repo, retention.inventory(self.repo))
        os.link(source, journal.path/'evidence/link')
        after = retention.accounting(self.repo, retention.inventory(self.repo))
        self.assertEqual(before['evidence'], after['evidence'])
        for name in ('state.sqlite3-journal','required-backup.sqlite3'):
            (self.repo.data/name).write_bytes(b'x'*16384)
        usage = retention.accounting(self.repo, {'candidates':[]})
        self.assertGreater(usage['protected_metadata'], after['protected_metadata'])
        self.assertEqual(usage['protected'], usage['total'])

    def test_identical_artifacts_stay_independent(self):
        first = self.run_record('first'); second = self.run_record('second')
        self.assertNotEqual((first.path/'evidence/report').stat().st_ino, (second.path/'evidence/report').stat().st_ino)
        retention.sweep(self.repo, keep_success=1)
        self.assertEqual((second.path/'evidence/report').read_bytes(), b'identical report\n')
        with self.assertRaises(DeliveryError): first.load()
        with self.assertRaises(DeliveryError): first.verify_receipts()
        with self.assertRaises(DeliveryError): Journal.create(self.repo, {'run_id':'first'})
        with SQLiteStore(self.repo.data).connection() as db:
            self.assertEqual(db.execute('SELECT available FROM runs WHERE run_id="first"').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT status FROM deletion_intents WHERE run_id="first"').fetchone()[0], 'complete')

    def interrupt_deletion(self):
        journal = self.run_record('interrupted')
        def interrupted(fd):
            evidence_fd = os.open(journal.path/'evidence', os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.unlink('report', dir_fd=evidence_fd)
            finally:
                os.close(evidence_fd)
            raise OSError('interrupted')
        with patch.object(retention, '_empty_directory', side_effect=interrupted):
            with self.assertRaises(OSError): retention.sweep(self.repo, keep_success=0)
        with self.assertRaisesRegex(DeliveryError, 'UNAVAILABLE'): journal.load()
        self.assertEqual(retention.inventory(self.repo)['status'], 'recovery-required')
        return journal

    def test_interrupted_deletion_recovers_idempotently(self):
        journal = self.interrupt_deletion()
        with RepoLock(self.repo, 'recover'):
            self.assertEqual(len(retention.recover(self.repo)), 1)
            self.assertEqual(retention.recover(self.repo), [])
        self.assertFalse(journal.path.exists())

    def test_hot_journal_recovers_before_previous_owner_backend_probe(self):
        journal = self.interrupt_deletion()
        self.run_record('retained')
        with RepoLock(self.repo, 'interrupted'):
            pass
        crash_with_hot_journal(self.repo)
        with RepoLock(self.repo, 'maintenance'):
            recovered = retention.recover(self.repo)
        self.assertEqual(len(recovered), 1)
        self.assertFalse(journal.path.exists())
        self.assertNotIn('uncommitted', Journal(self.repo, 'retained').load())
        self.assertFalse((self.repo.data/'state.sqlite3-journal').exists())

    def test_intent_recovery_allows_sqlite_rollback_under_held_lock(self):
        journal = self.interrupt_deletion()
        with RepoLock(self.repo, 'maintenance'):
            crash_with_hot_journal(self.repo)
            self.assertEqual(len(retention.recover(self.repo)), 1)
            self.assertEqual(retention.recover(self.repo), [])
        self.assertFalse(journal.path.exists())

    def test_owned_readonly_directories_are_deleted_in_sweep_and_recovery(self):
        for interrupted in (False, True):
            with self.subTest(interrupted=interrupted):
                journal = self.run_record('readonly'+str(interrupted))
                folder = journal.path/'homes/worker/cache'
                folder.mkdir(parents=True)
                (folder/'data').write_text('owned cache')
                folder.chmod(0o555)
                self.addCleanup(lambda p=folder: p.chmod(0o755) if p.exists() else None)
                with RepoLock(self.repo, 'maintenance'):
                    if interrupted:
                        with patch.object(retention, '_empty_directory', side_effect=OSError('crash')):
                            with self.assertRaises(OSError):
                                retention.sweep(self.repo, keep_success=0)
                        self.assertEqual(len(retention.recover(self.repo)), 1)
                    else:
                        self.assertEqual(len(retention.sweep(self.repo, keep_success=0)), 1)
                self.assertFalse(journal.path.exists())

    def test_readonly_external_symlink_target_is_never_chmodded_or_deleted(self):
        journal = self.run_record('symlink')
        external = Path(self.temp.name)/'external'
        external.mkdir()
        (external/'data').write_text('preserve')
        external.chmod(0o555)
        self.addCleanup(external.chmod, 0o755)
        (journal.path/'external').symlink_to(external, target_is_directory=True)
        with RepoLock(self.repo, 'maintenance'):
            retention.sweep(self.repo, keep_success=0)
        self.assertEqual(stat.S_IMODE(external.stat().st_mode), 0o555)
        self.assertEqual((external/'data').read_text(), 'preserve')

    def test_replaced_child_fd_is_rejected_before_permission_changes(self):
        journal = self.run_record('child-replaced')
        external = Path(self.temp.name)/'external'
        external.mkdir()
        (external/'data').write_text('preserve')
        external.chmod(0o555)
        self.addCleanup(external.chmod, 0o755)
        original_open = os.open
        def replaced_open(path, flags, *args, **kwargs):
            if path == 'evidence' and 'dir_fd' in kwargs:
                return original_open(external, flags)
            return original_open(path, flags, *args, **kwargs)
        with RepoLock(self.repo, 'maintenance'), patch.object(retention.os, 'open', side_effect=replaced_open):
            with self.assertRaisesRegex(DeliveryError, 'child replaced'):
                retention.sweep(self.repo, keep_success=0)
        self.assertEqual(stat.S_IMODE(external.stat().st_mode), 0o555)
        self.assertEqual((external/'data').read_text(), 'preserve')
        self.assertTrue((journal.path/'evidence/report').exists())

    def test_removed_directory_with_failed_audit_commit_recovers_observed_absence(self):
        journal = self.run_record('audit')
        with SQLiteStore(self.repo.data).connection(True) as db:
            db.execute("CREATE TRIGGER fail_audit BEFORE UPDATE OF status ON deletion_intents BEGIN SELECT RAISE(ABORT,'full'); END")
        with self.assertRaisesRegex(DeliveryError, 'STORAGE_FAILED'):
            retention.sweep(self.repo, keep_success=0)
        self.assertFalse(journal.path.exists())
        with SQLiteStore(self.repo.data).connection(True) as db:
            db.execute('DROP TRIGGER fail_audit')
        result = retention.recover(self.repo)
        self.assertEqual(result[0]['observed'], 'already-absent')
        self.assertEqual(result[0]['reclaimed_bytes'], 0)

    def test_replacement_directory_and_symlink_are_preserved(self):
        for symlink in (False, True):
            with self.subTest(symlink=symlink), tempfile.TemporaryDirectory() as tmp:
                self.repo = SimpleNamespace(data=Path(tmp)/'agent-delivery')
                journal = self.interrupt_deletion()
                journal.path.rename(journal.path.with_name('original'))
                if symlink:
                    journal.path.symlink_to(journal.path.with_name('original'))
                else:
                    journal.path.mkdir(); (journal.path/'replacement').write_text('preserve')
                with self.assertRaisesRegex(DeliveryError, 'IDENTITY'): retention.recover(self.repo)
                self.assertTrue(journal.path.exists())
                if not symlink: self.assertEqual((journal.path/'replacement').read_text(), 'preserve')

    def test_failed_intent_commit_never_starts_deletion(self):
        journal = self.run_record('safe')
        with SQLiteStore(self.repo.data).connection(True) as db:
            db.execute("CREATE TRIGGER fail_intent BEFORE INSERT ON deletion_intents BEGIN SELECT RAISE(ABORT,'full'); END")
        with patch.object(retention, 'delete_target') as delete:
            with self.assertRaisesRegex(DeliveryError, 'STORAGE_FAILED'): retention.sweep(self.repo, keep_success=0)
        delete.assert_not_called()
        self.assertEqual(journal.load()['status'], 'PASSED')
        self.assertTrue((journal.path/'evidence/report').exists())

    def test_replacement_between_selection_and_intent_is_preserved(self):
        journal = self.run_record('replace')
        original_owned = retention.owned
        count = 0
        def replace(repo, run_id):
            nonlocal count
            count += 1
            if count == 2:
                journal.path.rename(journal.path.with_name('original'))
                journal.path.mkdir()
                (journal.path/'backend.json').write_text(json.dumps({'backend':'sqlite','schema_version':1,'run_id':run_id}))
            return original_owned(repo, run_id)
        with patch.object(retention, 'owned', side_effect=replace):
            with self.assertRaisesRegex(DeliveryError, 'IDENTITY'):
                retention.sweep(self.repo, keep_success=0)
        self.assertTrue(journal.path.exists())
        with SQLiteStore(self.repo.data).connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM deletion_intents').fetchone()[0], 0)

    def test_read_only_lock_does_not_change_lock_and_contended_reader_is_busy(self):
        self.run_record('one')
        with RepoLock(self.repo, 'maintenance'):
            with self.assertRaisesRegex(DeliveryError, 'BLOCKED'):
                with RepoLock(self.repo, 'reader', read_only=True): pass
        path = self.repo.data/'lock'; before = (path.read_bytes(), path.stat().st_mtime_ns)
        with RepoLock(self.repo, 'reader', read_only=True): retention.inventory(self.repo)
        self.assertEqual(before, (path.read_bytes(), path.stat().st_mtime_ns))

    def test_orphan_worker_blocks_maintenance_after_runner_releases_lock(self):
        journal = self.run_record('orphan')
        with RepoLock(self.repo, 'orphan'): pass
        state = journal.load()
        state['active_process'] = {'pid':os.getpid(), 'start':identity(os.getpid())}
        journal.save(state)
        with self.assertRaisesRegex(DeliveryError, 'verwaister'):
            with RepoLock(self.repo, 'maintenance'): pass
        self.assertTrue(journal.path.exists())

    def test_reserve_one_sweep_then_block_and_explicit_retry_after_space_restored(self):
        self.run_record('protected')
        low = SimpleNamespace(total=10000, free=2)
        enough = SimpleNamespace(total=10000, free=100)
        with patch.dict(os.environ, {'AGENT_DELIVERY_RESERVE_BYTES':'50'}), \
                patch.object(retention.shutil, 'disk_usage', return_value=low), \
                patch.object(retention, 'sweep', return_value=[]) as sweep:
            with self.assertRaisesRegex(DeliveryError, 'DISK_PRESSURE.*protected_usage'):
                retention.ensure_reserve(self.repo, self.repo.data, 'protected')
            self.assertEqual(sweep.call_count, 1)
        with patch.dict(os.environ, {'AGENT_DELIVERY_RESERVE_BYTES':'50'}), \
                patch.object(retention.shutil, 'disk_usage', return_value=enough), \
                patch.object(retention, 'sweep') as sweep:
            self.assertEqual(retention.ensure_reserve(self.repo, self.repo.data)['free_bytes'], 100)
            sweep.assert_not_called()

    def test_cleanup_can_restore_reserve_without_external_cache_deletion(self):
        old = self.run_record('one')
        self.run_record('two'); self.run_record('three')
        external = Path(self.temp.name)/'external-cache'; external.mkdir(); (external/'data').write_text('keep')
        low = SimpleNamespace(total=10000, free=2); high = SimpleNamespace(total=10000, free=100)
        with patch.dict(os.environ, {'AGENT_DELIVERY_RESERVE_BYTES':'50'}), \
                patch.object(retention.shutil, 'disk_usage', side_effect=lambda path: low if old.path.exists() else high), \
                patch.object(retention, 'sweep', wraps=retention.sweep) as sweep:
            result = retention.ensure_reserve(self.repo, self.repo.data)
        self.assertEqual(result['free_bytes'], 100)
        self.assertEqual(result['deleted'][0]['reclaimed_bytes'], 98)
        self.assertFalse(old.path.exists())
        self.assertEqual(sweep.call_count, 1)
        self.assertEqual((external/'data').read_text(), 'keep')

    def test_lifecycle_deletions_are_reported_when_reserve_is_already_restored(self):
        old = self.run_record('one')
        self.run_record('two'); self.run_record('three')
        boundary = retention.CleanupBoundary(self.repo, 'active')
        high = SimpleNamespace(total=10000, free=100)
        with RepoLock(self.repo, 'active'), \
                patch.dict(os.environ, {'AGENT_DELIVERY_RESERVE_BYTES':'50'}), \
                patch.object(retention.shutil, 'disk_usage', return_value=high), \
                patch.object(retention, 'sweep', wraps=retention.sweep) as sweep:
            deleted = boundary.sweep()
            self.assertFalse(old.path.exists())
            result = retention.ensure_reserve(self.repo, self.repo.data, 'active', cleanup=boundary)
            self.assertEqual(sweep.call_count, 1)
        self.assertEqual(result['free_bytes'], 100)
        self.assertEqual(result['deleted'], deleted)
        self.assertEqual([r['run_id'] for r in deleted], ['one'])


class RetentionCLITests(unittest.TestCase):
    if __package__:
        from .test_agent_delivery import DeliveryTests as Fixtures
    else:
        from test_agent_delivery import DeliveryTests as Fixtures
    setUp = Fixtures.setUp
    cli = Fixtures.cli

    def cancel_record(self, name='cancelled'):
        from delivery.runner import new_state
        state = new_state(self.repo, copy.deepcopy(self.config), copy.deepcopy(self.task), name)
        state['status'] = 'FAILED'
        state['counters']['calls'] = 3
        return Journal.create(self.repo, state)

    def test_cancel_under_maintenance_lock_does_not_write_run(self):
        journal = self.cancel_record()
        before = {str(p): (p.read_bytes(), p.stat().st_mtime_ns)
                  for p in journal.path.rglob('*') if p.is_file()}
        with RepoLock(self.repo, 'maintenance'):
            code, _, error = self.cli('cancel', journal.path.name)
        self.assertEqual(code, 5, error)
        self.assertIn('BLOCKED', error)
        self.assertEqual(before, {str(p): (p.read_bytes(), p.stat().st_mtime_ns)
                                 for p in journal.path.rglob('*') if p.is_file()})

    def test_cancel_stale_read_after_removal_and_failed_audit_never_recreates_run(self):
        journal = self.cancel_record('race')
        retention.finalize(self.repo, 'race')
        original_load = Journal.load
        injected = False
        def load_then_remove(current):
            nonlocal injected
            state = original_load(current)
            if current.path == journal.path and not injected:
                injected = True
                with SQLiteStore(self.repo.data).connection(True) as db:
                    db.execute("CREATE TRIGGER fail_audit BEFORE UPDATE OF status ON deletion_intents BEGIN SELECT RAISE(ABORT,'full'); END")
                with self.assertRaisesRegex(DeliveryError, 'STORAGE_FAILED'):
                    retention.sweep(self.repo, keep_failed=0)
                self.assertFalse(journal.path.exists())
            return state
        with RepoLock(self.repo, 'maintenance'):
            with patch.object(Journal, 'load', new=load_then_remove):
                code, _, error = self.cli('cancel', 'race')
            self.assertEqual(code, 5, error)
            self.assertTrue(injected)
            self.assertFalse(journal.path.exists())
            with SQLiteStore(self.repo.data).connection(True) as db:
                self.assertEqual(db.execute("SELECT status FROM deletion_intents WHERE run_id='race'").fetchone()[0], 'pending')
                db.execute('DROP TRIGGER fail_audit')
            recovered = retention.recover(self.repo)
            self.assertEqual(recovered[0]['observed'], 'already-absent')
            self.assertEqual(retention.recover(self.repo), [])
        self.assertFalse(journal.path.exists())
        with patch.dict(os.environ, {'AGENT_DELIVERY_WORKER':''}):
            self.assertEqual(self.cli('resume', 'race')[0], 5)
        self.assertEqual(self.cli('cancel', 'race')[0], 5)
        self.assertFalse(journal.path.exists())

    def test_cancel_recovers_pending_deletion_before_loading_target(self):
        journal = self.cancel_record('gone')
        retention.finalize(self.repo, 'gone')
        with RepoLock(self.repo, 'maintenance'), patch.object(retention, 'finish_intent', side_effect=OSError('crash')):
            with self.assertRaises(OSError):
                retention.sweep(self.repo, keep_failed=0)
        code, _, error = self.cli('cancel', 'gone')
        self.assertEqual(code, 5, error)
        self.assertFalse(journal.path.exists())
        with SQLiteStore(self.repo.data).connection() as db:
            self.assertEqual(db.execute("SELECT status FROM deletion_intents WHERE run_id='gone'").fetchone()[0], 'complete')

    def test_cancel_rolls_back_hot_journal_under_lock_before_loading(self):
        journal = self.cancel_record('hot-cancel')
        with RepoLock(self.repo, 'maintenance'):
            crash_with_hot_journal(self.repo)
        code, _, error = self.cli('cancel', 'hot-cancel')
        self.assertEqual(code, 0, error)
        state = journal.load()
        self.assertEqual(state['status'], 'CANCELLED')
        self.assertNotIn('uncommitted', state)
        self.assertFalse((self.repo.data/'state.sqlite3-journal').exists())

    def test_cancel_rejects_replacement_after_advisory_read(self):
        from delivery import cli
        import shutil
        journal = self.cancel_record('replaced')
        lock = RepoLock(self.repo, 'maintenance')
        lock.__enter__()
        self.addCleanup(lock.__exit__, None, None, None)
        stop = cli.stop_for_cancel
        def replace(repo, run_id):
            expected = stop(repo, run_id)
            lock.__exit__(None, None, None)
            original = journal.path.with_name('original')
            journal.path.rename(original)
            shutil.copytree(original, journal.path)
            return expected
        with patch.object(cli, 'stop_for_cancel', side_effect=replace):
            code, _, error = self.cli('cancel', 'replaced')
        self.assertEqual(code, 5, error)
        self.assertIn('IDENTITY', error)
        self.assertEqual(journal.load()['status'], 'FAILED')
        self.assertFalse((journal.path/'cancel-request.json').exists())

    def active_cancel_runner(self, ignore_signal=False):
        journal = self.cancel_record('active-cancel')
        ready = self.root/'ready'
        script = '''import os, signal, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from delivery.config import Repository
from delivery.storage import Journal, RepoLock, identity
from delivery.runner import Runner, run_guarded
repo = Repository(Path(sys.argv[2]))
with RepoLock(repo, 'active-cancel'):
    journal = Journal(repo, 'active-cancel')
    state = journal.load()
    state.update(status='CHECK', runner_process={'pid':os.getpid(), 'start':identity(os.getpid())})
    journal.save(state)
    runner = Runner(repo, journal, state)
    def drive():
        if sys.argv[3] == 'ignore':
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        (repo.root/'ready').write_text('ready')
        time.sleep(60)
    runner.drive = drive
    run_guarded(runner)
'''
        process = subprocess.Popen([sys.executable, '-c', script,
            str(Path(__file__).resolve().parents[1]/'template/.agents/skills/delegate-change/scripts'),
            str(self.root), 'ignore' if ignore_signal else 'cooperate'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        def cleanup():
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=5)
        self.addCleanup(cleanup)
        deadline = time.monotonic() + 5
        while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertTrue(ready.exists(), 'runner failed to become ready')
        return journal, process

    def test_cancel_active_runner_checkpoints_and_commits_without_target_request(self):
        journal, process = self.active_cancel_runner()
        code, _, error = self.cli('cancel', 'active-cancel')
        self.assertEqual(code, 0, error)
        process.wait(timeout=5)
        state = journal.load()
        self.assertEqual(state['status'], 'CANCELLED')
        self.assertEqual(state['counters']['calls'], 3)
        self.assertFalse((journal.path/'cancel-request.json').exists())

    def test_cancel_slow_runner_is_bounded_and_does_not_write_target(self):
        journal, _ = self.active_cancel_runner(ignore_signal=True)
        before = journal.state_path.read_bytes()
        with patch('delivery.cli.time.monotonic', side_effect=[0, 6]):
            code, _, error = self.cli('cancel', 'active-cancel')
        self.assertEqual(code, 5, error)
        self.assertIn('Runner beendet sich noch', error)
        self.assertEqual(journal.state_path.read_bytes(), before)
        self.assertFalse((journal.path/'cancel-request.json').exists())

    def test_cancel_orphan_worker_can_release_execution_lock_guard(self):
        journal = self.cancel_record('orphan-cancel')
        process = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], start_new_session=True)
        def cleanup():
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
        self.addCleanup(cleanup)
        state = journal.load()
        state['active_process'] = {'pid':process.pid, 'start':identity(process.pid)}
        journal.save(state)
        # Record the dead runner's run ID, then expose its still-living child.
        (self.repo.data/'lock').write_text(json.dumps({'pid':0, 'start':'dead', 'run_id':'orphan-cancel'}))
        code, _, error = self.cli('cancel', 'orphan-cancel')
        self.assertEqual(code, 0, error)
        self.assertEqual(process.wait(timeout=5), -signal.SIGTERM)
        self.assertEqual(journal.load()['status'], 'CANCELLED')

    def test_preview_without_initialization_does_not_create_storage(self):
        self.assertFalse(self.repo.data.exists())
        code, output, error = self.cli('maintenance', 'preview')
        self.assertEqual(code, 0, error)
        self.assertEqual(json.loads(output)['status'], 'initialization-required')
        self.assertFalse(self.repo.data.exists())

    def test_preview_is_byte_and_mtime_preserving_and_busy_under_execution_lock(self):
        helper = RetentionTests(); helper.repo = self.repo
        helper.run_record('one')
        with RepoLock(self.repo, 'maintenance'): pass
        def storage():
            return {str(p): (p.read_bytes(), p.stat().st_mtime_ns) for p in self.repo.data.rglob('*') if p.is_file()}
        before = storage()
        code, output, error = self.cli('maintenance', 'preview')
        self.assertEqual(code, 0, error)
        self.assertEqual(json.loads(output)['status'], 'ready')
        self.assertEqual(before, storage())
        with RepoLock(self.repo, 'maintenance'):
            code, output, _ = self.cli('maintenance', 'cleanup')
            self.assertEqual(code, 5)
            self.assertEqual(json.loads(output)['status'], 'busy')

    def test_preview_reports_pending_recovery_without_mutation(self):
        helper = RetentionTests(); helper.repo = self.repo
        helper.interrupt_deletion()
        with RepoLock(self.repo, 'maintenance'): pass
        with patch.object(retention, 'recover') as recover:
            code, output, error = self.cli('maintenance', 'preview')
        self.assertEqual(code, 0, error)
        self.assertEqual(json.loads(output)['status'], 'recovery-required')
        recover.assert_not_called()

    def test_preview_reports_journal_recovery_without_opening_database(self):
        helper = RetentionTests(); helper.repo = self.repo
        helper.run_record('one')
        with RepoLock(self.repo, 'maintenance'): pass
        journal = self.repo.data/'state.sqlite3-journal'; journal.write_bytes(b'recovery required')
        before = journal.read_bytes()
        code, output, error = self.cli('maintenance', 'preview')
        self.assertEqual(code, 0, error)
        self.assertEqual(json.loads(output)['status'], 'recovery-required')
        self.assertEqual(journal.read_bytes(), before)

    def test_real_hot_journal_preview_is_unchanged_then_cleanup_recovers(self):
        helper = RetentionTests(); helper.repo = self.repo
        journal = helper.interrupt_deletion()
        with RepoLock(self.repo, 'interrupted'):
            pass
        crash_with_hot_journal(self.repo)
        def storage():
            return {str(p): (p.read_bytes(), p.stat().st_mtime_ns)
                    for p in self.repo.data.rglob('*') if p.is_file()}
        before = storage()
        code, output, error = self.cli('maintenance', 'preview')
        self.assertEqual(code, 0, error)
        self.assertEqual(json.loads(output)['status'], 'recovery-required')
        self.assertEqual(before, storage())
        code, output, error = self.cli('maintenance', 'cleanup')
        self.assertEqual(code, 0, error)
        self.assertEqual(json.loads(output)['status'], 'ready')
        self.assertFalse(journal.path.exists())

    def test_busy_lock_does_not_recover_hot_journal(self):
        helper = RetentionTests(); helper.repo = self.repo
        helper.run_record('busy')
        with RepoLock(self.repo, 'busy'):
            crash_with_hot_journal(self.repo)
            journal = self.repo.data/'state.sqlite3-journal'
            before = (journal.read_bytes(), journal.stat().st_mtime_ns)
            code, output, error = self.cli('maintenance', 'cleanup')
            self.assertEqual(code, 5, error)
            self.assertEqual(json.loads(output)['status'], 'busy')
            self.assertEqual(before, (journal.read_bytes(), journal.stat().st_mtime_ns))

    def test_deleted_run_resume_is_rejected_before_worker_launch(self):
        helper = RetentionTests(); helper.repo = self.repo
        helper.run_record('gone')
        with RepoLock(self.repo, 'maintenance'):
            retention.sweep(self.repo, keep_success=0)
        # This is a synthetic blocked-resume fixture; no worker can launch.
        with patch.dict(os.environ, {'AGENT_DELIVERY_WORKER':''}), patch('delivery.cli.run_guarded') as execute:
            code, _, error = self.cli('resume', 'gone')
        self.assertEqual(code, 5)
        self.assertIn('STORAGE_', error)
        execute.assert_not_called()

    def test_successful_completion_finalizes_but_active_run_remains_protected(self):
        if __package__:
            from .test_agent_delivery_verification import VerificationTests
        else:
            from test_agent_delivery_verification import VerificationTests
        fixture = VerificationTests(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
        (fixture.root/'value.txt').write_text('1\n')
        runner = fixture.runner(sqlite=True)
        fixture.finish(runner)
        self.assertIn('retention_finalized', runner.journal.load())
        self.assertFalse(retention.inventory(fixture.repo, 'test-run', keep_success=0)['candidates'])
        self.assertEqual(retention.inventory(fixture.repo, keep_success=0)['candidates'], ['test-run'])

    def test_runner_blocks_allocation_before_copy_and_retains_pressure(self):
        from delivery.runner import new_state, Runner
        if __package__:
            from .test_agent_delivery import FakeSandbox, FakeAdapters
        else:
            from test_agent_delivery import FakeSandbox, FakeAdapters
        state = new_state(self.repo, copy.deepcopy(self.config), copy.deepcopy(self.task), 'pressure')
        journal = Journal.create(self.repo, state)
        runner = Runner(self.repo, journal, state, FakeSandbox(), FakeAdapters('repair'))
        with patch.object(retention, 'ensure_reserve', side_effect=DeliveryError('DISK_PRESSURE: fixture', 5)), \
                patch('delivery.runner.copy_source') as copy_source:
            with self.assertRaisesRegex(DeliveryError, 'DISK_PRESSURE'):
                runner._invoke('implementer', copy.deepcopy(self.task))
        copy_source.assert_not_called()
        self.assertIn('disk_pressure', journal.load())
        with patch.object(retention, 'ensure_reserve', return_value={'free_bytes':100}):
            runner.storage_boundary(allocate=True)
        self.assertNotIn('disk_pressure', state)

    def test_guarded_disk_pressure_deletes_once_and_explicit_retry_rechecks(self):
        from delivery.runner import new_state, Runner, run_guarded
        if __package__:
            from .test_agent_delivery import FakeSandbox, FakeAdapters
        else:
            from test_agent_delivery import FakeSandbox, FakeAdapters
        helper = RetentionTests(); helper.repo = self.repo
        old = [helper.run_record('old'+str(i)) for i in range(4)]
        state = new_state(self.repo, copy.deepcopy(self.config), copy.deepcopy(self.task), 'pressure')
        journal = Journal.create(self.repo, state)
        runner = Runner(self.repo, journal, state, FakeSandbox(), FakeAdapters('repair'))
        low = SimpleNamespace(total=10000, free=2)
        with RepoLock(self.repo, 'pressure'), \
                patch.dict(os.environ, {'AGENT_DELIVERY_RESERVE_BYTES':'50'}), \
                patch.object(retention.shutil, 'disk_usage', return_value=low), \
                patch.object(retention, 'MAX_SWEEP_RUNS', 1), \
                patch.object(retention, 'sweep', wraps=retention.sweep) as sweep, \
                patch.object(runner, 'drive', side_effect=lambda: runner.storage_boundary(allocate=True)):
            result = run_guarded(runner)
            self.assertEqual(result['status'], 'BLOCKED')
            self.assertEqual(sweep.call_count, 1)
            self.assertEqual(runner.s['gate_invocations'], 0)
            removed = [j.path.name for j in old if not j.path.exists()]
            self.assertEqual(len(removed), 1)
            persisted = journal.load()
            pressure = json.loads(persisted['disk_pressure'].removeprefix('DISK_PRESSURE: ').split('; explicit')[0])
            self.assertEqual([r['run_id'] for r in pressure['deleted']], removed)
            self.assertEqual(persisted['reason'], persisted['disk_pressure'])
        high = SimpleNamespace(total=10000, free=100)
        def allocate_on_resume(resumed):
            resumed.storage_boundary(allocate=True)
            resumed.save()
        with patch.dict(os.environ, {'AGENT_DELIVERY_RESERVE_BYTES':'50', 'AGENT_DELIVERY_WORKER':''}), \
                patch.object(retention.shutil, 'disk_usage', return_value=high), \
                patch.object(retention, 'ensure_reserve', wraps=retention.ensure_reserve) as reserve, \
                patch.object(Runner, 'preflight'), patch.object(Runner, 'drive', new=allocate_on_resume):
            # Exercise the CLI's load/prepare/guard path without launching work.
            code, output, error = self.cli('resume', 'pressure')
            self.assertEqual(code, 5, error)  # Supervision remains required.
            self.assertEqual(json.loads(output)['status'], 'NEEDS_SUPERVISOR')
            reserve.assert_called_once()
            resumed = journal.load()
            self.assertNotIn('disk_pressure', resumed)
            self.assertEqual(resumed['storage_reserve']['free_bytes'], 100)
            self.assertEqual(resumed['gate_invocations'], 0)

    def test_cli_pressure_resume_bounds_sweep_and_persists_actual_deletions(self):
        self.assert_cli_pressure_resume(previous_pressure=True)

    def test_cli_first_pressure_resume_shares_one_sweep_across_lifecycle_boundaries(self):
        self.assert_cli_pressure_resume(previous_pressure=False)

    def assert_cli_pressure_resume(self, previous_pressure):
        from delivery.runner import Runner
        if __package__:
            from .test_agent_delivery_verification import VerificationTests
        else:
            from test_agent_delivery_verification import VerificationTests
        fixture = VerificationTests(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
        (fixture.root/'value.txt').write_text('1\n')
        runner = fixture.runner(sqlite=True)
        runner.c['execution']['mode'] = 'direct'
        helper = RetentionTests(); helper.repo = fixture.repo
        old = [helper.run_record('old'+str(i)) for i in range(8)]
        runner.s.update(status='BLOCKED',
                        next_phase='FINAL_VERIFY', final_snapshot=runner.s['snapshot'], final_context=True,
                        final_review_inputs={'gate':runner.s['baseline']})
        if previous_pressure:
            runner.s['disk_pressure'] = 'DISK_PRESSURE: previous failure'
        runner.save()
        decision = runner.journal.path/'resume-decision.json'
        decision.write_text(json.dumps({'action':'continue', 'snapshot':runner.s['snapshot'],
                                        'reason':'Explicit retry after disk pressure'}))
        low = SimpleNamespace(total=10000, free=2)
        with patch.dict(os.environ, {'AGENT_DELIVERY_RESERVE_BYTES':'50', 'AGENT_DELIVERY_WORKER':''}), \
                patch.object(retention.shutil, 'disk_usage', return_value=low), \
                patch.object(retention, 'MAX_SWEEP_RUNS', 1), \
                patch.object(retention, 'sweep', wraps=retention.sweep) as sweep, \
                patch.object(Runner, 'preflight'):
            # Real CLI prepare, decision, drive, allocation and failure transition.
            for _ in range(2):
                previous = {j.path.name for j in old if not j.path.exists()}
                sweep.reset_mock()
                code, output, error = fixture.cli('resume', 'test-run', '--decision', str(decision))
                self.assertEqual(code, 5, error)
                self.assertEqual(json.loads(output)['status'], 'BLOCKED')
                self.assertEqual(sweep.call_count, 1)
                removed = {j.path.name for j in old if not j.path.exists()}
                self.assertEqual(len(removed - previous), 1)
                saved = runner.journal.load()
                pressure = json.loads(saved['disk_pressure'].removeprefix('DISK_PRESSURE: ').split('; explicit')[0])
                self.assertEqual({r['run_id'] for r in pressure['deleted']}, removed - previous)
                self.assertEqual(saved['reason'], saved['disk_pressure'])
                self.assertEqual(saved['gate_invocations'], 0)
                self.assertEqual(saved['counters']['calls'], 0)
            high = SimpleNamespace(total=10000, free=100)
            with patch.object(retention.shutil, 'disk_usage', return_value=high), \
                    patch.object(retention, 'ensure_reserve', wraps=retention.ensure_reserve) as reserve:
                code, output, error = fixture.cli('resume', 'test-run', '--decision', str(decision))
            self.assertEqual(code, 0, error)
            self.assertEqual(json.loads(output)['status'], 'PASSED')
            reserve.assert_called_once()
            saved = runner.journal.load()
            self.assertNotIn('disk_pressure', saved)
            self.assertEqual(saved['storage_reserve']['free_bytes'], 100)
            self.assertEqual(saved['gate_invocations'], 1)

    def test_active_check_storage_exhaustion_retains_run_and_does_not_sweep(self):
        from delivery.runner import new_state, Runner
        from delivery.evidence import Evidence
        if __package__:
            from .test_agent_delivery import FakeSandbox, FakeAdapters
        else:
            from test_agent_delivery import FakeSandbox, FakeAdapters
        config = copy.deepcopy(self.config)
        config['verification']['checks'] = [{'id':'disk', 'program':sys.executable, 'args':['-c','print("bytes")'],
            'cwd':'.','required':True,'timeout_minutes':1}]
        state = new_state(self.repo, config, copy.deepcopy(self.task), 'check-full')
        journal = Journal.create(self.repo, state)
        runner = Runner(self.repo, journal, state, FakeSandbox(), FakeAdapters('repair'))
        def exhaust(capture, name, chunk):
            capture.error = 'evidence-storage-error'
            return False
        with patch.object(retention, 'ensure_reserve', return_value={}), \
                patch.object(retention, 'sweep') as sweep, patch.object(Evidence, 'append', new=exhaust):
            self.assertFalse(runner.checks())
            sweep.assert_not_called()
        self.assertEqual(state['checks'][0]['execution_status'], 'evidence-storage-error')
        self.assertEqual(state['gate_invocations'], 0)
        self.assertEqual(len(state['checks']), 1)
        self.assertTrue(journal.path.exists())
        self.assertFalse(retention.inventory(self.repo, keep_success=0)['candidates'])
