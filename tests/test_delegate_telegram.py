"""Observable transport behavior without Telegram credentials or provider calls."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'template/.agents/skills/delegate-change/scripts/delegate-telegram.py'
spec = importlib.util.spec_from_file_location('telegram_bridge', SCRIPT)
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)
THREAD = '00000000-0000-0000-0000-000000000001'
OTHER = '00000000-0000-0000-0000-000000000002'


class TelegramTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.project = Path(self.temporary.name)
        self.state = self.project / 'state'
        self.store = bridge.Store(self.project, self.state)
        self.addCleanup(self.store.close)
        self.store.bind(THREAD, 12, 13, 'fixture-bot')
        self.binding = self.store.active(THREAD)

    def update(self, identifier=1, text='Bitte weiter; $(false)\nund /pause später', **fields):
        message = {'chat': {'id': 12, 'type': 'private'}, 'from': {'id': 13},
                   'date': int(time.time()), 'text': text}
        message.update(fields)
        return {'update_id': identifier, 'message': message}

    def receive(self, *updates):
        self.store.receive(self.binding, updates or [self.update()])
        return self.store.status(self.binding)['inbox']

    def test_free_text_durable_deduplicated_and_acknowledged_only_after_claim(self):
        self.receive(self.update(), self.update())
        self.assertEqual(self.store.offset('fixture-bot'), 2)
        reopened = bridge.Store(self.project, self.state)
        self.addCleanup(reopened.close)
        rows = reopened.status(self.binding)['inbox']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['state'], 'pending')
        claim = reopened.claim(self.binding, rows[0]['id'])
        self.assertEqual(claim['text'], self.update()['message']['text'])
        with self.assertRaises(bridge.BridgeError):
            self.store.claim(self.binding, rows[0]['id'])
        with self.assertRaises(bridge.BridgeError):
            self.store.ack(self.binding, claim['id'], 'wrong-claim')
        reopened.ack(self.binding, claim['id'], claim['claim'])
        self.assertEqual(self.store.status(self.binding)['inbox'][0]['state'], 'handled')
        self.assertEqual(self.store.status(self.binding)['outbox'][0]['state'], 'pending')

    def test_foreign_sender_group_old_message_and_nontext_never_become_instructions(self):
        self.receive(self.update(1, **{'from': {'id': 99}}),
                     self.update(2, chat={'id': 12, 'type': 'group'}),
                     self.update(3, chat={'id': 99, 'type': 'private'}),
                     self.update(4, date=self.binding['created'] - 1),
                     self.update(5, text=None))
        self.assertEqual(self.store.status(self.binding)['inbox'], [])
        self.assertEqual(self.store.offset('fixture-bot'), 6)

    def test_session_boundary_preserves_old_messages_and_refuses_stale_receive(self):
        old = self.receive()[0]
        self.store.bind(OTHER, 12, 13, 'fixture-bot')
        active = self.store.active(OTHER)
        self.assertEqual(self.store.status(active)['inbox'], [])
        self.assertEqual(self.store.status(active)['older_open'], 1)
        with self.assertRaises(bridge.BridgeError):
            self.store.active(THREAD)
        with self.assertRaises(bridge.BridgeError):
            self.store.receive(self.binding, [self.update(2)])
        with self.assertRaises(bridge.BridgeError):
            self.store.claim(active, old['id'])
        self.assertEqual(self.store.offset('fixture-bot'), 2)

    def test_queue_uses_same_thread_project_and_codex_home_never_free_text(self):
        identifier = self.receive()[0]['id']
        with patch.object(bridge.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', 'resume unavailable')) as run:
            bridge.notify(self.store, self.binding)
        args = run.call_args.args[0]
        self.assertEqual(args[:4], ['codex', 'queue', '--thread', THREAD])
        self.assertEqual(args[-3:], ['--resume', '-C', str(self.project)])
        self.assertIn(identifier, args[5])
        self.assertNotIn('$(false)', args[5])
        self.assertEqual(run.call_args.kwargs['env']['CODEX_HOME'], self.binding['codex_home'])
        self.assertNotIn('timeout', run.call_args.kwargs)
        row = self.store.status(self.binding)['inbox'][0]
        self.assertEqual(row['state'], 'notified')
        self.assertIn('unbestätigt', row['error'])
        with patch.object(bridge.subprocess, 'run') as second:
            bridge.notify(self.store, self.binding)
            second.assert_not_called()
        self.assertEqual(self.store.claim(self.binding, identifier)['id'], identifier)

    def test_failed_queue_stays_pending_and_can_be_retried(self):
        self.receive()
        with patch.object(bridge.subprocess, 'run', side_effect=OSError('private details')):
            bridge.notify(self.store, self.binding)
        self.assertEqual(self.store.status(self.binding)['inbox'][0]['state'], 'pending')
        with patch.object(bridge.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')):
            bridge.notify(self.store, self.binding)
        self.assertEqual(self.store.status(self.binding)['inbox'][0]['state'], 'notified')

    def test_interrupted_queue_requires_explicit_reconciliation(self):
        identifier = self.receive()[0]['id']
        with patch.object(bridge.subprocess, 'run', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                bridge.notify(self.store, self.binding)
        self.assertEqual(self.store.status(self.binding)['inbox'][0]['state'], 'notifying')
        with patch.object(bridge.subprocess, 'run') as run:
            bridge.notify(self.store, self.binding)
            run.assert_not_called()
        self.store.retry(self.binding, identifier, 'inbox')
        self.assertEqual(self.store.status(self.binding)['inbox'][0]['state'], 'pending')

    def test_status_outbox_survives_transport_failure_and_restart(self):
        claim = self.store.claim(self.binding, self.receive()[0]['id'])
        self.store.ack(self.binding, claim['id'], claim['claim'])
        with self.assertRaises(bridge.BridgeError):
            bridge.flush(self.store, self.binding, 'fake', api=lambda *args: (_ for _ in ()).throw(bridge.BridgeError('offline')))
        self.assertEqual(self.store.status(self.binding)['outbox'][0]['state'], 'pending')
        sent = []
        bridge.flush(self.store, self.binding, 'fake', api=lambda *args: sent.append(args))
        self.assertEqual(sent[0][2]['chat_id'], 12)
        self.assertEqual(self.store.status(self.binding)['outbox'][0]['state'], 'sent')

    def test_interrupted_send_is_visible_without_automatic_duplicate(self):
        claim = self.store.claim(self.binding, self.receive()[0]['id'])
        self.store.ack(self.binding, claim['id'], claim['claim'])
        with self.assertRaises(KeyboardInterrupt):
            bridge.flush(self.store, self.binding, 'fake', api=lambda *args: (_ for _ in ()).throw(KeyboardInterrupt()))
        sent = []
        bridge.flush(self.store, self.binding, 'fake', api=lambda *args: sent.append(args))
        self.assertEqual(sent, [])
        row = self.store.status(self.binding)['outbox'][0]
        self.assertEqual(row['state'], 'sending')
        self.store.retry(self.binding, row['id'], 'outbox')
        bridge.flush(self.store, self.binding, 'fake', api=lambda *args: sent.append(args))
        self.assertEqual(len(sent), 1)

    def test_project_identity_and_private_permissions(self):
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.state / 'transport.sqlite3').stat().st_mode & 0o777, 0o600)
        with self.assertRaises(bridge.BridgeError):
            bridge.Store(self.project / 'another', self.state)

    def test_failed_bind_keeps_existing_binding_and_sanitizes_token(self):
        with patch.dict(os.environ, {'AGENT_DELIVERY_TELEGRAM_TOKEN': 'SECRET-TOKEN'}), \
                patch.object(bridge.urllib.request, 'urlopen', side_effect=OSError('https://api.telegram.org/botSECRET-TOKEN/')), \
                patch('sys.stderr') as output:
            result = bridge.main(['--project', str(self.project), '--state', str(self.state),
                                  'bind', '--thread', OTHER, '--chat', '12', '--user', '13'])
        self.assertEqual(result, 1)
        self.assertNotIn('SECRET-TOKEN', str(output.write.call_args_list))
        self.assertEqual(self.store.active(THREAD)['id'], self.binding['id'])

    def test_receiver_lock_is_exclusive_across_processes(self):
        source = '''import importlib.util,sys
s=importlib.util.spec_from_file_location('b',sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
try:
    with m.receiver_lock(sys.argv[2]): pass
except m.BridgeError: sys.exit(9)
'''
        with patch.object(bridge.Path, 'home', return_value=self.project), bridge.receiver_lock('test-key'):
            env = dict(os.environ, HOME=str(self.project))
            result = subprocess.run([sys.executable, '-c', source, str(SCRIPT), 'test-key'], env=env, capture_output=True)
        self.assertEqual(result.returncode, 9, result.stderr)

    def test_two_processes_claim_exactly_once(self):
        identifier = self.receive()[0]['id']
        source = '''import importlib.util,sys,time
from pathlib import Path
s=importlib.util.spec_from_file_location('b',sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
store=m.Store(sys.argv[2],sys.argv[3]);binding=store.active(sys.argv[4])
print('ready',flush=True);sys.stdin.readline()
try:
    store.claim(binding,sys.argv[5]); print('claimed')
except m.BridgeError: print('rejected')
finally: store.close()
'''
        processes = [subprocess.Popen([sys.executable, '-c', source, str(SCRIPT), str(self.project), str(self.state), THREAD, identifier],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
        for process in processes:
            self.assertEqual(process.stdout.readline().strip(), 'ready')
        for process in processes:
            process.stdin.write('go\n')
            process.stdin.flush()
        output = [process.communicate()[0].strip() for process in processes]
        self.assertEqual(sorted(output), ['claimed', 'rejected'])
        self.assertTrue(all(process.returncode == 0 for process in processes))

    def snapshot(self):
        return {table: [tuple(row) for row in self.store.db.execute('SELECT * FROM ' + table)]
                for table in ('bindings', 'cursors', 'inbox', 'outbox')}

    def test_adopt_preserves_all_data_and_is_idempotent(self):
        self.receive(self.update(1), self.update(2), self.update(3))
        rows = self.store.status(self.binding)['inbox']
        claim = self.store.claim(self.binding, rows[0]['id'])
        with patch.object(bridge.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')):
            bridge.notify(self.store, self.binding)
        outgoing = self.store.send(self.binding, 'Status bleibt erhalten')
        with self.store.db:
            self.store.db.execute("UPDATE outbox SET state='sending' WHERE id=?", (outgoing,))
        before = self.snapshot()
        active = self.store.adopt(OTHER, 'fixture-bot')
        after = self.snapshot()
        expected = dict(self.binding, thread=OTHER)
        self.assertEqual(active, expected)
        self.assertEqual(after['bindings'][0], tuple(expected.values()))
        for table in ('cursors', 'inbox', 'outbox'):
            self.assertEqual(after[table], before[table])
        self.assertEqual(self.store.status(active)['older_open'], 0)
        self.assertEqual(self.store.adopt(OTHER, 'fixture-bot'), active)
        self.assertEqual(self.snapshot(), after)
        # Reconciled existing claims remain ackable, notified messages claimable.
        self.store.ack(active, claim['id'], claim['claim'])
        self.assertEqual(self.store.claim(active, rows[1]['id'])['id'], rows[1]['id'])

    def test_adopt_rejects_cached_old_supervisor_operations_without_mutation(self):
        identifier = self.receive()[0]['id']
        claim = self.store.claim(self.binding, identifier)
        self.store.adopt(OTHER, 'fixture-bot')
        before = self.snapshot()
        operations = [lambda: self.store.active(THREAD),
                      lambda: self.store.status(self.binding),
                      lambda: self.store.receive(self.binding, [self.update(2)]),
                      lambda: self.store.claim(self.binding, identifier),
                      lambda: self.store.ack(self.binding, identifier, claim['claim']),
                      lambda: self.store.retry(self.binding, identifier, 'inbox'),
                      lambda: self.store.send(self.binding, 'stale'),
                      lambda: bridge.notify(self.store, self.binding),
                      lambda: bridge.flush(self.store, self.binding, 'fake')]
        for operation in operations:
            with self.subTest(operation=operation), self.assertRaises(bridge.BridgeError):
                operation()
            self.assertEqual(self.snapshot(), before)

    def test_adopt_wrong_bot_profile_or_busy_locks_keeps_binding_unchanged(self):
        before = self.snapshot()
        with self.assertRaises(bridge.BridgeError):
            self.store.adopt(OTHER, 'different-bot')
        with patch.dict(os.environ, {'CODEX_HOME': str(self.project / 'other-profile')}):
            with self.assertRaises(bridge.BridgeError):
                self.store.adopt(OTHER, 'fixture-bot')
        for key in (bridge.bot_key('project:' + self.store.project), 'fixture-bot'):
            with bridge.receiver_lock(key):
                with self.assertRaises(bridge.BridgeError):
                    self.store.adopt(OTHER, 'fixture-bot')
            self.assertEqual(self.snapshot(), before)

    def test_adopt_cli_checks_identity_and_only_requires_thread(self):
        key = bridge.bot_key('fixture-token')
        self.store.bind(THREAD, 12, 13, key)
        command = ['--project', str(self.project), '--state', str(self.state),
                   'adopt', '--thread', OTHER]
        before = self.snapshot()
        with patch.dict(os.environ, {'AGENT_DELIVERY_TELEGRAM_TOKEN': 'fixture-token'}), \
                patch.object(bridge, 'telegram', return_value={'is_bot': False}) as api, \
                patch('sys.stderr'):
            self.assertEqual(bridge.main(command), 1)
            api.assert_called_once_with('fixture-token', 'getMe', {})
        self.assertEqual(self.snapshot(), before)
        for value, response in (('', {'is_bot': True}),
                                ('different-token', {'is_bot': True}),
                                ('fixture-token', bridge.BridgeError('offline'))):
            with self.subTest(value=value), \
                    patch.dict(os.environ, {'AGENT_DELIVERY_TELEGRAM_TOKEN': value}), \
                    patch.object(bridge, 'telegram', side_effect=(response if isinstance(response, Exception)
                                                                 else lambda *args: response)), \
                    patch('sys.stderr'):
                self.assertEqual(bridge.main(command), 1)
            self.assertEqual(self.snapshot(), before)
        with patch.dict(os.environ, {'AGENT_DELIVERY_TELEGRAM_TOKEN': 'fixture-token'}), \
                patch.object(bridge, 'telegram', return_value={'is_bot': True}), \
                patch('sys.stdout'):
            self.assertEqual(bridge.main(command), 0)
        self.assertEqual(self.store.active(OTHER)['id'], before['bindings'][-1][0])

    def test_stale_receiver_start_exits_and_releases_both_locks(self):
        key = bridge.bot_key('fixture-token')
        command = ['--project', str(self.project), '--state', str(self.state),
                   'serve', '--thread', THREAD]
        for change in ('adopt', 'bind'):
            with self.subTest(change=change):
                self.store.bind(THREAD, 12, 13, key)

                def change_binding_before_lock():
                    if change == 'adopt':
                        self.store.adopt(OTHER, key)
                    else:
                        self.store.bind(THREAD, 12, 13, key)
                    return 'fixture-token'

                with patch.object(bridge, 'token', side_effect=change_binding_before_lock), \
                        patch.object(bridge, 'telegram') as api, \
                        patch.object(bridge.time, 'sleep', side_effect=AssertionError('stale receiver retried')) as sleep, \
                        patch('sys.stderr'):
                    self.assertEqual(bridge.main(command), 1)
                api.assert_not_called()
                sleep.assert_not_called()
                with bridge.receiver_lock(bridge.bot_key('project:' + self.store.project)), \
                        bridge.receiver_lock(key):
                    pass
                # A replacement receiver can run on the surviving binding.
                active = self.store.active()
                with patch.object(bridge, 'token', return_value='fixture-token'), \
                        patch.object(bridge, 'telegram', return_value=[]) as api, \
                        patch('sys.stdout'):
                    replacement = command[:-1] + [active['thread'], '--once']
                    self.assertEqual(bridge.main(replacement), 0)
                    self.assertEqual(api.call_args.args[1], 'getUpdates')

    def test_receiver_still_retries_transient_transport_failure(self):
        self.store.bind(THREAD, 12, 13, bridge.bot_key('fixture-token'))
        with patch.object(bridge, 'token', return_value='fixture-token'), \
                patch.object(bridge, 'telegram', side_effect=[bridge.BridgeError('offline'), KeyboardInterrupt]) as api, \
                patch.object(bridge.time, 'sleep') as sleep, patch('sys.stderr'):
            with self.assertRaises(KeyboardInterrupt):
                bridge.main(['--project', str(self.project), '--state', str(self.state),
                             'serve', '--thread', THREAD])
        self.assertEqual(api.call_count, 2)
        sleep.assert_called_once_with(2)

    def test_offset_recovers_after_long_inactivity_without_duplicate_instructions(self):
        self.receive(self.update(1000))
        with self.store.db:
            self.store.db.execute('UPDATE cursors SET polled=?', (int(time.time()) - 7 * 86400,))
        self.assertEqual(self.store.offset('fixture-bot'), 0)
        self.receive(self.update(1000), self.update(2))
        self.assertEqual(len(self.store.status(self.binding)['inbox']), 2)

    def test_empty_polls_across_eight_days_allow_lower_update_id_and_keep_deduplication(self):
        started = self.binding['created']
        with patch.object(bridge.time, 'time', return_value=started):
            self.receive(self.update(1000))
        # An always-running receiver must expire the cursor even though every
        # transport poll succeeds. Poll hourly across more than Telegram's week.
        for hour in range(1, 8 * 24 + 1):
            with patch.object(bridge.time, 'time', return_value=started + hour * 3600):
                self.store.receive(self.binding, [])
                self.assertEqual(self.store.offset('fixture-bot'),
                                 1001 if hour < 6 * 24 else 0)
        with patch.object(bridge.time, 'time', return_value=started + 8 * 86400):
            self.receive(self.update(2, text='stop'))
            self.assertEqual(self.store.offset('fixture-bot'), 3)
            self.receive(self.update(2, text='stop'))
            self.assertEqual(self.store.offset('fixture-bot'), 3)
            rows = self.store.status(self.binding)['inbox']
            self.assertEqual(len(rows), 2)
            self.assertEqual(self.store.claim(self.binding, rows[1]['id'])['text'], 'stop')


if __name__ == '__main__':
    unittest.main()
