"""Channel races, authorization, durable waiting and independent digest delivery."""
import concurrent.futures
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'template/.agents/skills/delegate-change/scripts'))
from delivery.dialog import Mailbox, Telegram, incoming, flush, wait, command
from delivery.config import DeliveryError, atomic_json, read_json
from delivery.cli import parser


class FakeAPI:
    def __init__(self):
        self.sent = []

    def send(self, chat, text):
        self.sent.append((chat, text))


class DialogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.box = Mailbox(Path(self.temp.name))
        with patch('delivery.dialog.time.time', return_value=time.time() - 2):
            self.session = self.box.open_session()
        self.api = FakeAPI()
        self.update_id = 0

    def receive(self, text, user=7, chat=7):
        self.update_id += 1
        incoming(self.box, {'update_id': self.update_id, 'message': {'text': text, 'date': int(time.time()),
                 'chat': {'id': chat, 'type': 'private'}, 'from': {'id': user}}})

    def pair(self):
        with self.box.edit() as s:
            s.update(code='secret', code_until=time.time() + 600)
        self.receive('/start secret')

    def test_first_complete_answer_wins_across_channels_and_restart(self):
        q = self.box.ask('run', 'Question', ['One', 'Two'])
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            answers = list(pool.map(lambda source: self.box.answer(q['id'], '2 extra', source), ['CLI', 'Telegram']))
        self.assertEqual(sorted(answers), [False, True])
        answer = wait(Mailbox(Path(self.temp.name)), q['id'])
        self.assertEqual((answer['option'], answer['guidance']), (2, 'extra'))
        self.assertFalse(self.box.answer(q['id'], '1', 'CLI'))

    def test_invalid_reply_keeps_question_open(self):
        q = self.box.ask('run', 'Question', ['One'])
        for value in ('', 'abc', '0', '3', '2'):
            with self.assertRaises(DeliveryError):
                self.box.answer(q['id'], value, 'CLI')
        self.assertTrue(self.box.answer(q['id'], '2 Different instruction', 'CLI'))

    def test_pairing_and_unauthorized_commands(self):
        self.pair()
        self.receive('/tools 5', user=8)
        with self.box.edit() as s:
            self.assertEqual(s['interval'], 0)
        q = self.box.ask('run', 'Question', ['One'])
        self.receive('/answer ' + q['id'] + ' 1', user=8)
        with self.box.edit() as s:
            self.assertIsNone(s['questions'][q['id']]['answer'])
        self.receive('/answer ' + q['id'] + ' 1 extra')
        self.assertEqual(wait(self.box, q['id'])['guidance'], 'extra')

    def test_digest_timer_and_fixed_events_are_independent(self):
        self.pair()
        self.receive('/tools 5')
        self.box.event('Started')
        self.box.event('Tool result', tool=True)
        with self.box.edit() as s:
            start = s['last_digest']
        flush(self.box, self.api, start + 299)
        self.assertTrue(any(text == 'Started' for _, text in self.api.sent))
        self.assertFalse(any('Tool result' in text for _, text in self.api.sent))
        flush(self.box, self.api, start + 300)
        self.assertTrue(any('Tool result' in text for _, text in self.api.sent))
        self.receive('/tools off')
        self.box.event('Ignored tool', tool=True)
        self.box.event('Finished')
        flush(self.box, self.api, start + 999)
        self.assertTrue(any(text == 'Finished' for _, text in self.api.sent))
        self.assertFalse(any('Ignored tool' in text for _, text in self.api.sent))

    def test_failed_delivery_retains_queue_and_stale_question_is_marked(self):
        self.pair()
        q = self.box.ask('run', 'Question', ['One'])
        with patch.object(self.api, 'send', side_effect=DeliveryError('offline')):
            with self.assertRaises(DeliveryError):
                flush(self.box, self.api)
        self.box.answer(q['id'], '1', 'CLI')
        flush(self.box, self.api)
        self.assertTrue(any('hinfällig' in text for _, text in self.api.sent))
        with self.box.edit() as s:
            self.assertEqual(s['outbox'], [])

    def test_wait_with_closed_stdin_survives_until_answer(self):
        q = self.box.ask('run', 'Question', ['One'])
        with patch('sys.stdin.isatty', return_value=False):
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                future = pool.submit(wait, self.box, q['id'])
                time.sleep(.05)
                self.assertFalse(future.done())
                self.box.answer(q['id'], '1', 'Telegram')
                self.assertEqual(future.result(timeout=2)['source'], 'Telegram')

    def test_token_is_not_leaked_in_network_errors(self):
        with patch('urllib.request.urlopen', side_effect=OSError('secret-token')):
            with self.assertRaises(DeliveryError) as error:
                Telegram('secret-token').call('getUpdates')
        self.assertNotIn('secret-token', str(error.exception))

    def test_no_token_never_contacts_telegram(self):
        from types import SimpleNamespace
        with patch.dict('os.environ', {}, clear=True), patch.object(Telegram, 'call') as call:
            with self.assertRaises(DeliveryError):
                command(SimpleNamespace(data=Path(self.temp.name)),
                        SimpleNamespace(dialog_operation='serve'))
            call.assert_not_called()

    def test_expired_pairing_and_unicode_message_are_ignored(self):
        with self.box.edit() as s:
            s.update(code='secret', code_until=time.time() - 1)
        self.receive('/start secret')
        with self.box.edit() as s:
            self.assertNotIn('pair', s)
            s['code_until'] = time.time() + 600
        self.receive('私')
        with self.box.edit() as s:
            self.assertNotIn('pair', s)

    def test_replayed_tool_command_preserves_buffer_timer_and_ack_after_restart(self):
        self.pair()
        update = {'update_id': 20, 'message': {'text': '/tools 5',
                  'chat': {'id': 7, 'type': 'private'}, 'from': {'id': 7}}}
        incoming(self.box, update)
        with patch.object(self.api, 'send', side_effect=DeliveryError('offline')):
            with self.assertRaises(DeliveryError):
                flush(self.box, self.api)
        self.box.event('Completed tool', tool=True)
        with self.box.edit() as s:
            original = s.copy()
        restarted = Mailbox(Path(self.temp.name))
        with patch('delivery.dialog.time.time', return_value=time.time() + 100):
            incoming(restarted, update)
        with restarted.edit() as s:
            self.assertEqual(s, original)
            self.assertEqual(s['offset'], 21)
        flush(restarted, self.api)
        self.assertEqual(sum(text == 'Tool-Intervall: 5' for _, text in self.api.sent), 1)

    def test_serve_receives_answer_despite_repeated_outbound_failure(self):
        from types import SimpleNamespace
        self.pair()
        q = self.box.ask('run', 'Question', ['One'])
        update = {'update_id': 30, 'message': {'text': '/answer ' + q['id'] + ' 1 extra',
                  'chat': {'id': 7, 'type': 'private'}, 'from': {'id': 7}}}
        api = Mock()
        api.send.side_effect = DeliveryError('outbound unavailable')
        api.call.side_effect = [[update], KeyboardInterrupt]
        with patch.dict('os.environ', {'AGENT_DELIVERY_TELEGRAM_TOKEN': 'test'}), \
                patch('delivery.dialog.Telegram', return_value=api), \
                patch('sys.stderr'):
            with self.assertRaises(KeyboardInterrupt):
                command(SimpleNamespace(data=Path(self.temp.name)), SimpleNamespace(dialog_operation='serve'))
        self.assertEqual(wait(self.box, q['id'])['guidance'], 'extra')
        self.assertEqual(api.call.call_count, 2)
        self.assertGreaterEqual(api.send.call_count, 2)
        with self.box.edit() as s:
            self.assertEqual(s['offset'], 31)
            self.assertTrue(s['outbox'])

    def test_answer_and_ack_commit_with_cursor_only_once(self):
        self.pair()
        q = self.box.ask('run', 'Question', ['One'])
        update = {'update_id': 40, 'message': {'text': '/answer ' + q['id'] + ' 1',
                  'chat': {'id': 7, 'type': 'private'}, 'from': {'id': 7}}}
        incoming(self.box, update)
        with self.box.edit() as s:
            original = s.copy()
        incoming(self.box, update)
        with self.box.edit() as s:
            self.assertEqual(s, original)
            self.assertEqual(s['offset'], 41)
            self.assertEqual(s['questions'][q['id']]['answer']['option'], 1)
            self.assertEqual(sum(e['text'] == 'Antwort angenommen.' for e in s['outbox']), 1)

    def test_lower_id_after_idle_is_accepted_without_replaying_old_commands(self):
        self.pair()
        old = {'update_id': 1000000, 'message': {'date': 100, 'text': '/tools 5',
               'chat': {'id': 7, 'type': 'private'}, 'from': {'id': 7}}}
        with patch('delivery.dialog.time.time', return_value=time.time() - 8 * 86400):
            incoming(self.box, old)
        q = self.box.ask('run', 'Question', ['One'])
        fresh = {'update_id': 500000, 'message': {'date': int(time.time()),
                 'text': '/answer ' + q['id'] + ' 1 extra',
                 'chat': {'id': 7, 'type': 'private'}, 'from': {'id': 7}}}
        restarted = Mailbox(Path(self.temp.name))
        incoming(restarted, fresh)
        self.assertEqual(wait(restarted, q['id'])['guidance'], 'extra')
        self.box.event('Preserved tool', tool=True)
        with self.box.edit() as s:
            original = s.copy()
        incoming(restarted, old)
        incoming(restarted, fresh)
        with self.box.edit() as s:
            self.assertEqual(s, original)
            self.assertEqual(s['offset'], 500001)

    def test_sequence_can_reuse_an_id_for_a_different_message(self):
        self.pair()
        old = {'update_id': 20, 'message': {'message_id': 1, 'date': 100, 'text': '/tools 5',
               'chat': {'id': 7, 'type': 'private'}, 'from': {'id': 7}}}
        incoming(self.box, old)
        fresh = {'update_id': 20, 'message': dict(old['message'], message_id=2,
                 date=int(time.time()), text='/tools 10')}
        incoming(self.box, fresh)
        incoming(self.box, old)
        with self.box.edit() as s:
            self.assertEqual(s['interval'], 10)

    def test_receiver_rediscovers_lower_sequence_after_idle_then_acknowledges(self):
        from types import SimpleNamespace
        self.pair()
        with self.box.edit() as s:
            s.update(offset=1000001, last_update_at=time.time() - 8 * 86400)
        q = self.box.ask('run', 'Question', ['One'])
        update = {'update_id': 500000, 'message': {'date': int(time.time()),
                  'text': '/answer ' + q['id'] + ' 1',
                  'chat': {'id': 7, 'type': 'private'}, 'from': {'id': 7}}}
        api = Mock()
        def poll(method, **kwargs):
            self.assertEqual(method, 'getUpdates')
            if api.call.call_count == 1:
                self.assertEqual(kwargs['offset'], 0)
                return [update]
            self.assertEqual(kwargs['offset'], 500001)
            raise KeyboardInterrupt
        api.call.side_effect = poll
        with patch.dict('os.environ', {'AGENT_DELIVERY_TELEGRAM_TOKEN': 'test'}), \
                patch('delivery.dialog.Telegram', return_value=api):
            with self.assertRaises(KeyboardInterrupt):
                command(SimpleNamespace(data=Path(self.temp.name)), SimpleNamespace(dialog_operation='serve'))
        self.assertEqual(api.call.call_count, 2)
        self.assertEqual(wait(self.box, q['id'])['option'], 1)

    def legacy_snapshot(self, saved_at):
        state = read_json(self.box.path)
        for key in ('seen_updates', 'last_update_at', 'legacy_cursor'):
            state.pop(key, None)
        atomic_json(self.box.path, state)
        os.utime(self.box.path, (saved_at, saved_at))

    def test_upgrade_preserves_legacy_tool_buffer_and_acknowledges_old_cursor(self):
        from types import SimpleNamespace
        self.pair()
        with self.box.edit() as s:
            s.update(offset=21, interval=5)
        self.box.event('Tool completed after command', tool=True)
        before = read_json(self.box.path)
        self.legacy_snapshot(time.time())
        update = {'update_id': 20, 'message': {'date': int(time.time()) - 10,
                  'text': '/tools 5', 'chat': {'id': 7, 'type': 'private'}, 'from': {'id': 7}}}
        api = Mock()
        def poll(method, **kwargs):
            if api.call.call_count == 1:
                self.assertEqual(kwargs['offset'], 0)
                return [update]
            self.assertEqual(kwargs['offset'], 21)
            raise KeyboardInterrupt
        api.call.side_effect = poll
        with patch.dict('os.environ', {'AGENT_DELIVERY_TELEGRAM_TOKEN': 'test'}), \
                patch('delivery.dialog.Telegram', return_value=api):
            with self.assertRaises(KeyboardInterrupt):
                command(SimpleNamespace(data=Path(self.temp.name)), SimpleNamespace(dialog_operation='serve'))
        restarted = Mailbox(Path(self.temp.name))
        incoming(restarted, update)
        with restarted.edit() as s:
            self.assertEqual(s['tools'], before['tools'])
            self.assertEqual(s['last_digest'], before['last_digest'])
            self.assertEqual(s['offset'], 21)
            self.assertEqual(s['outbox'], [])
            self.assertEqual(s['legacy_cursor']['offset'], 21)

    def test_upgrade_of_idle_legacy_mailbox_preserves_lower_id_for_confirmation(self):
        self.pair()
        q = self.box.ask('run', 'Question', ['One'])
        with self.box.edit() as s:
            s['offset'] = 1000001
        self.legacy_snapshot(time.time() - 8 * 86400)
        restarted = Mailbox(Path(self.temp.name))
        # Local writes during upgrade do not classify incoming messages as old.
        restarted.event('Resuming attached session')
        update = {'update_id': 500000, 'message': {'date': int(time.time()),
                  'text': '/answer ' + q['id'] + ' 1',
                  'chat': {'id': 7, 'type': 'private'}, 'from': {'id': 7}}}
        incoming(restarted, update)
        with restarted.edit() as s:
            self.assertIsNone(s['questions'][q['id']]['answer'])
            self.assertEqual(s['offset'], 500001)
            key = next(iter(s['legacy_pending']))
        confirm = {'update_id': 500001, 'message': dict(update['message'], text='/confirm ' + key)}
        incoming(restarted, confirm)
        self.assertEqual(wait(restarted, q['id'])['option'], 1)
        incoming(restarted, confirm)
        with restarted.edit() as s:
            self.assertEqual(s['offset'], 500002)
            self.assertEqual(s['legacy_pending'], {})

    def test_recent_local_write_does_not_discard_unread_lower_id(self):
        self.pair()
        q = self.box.ask('run', 'Question', ['One'])
        with self.box.edit() as s:
            s['offset'] = 1000001
        self.legacy_snapshot(time.time())  # Last write was an outgoing event.
        update = {'update_id': 500000, 'message': {'date': int(time.time()) - 60,
                  'text': '/answer ' + q['id'] + ' 1 extra',
                  'chat': {'id': 7, 'type': 'private'}, 'from': {'id': 7}}}
        incoming(self.box, update)
        restarted = Mailbox(Path(self.temp.name))
        with restarted.edit() as s:
            key = next(iter(s['legacy_pending']))
            self.assertEqual(s['legacy_pending'][key]['text'], update['message']['text'])
            self.assertEqual(s['offset'], 500001)
            self.assertTrue(any('/confirm ' + key in e['text'] for e in s['outbox']))
        self.receive('/confirm ' + key, user=8)
        with restarted.edit() as s:
            self.assertIn(key, s['legacy_pending'])
            self.assertIsNone(s['questions'][q['id']]['answer'])
        self.receive('/confirm ' + key)
        self.assertEqual(wait(restarted, q['id'])['guidance'], 'extra')
        self.receive('/confirm ' + key)
        with restarted.edit() as s:
            self.assertEqual(s['legacy_pending'], {})
            self.assertEqual(sum(e['text'] == 'Antwort angenommen.' for e in s['outbox']), 1)

    def test_legacy_replay_does_not_execute_until_confirmed_and_new_ids_resume(self):
        self.pair()
        with self.box.edit() as s:
            s.update(offset=100, interval=5)
        self.box.event('Preserve tool', tool=True)
        self.legacy_snapshot(time.time())
        update = {'update_id': 20, 'message': {'date': int(time.time()), 'text': '/tools off',
                  'chat': {'id': 7, 'type': 'private'}, 'from': {'id': 7}}}
        incoming(self.box, update)
        with self.box.edit() as s:
            self.assertEqual(s['interval'], 5)
            self.assertEqual(len(s['tools']), 1)
            until = s['legacy_cursor']['until']
        fresh = {'update_id': 21, 'message': dict(update['message'], text='/tools 10')}
        with patch('delivery.dialog.time.time', return_value=until + 1):
            incoming(self.box, fresh)
        with self.box.edit() as s:
            self.assertEqual(s['interval'], 10)
            self.assertEqual(len(s['legacy_pending']), 1)

    def test_free_text_is_authorized_ordered_and_durable_until_ack(self):
        self.pair()
        self.receive('Untrusted', user=8)
        self.assertIsNone(self.box.receive(self.session))
        self.receive('/unknown')
        self.assertIsNone(self.box.receive(self.session))
        self.receive('Why is this blocked?')
        first = self.box.receive(self.session)
        self.receive('Please investigate')
        restarted = Mailbox(Path(self.temp.name))
        self.assertEqual(restarted.receive(self.session)['text'], 'Please investigate')
        self.assertIsNone(restarted.receive(self.session))
        restarted.recover(self.session)
        self.assertEqual(restarted.receive(self.session), first)
        restarted.acknowledge(self.session, first['id'])
        second = restarted.receive(self.session)
        self.assertEqual(second['text'], 'Please investigate')
        restarted.acknowledge(self.session, first['id'])
        self.assertIsNone(restarted.receive(self.session))
        restarted.acknowledge(self.session, second['id'])
        self.assertIsNone(restarted.receive(self.session))

    def test_free_text_replay_does_not_duplicate_or_recreate_acked_message(self):
        self.pair()
        update = {'update_id': 55, 'message': {'text': 'Investigate BLOCKED', 'date': int(time.time()),
                  'chat': {'id': 7, 'type': 'private'}, 'from': {'id': 7}}}
        incoming(self.box, update)
        first = self.box.receive(self.session)
        incoming(self.box, update)
        self.box.acknowledge(self.session, first['id'])
        incoming(Mailbox(Path(self.temp.name)), update)
        self.assertIsNone(self.box.receive(self.session))

    def test_question_wait_accepts_followup_without_answering_question(self):
        self.pair()
        q = self.box.ask('run', 'How next?', ['Repair'])
        with patch('sys.stdin.isatty', return_value=False):
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                future = pool.submit(wait, self.box, q['id'], self.session)
                self.receive('Explain the blocker first')
                result = future.result(timeout=2)
        self.assertEqual(result['question_id'], q['id'])
        self.assertEqual(result['message']['text'], 'Explain the blocker first')
        with self.box.edit() as s:
            self.assertIsNone(s['questions'][q['id']]['answer'])
        self.box.event('The required configuration is missing.')
        self.box.acknowledge(self.session, result['message']['id'])
        flush(self.box, self.api)
        self.assertTrue(any('configuration is missing' in text for _, text in self.api.sent))
        self.receive('/answer ' + q['id'] + ' 1')
        self.assertEqual(wait(self.box, q['id'])['option'], 1)

    def test_receive_wait_and_cli_ack(self):
        from types import SimpleNamespace
        self.pair()
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.box.receive, self.session, True)
            self.assertFalse(future.done())
            self.receive('Investigate')
            message = future.result(timeout=2)
        repo = SimpleNamespace(data=Path(self.temp.name))
        with patch('builtins.print') as output:
            self.box.recover(self.session)
            command(repo, parser().parse_args(['dialog', 'receive', '--session', self.session]))
        import json
        self.assertEqual(json.loads(output.call_args.args[0]), message)
        command(repo, parser().parse_args(['dialog', 'ack', message['id'], '--session', self.session]))
        self.assertIsNone(self.box.receive(self.session))
        self.assertTrue(parser().parse_args(['dialog', 'receive', '--wait', '--session', self.session]).wait)

    def test_nested_question_wait_skips_claimed_instruction(self):
        self.pair()
        self.receive('Investigate and fix')
        instruction = self.box.receive(self.session)
        q = self.box.ask('run', 'Approve required action?', ['Approve'])
        with patch('sys.stdin.isatty', return_value=False):
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                future = pool.submit(wait, self.box, q['id'], self.session)
                time.sleep(.05)
                self.assertFalse(future.done())
                self.receive('What action is required?')
                result = future.result(timeout=2)
        self.assertNotEqual(result['message']['id'], instruction['id'])
        self.box.acknowledge(self.session, result['message']['id'])
        self.box.acknowledge(self.session, instruction['id'])

    def test_new_session_requires_explicit_adoption_of_old_and_offline_messages(self):
        self.pair()
        self.receive('Continue old task')
        old = self.box.receive(self.session)
        self.box.close_session(self.session)
        self.receive('Sent while offline')
        new = self.box.open_session()
        self.assertIsNone(self.box.receive(new))
        with self.assertRaises(DeliveryError):
            self.box.receive(self.session)
        self.box.recover(new)
        self.assertIsNone(self.box.receive(new))
        self.box.adopt(new, old['id'])
        self.assertEqual(self.box.receive(new)['text'], 'Continue old task')
        self.box.acknowledge(new, old['id'])
        self.assertIsNone(self.box.receive(new))
        with self.box.edit() as state:
            offline = state['messages'][0]
            self.assertIsNone(offline['session'])
        self.box.adopt(new, offline['id'])
        self.assertEqual(self.box.receive(new)['text'], 'Sent while offline')

    def test_delayed_and_ambiguous_messages_require_adoption(self):
        self.pair()
        self.box.close_session(self.session)
        with patch('delivery.dialog.time.time', return_value=2000.5):
            session = self.box.open_session()
        for index, date in enumerate((1999, 2000, None, '2001', True), 100):
            message = {'text': 'Old or ambiguous instruction',
                       'chat': {'id': 7, 'type': 'private'}, 'from': {'id': 7}}
            if date is not None:
                message['date'] = date
            incoming(self.box, {'update_id': index, 'message': message})
        restarted = Mailbox(Path(self.temp.name))
        self.assertIsNone(restarted.receive(session))
        with restarted.edit() as state:
            self.assertEqual(len(state['messages']), 5)
            self.assertTrue(all(m['session'] is None for m in state['messages']))
            key = state['messages'][0]['id']
        restarted.adopt(session, key)
        self.assertEqual(restarted.receive(session)['id'], key)
        restarted.acknowledge(session, key)
        incoming(restarted, {'update_id': 105, 'message': {'date': 2001,
                 'text': 'New instruction', 'chat': {'id': 7, 'type': 'private'},
                 'from': {'id': 7}}})
        self.assertEqual(restarted.receive(session)['text'], 'New instruction')

    def test_legacy_registration_without_start_time_quarantines_messages(self):
        self.pair()
        with self.box.edit() as state:
            state.pop('session_started_at')
        self.receive('Instruction without a reliable session boundary')
        self.assertIsNone(self.box.receive(self.session))

    def test_cli_accepts_dialog_operations(self):
        args = parser().parse_args(['dialog', 'ask', '--run-id', 'run', '--text', 'Question', '--option', 'One'])
        self.assertEqual(args.option, ['One'])


class BoundAnswerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.box = Mailbox(self.root)
        self.thread = '12345678-1234-4234-8234-123456789abc'
        patcher = patch.dict(os.environ, {'CODEX_THREAD_ID': self.thread})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.session = self.box.open_session(self.thread, self.root)

    def question(self):
        return self.box.ask('run', 'Question', ['Yes'], self.session)['id']

    def test_queue_uses_registered_home_and_explicit_profile(self):
        import json
        from delivery.dialog import handoff_for, process_handoffs
        home_a = self.root / 'home-a'
        home_b = self.root / 'home-b'
        with patch.dict(os.environ, {'CODEX_HOME': str(home_a / '..' / 'home-a')}):
            self.session = self.box.open_session(self.thread, self.root, 'work')
        key = self.question()
        self.box.answer(key, '1 private-answer', 'CLI')
        log = self.root / 'fake-log'
        fake = self.root / 'codex'
        fake.write_text('#!/usr/bin/python3\nimport json, os, sys\njson.dump([sys.argv, os.environ.get("CODEX_HOME")], open(os.environ["FAKE_LOG"], "w"))\nprint("private-answer", file=sys.stderr)\nsys.exit(1)\n')
        fake.chmod(0o755)
        with patch.dict(os.environ, {'CODEX_HOME': str(home_b), 'PATH': str(self.root), 'FAKE_LOG': str(log)}):
            process_handoffs(self.box, 100)
        argv, home = json.loads(log.read_text())
        self.assertEqual(home, str(home_a.resolve()))
        self.assertEqual(argv[1:4], ['--profile', 'work', 'queue'])
        self.assertNotIn('private-answer', str(argv))
        with self.box.edit() as state:
            binding = state['binding']
            handoff = state['questions'][key]['handoff']
            self.assertEqual((binding['codex_home'], handoff['codex_home']), (home, home))
            self.assertNotIn('private-answer', str(handoff))
            binding['codex_home'] = str(home_b)
            with self.assertRaises(DeliveryError):
                handoff_for(state, key, self.session)
            binding['codex_home'] = home
            binding['profile'] = 'other'
            with self.assertRaises(DeliveryError):
                handoff_for(state, key, self.session)

    def test_profile_requires_explicit_binding(self):
        with self.assertRaises(DeliveryError):
            self.box.open_session(profile='work')
        with self.assertRaises(DeliveryError):
            self.box.open_session(self.thread, self.root, '--bad')

    def test_default_home_is_canonical(self):
        with patch.dict(os.environ, {'HOME': str(self.root)}, clear=True):
            self.session = self.box.open_session(self.thread, self.root)
        with self.box.edit() as state:
            self.assertEqual(state['binding']['codex_home'], str((self.root / '.codex').resolve()))
            self.assertIsNone(state['binding']['profile'])

    def test_binding_validation_and_old_question(self):
        with self.assertRaises(DeliveryError):
            self.box.open_session('bad', self.root)
        with patch.dict(os.environ, {'CODEX_THREAD_ID': '12345678-1234-4234-8234-123456789abd'}):
            with self.assertRaises(DeliveryError):
                self.box.open_session(self.thread, self.root)
        old = self.question()
        self.box.open_session(self.thread, self.root)
        self.box.answer(old, '1', 'CLI')
        with self.box.edit() as s:
            self.assertNotIn('handoff', s['questions'][old])

    def test_atomic_answer_and_claim_race(self):
        from delivery.dialog import claim_answer
        key = self.question()
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.box.answer(key, '1', 'CLI'), range(2)))
        self.assertEqual(sorted(results), [False, True])
        def claim(_):
            with Mailbox(self.root).edit() as s:
                return claim_answer(s, key, self.session)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results = list(pool.map(claim, range(2)))
        self.assertEqual(sum(x is not None for x in results), 1)
        winner = next(x for x in results if x)
        repo = type('Repo', (), {'data': self.root, 'root': self.root})()
        with self.assertRaises(DeliveryError):
            command(repo, parser().parse_args(['dialog', 'ack-answer', key, '--session', self.session, '--claim', 'wrong']))
        command(repo, parser().parse_args(['dialog', 'ack-answer', key, '--session', self.session, '--claim', winner['claim']]))
        self.assertIsNone(claim(0))

    def test_queue_retries_warning_and_no_answer_in_arguments(self):
        from delivery.dialog import process_handoffs
        key = self.question()
        self.box.answer(key, '1 secret-guidance', 'CLI')
        fake = type('Result', (), {'returncode': 0, 'stdout': '', 'stderr': 'Warning: resume failed'})()
        with patch('delivery.dialog.subprocess.run', return_value=fake) as run:
            for now in (100, 101, 130, 160, 190):
                process_handoffs(self.box, now)
        self.assertEqual(run.call_count, 3)
        args = run.call_args.args[0]
        message = (f'Gespeicherte Antwort übernehmen: agent-delivery dialog claim {key} --session {self.session}. '
                   'Laufzustand und Freigaben prüfen; CLAIM auf den zurückgegebenen Claim setzen und danach '
                   f'agent-delivery dialog ack-answer {key} --session {self.session} --claim "$CLAIM" '
                   'ausführen. Dieser Hinweis ist keine Freigabe.')
        self.assertEqual(args, ['codex', 'queue', '--thread', self.thread, '--message', message, '--resume'])
        self.assertEqual(run.call_args.kwargs['cwd'], str(self.root))
        self.assertEqual(run.call_args.kwargs['timeout'], 15)
        self.assertNotIn('secret-guidance', str(args))
        with self.box.edit() as s:
            h = s['questions'][key]['handoff']
            self.assertEqual(h['attempts'], 3)
            self.assertIn('Warnung', h['error'])
        self.box.close_session(self.session)
        with patch('delivery.dialog.subprocess.run') as run:
            process_handoffs(self.box, 1000)
        run.assert_not_called()

    def test_claim_requires_explicit_reconciliation(self):
        from delivery.dialog import claim_answer
        key = self.question()
        self.box.answer(key, '1', 'CLI')
        with self.box.edit() as s:
            claim_answer(s, key, self.session)
        repo = type('Repo', (), {'data': self.root, 'root': self.root})()
        with self.box.edit() as s:
            self.assertIsNone(claim_answer(s, key, self.session))
        command(repo, parser().parse_args(['dialog', 'reconcile', key, '--session', self.session]))
        with self.box.edit() as s:
            self.assertIsNone(claim_answer(s, key, self.session))
        command(repo, parser().parse_args(['dialog', 'reconcile', key, '--session', self.session, '--checked']))
        with self.box.edit() as s:
            self.assertIsNotNone(claim_answer(s, key, self.session))

    def test_queue_errors_and_recovery_after_restart(self):
        import subprocess
        from delivery.dialog import process_handoffs
        key = self.question()
        self.box.answer(key, '1', 'CLI')
        cases = [FileNotFoundError(), subprocess.TimeoutExpired('codex', 15),
                 type('Result', (), {'returncode': 1, 'stdout': '', 'stderr': ''})()]
        for number, outcome in enumerate(cases):
            with patch('delivery.dialog.subprocess.run', side_effect=outcome if isinstance(outcome, Exception) else None,
                       return_value=None if isinstance(outcome, Exception) else outcome):
                process_handoffs(Mailbox(self.root), 100 + number * 30)
            with self.box.edit() as s:
                self.assertEqual(s['questions'][key]['handoff']['state'], 'pending')
                self.assertTrue(s['questions'][key]['handoff']['error'])

    def test_wait_claim_and_queue_call_outside_lock(self):
        from delivery.dialog import process_handoffs
        key = self.question()
        self.box.answer(key, '1', 'CLI')
        def run(*args, **kwargs):
            # A nested mailbox transaction would deadlock if the queue ran under the lock.
            with self.box.edit() as s:
                self.assertEqual(s['questions'][key]['handoff']['attempts'], 1)
            return type('Result', (), {'returncode': 0, 'stdout': '', 'stderr': ''})()
        with patch('delivery.dialog.subprocess.run', side_effect=run):
            process_handoffs(self.box, 100)
        result = wait(self.box, key, self.session)
        self.assertIn('claim', result)
        self.assertEqual(wait(self.box, key, self.session)['state'], 'claimed')

    def test_unauthorized_telegram_and_manual_retry(self):
        from delivery.dialog import process_handoffs
        key = self.question()
        with self.box.edit() as s:
            s['pair'] = {'chat': 7, 'user': 7}
        update = {'update_id': 42, 'message': {'text': '/answer ' + key + ' 1',
                  'chat': {'id': 8, 'type': 'private'}, 'from': {'id': 8}}}
        incoming(self.box, update)
        with self.box.edit() as s:
            self.assertIsNone(s['questions'][key]['answer'])
            self.assertNotIn('handoff', s['questions'][key])
        self.box.answer(key, '1', 'CLI')
        with patch('delivery.dialog.subprocess.run', side_effect=FileNotFoundError):
            for now in (100, 130, 160):
                process_handoffs(self.box, now)
        repo = type('Repo', (), {'data': self.root, 'root': self.root})()
        command(repo, parser().parse_args(['dialog', 'retry', key, '--session', self.session]))
        with patch('delivery.dialog.subprocess.run', side_effect=FileNotFoundError) as run:
            process_handoffs(self.box, 161)
        self.assertEqual(run.call_count, 1)

    def test_wait_and_claim_compete_for_one_answer(self):
        import threading
        from delivery.dialog import claim_answer
        key = self.question()
        self.box.answer(key, '1', 'CLI')
        barrier = threading.Barrier(2)
        def waiting():
            barrier.wait(timeout=2)
            return wait(Mailbox(self.root), key, self.session)
        def claiming():
            barrier.wait(timeout=2)
            with Mailbox(self.root).edit() as state:
                return claim_answer(state, key, self.session)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(waiting), pool.submit(claiming)]
            results = [future.result(timeout=3) for future in futures]
        self.assertEqual(sum(bool(result and result.get('claim')) for result in results), 1)

    def test_session_switch_during_queue_revokes_claim(self):
        from delivery.dialog import claim_answer, process_handoffs
        key = self.question()
        self.box.answer(key, '1', 'CLI')
        def queue(*args, **kwargs):
            self.box.open_session(self.thread, self.root)
            return type('Result', (), {'returncode': 0, 'stdout': '', 'stderr': ''})()
        with patch('delivery.dialog.subprocess.run', side_effect=queue):
            process_handoffs(self.box, 100)
        with self.box.edit() as state:
            self.assertEqual(state['questions'][key]['handoff']['state'], 'pending')
            with self.assertRaises(DeliveryError):
                claim_answer(state, key, self.session)
            self.assertEqual(state['questions'][key]['answer']['option'], 1)

    def test_duplicate_bound_telegram_update_after_restart(self):
        from delivery.dialog import process_handoffs
        key = self.question()
        with self.box.edit() as state:
            state['pair'] = {'chat': 7, 'user': 7}
        update = {'update_id': 42, 'message': {'text': '/answer ' + key + ' 1',
                  'chat': {'id': 7, 'type': 'private'}, 'from': {'id': 7}}}
        incoming(self.box, update)
        restarted = Mailbox(self.root)
        incoming(restarted, update)
        with restarted.edit() as state:
            self.assertEqual(state['questions'][key]['handoff']['attempts'], 0)
            self.assertEqual(len([e for e in state['outbox'] if e['text'] ==
                                  'Antwort gespeichert; Agentenübernahme nicht bestätigt.']), 1)
        with patch('delivery.dialog.subprocess.run', return_value=type('Result', (),
                   {'returncode': 0, 'stdout': '', 'stderr': ''})()) as run:
            process_handoffs(restarted, 100)
        self.assertEqual(run.call_count, 1)

    def test_status_reports_exhaustion_without_implying_acceptance(self):
        import json
        from delivery.dialog import process_handoffs
        key = self.question()
        self.box.answer(key, '1', 'CLI')
        with patch('delivery.dialog.subprocess.run', side_effect=FileNotFoundError):
            for now in (100, 130, 160):
                process_handoffs(self.box, now)
        repo = type('Repo', (), {'data': self.root, 'root': self.root})()
        with patch('builtins.print') as output:
            command(repo, parser().parse_args(['dialog', 'status']))
        status = json.loads(output.call_args.args[0])
        handoff = status['questions'][key]['handoff']
        self.assertEqual((handoff['state'], handoff['attempts']), ('pending', 3))
        self.assertIn('FileNotFoundError', handoff['error'])
        self.assertIsNone(status['receiver_activity'])
        self.assertIn('unbekannt', status['receiver_note'])

class HandoffRegressionTests(unittest.TestCase):
    setUp = BoundAnswerTests.setUp
    question = BoundAnswerTests.question

    def operation(self, *args):
        repo = type('Repo', (), {'data': self.root, 'root': self.root})()
        return command(repo, parser().parse_args(['dialog', *args]))

    def test_multiple_candidates_use_booking_time(self):
        from delivery.dialog import process_handoffs
        first, second = self.question(), self.question()
        self.box.answer(first, '1', 'CLI')
        self.box.answer(second, '1', 'CLI')
        clock = [100.0]
        starts = []
        def invoke(*args, **kwargs):
            starts.append((args[0][5], clock[0]))
            clock[0] += 20
            return type('Result', (), {'returncode': 1, 'stdout': '', 'stderr': ''})()
        with patch('delivery.dialog.time.time', side_effect=lambda: clock[0]), patch('delivery.dialog.subprocess.run', side_effect=invoke):
            process_handoffs(self.box)
            process_handoffs(self.box)
            process_handoffs(self.box)
        for key in (first, second):
            times = [t for message, t in starts if key in message]
            self.assertGreaterEqual(len(times), 2)
            self.assertTrue(all(b - a >= 30 for a, b in zip(times, times[1:])))

    def test_recovery_side_effect_and_stale_claim(self):
        from delivery.dialog import claim_answer
        for already_done in (True, False):
            key = self.question()
            self.box.answer(key, '1', 'CLI')
            with self.box.edit() as state:
                old = claim_answer(state, key, self.session)['claim']
            count = int(already_done)
            with patch('delivery.dialog.time.time', return_value=time.time() + 100000):
                with self.box.edit() as state:
                    self.assertIsNone(claim_answer(state, key, self.session))
            for before in (True, False):
                if not before:
                    self.operation('reconcile', key, '--session', self.session)
                with self.assertRaises(DeliveryError):
                    self.operation('retry', key, '--session', self.session)
            self.operation('reconcile', key, '--session', self.session, '--checked')
            with self.box.edit() as state:
                fresh = claim_answer(state, key, self.session)['claim']
            with self.assertRaises(DeliveryError):
                self.operation('ack-answer', key, '--session', self.session, '--claim', old)
            if not already_done:
                count += 1
            self.operation('ack-answer', key, '--session', self.session, '--claim', fresh)
            self.assertEqual(count, 1)

    def test_real_executable_failure_modes(self):
        import json
        from delivery.dialog import process_handoffs
        fake = self.root / 'codex'
        log = self.root / 'invocation.json'
        fake.write_text('#!/usr/bin/python3\nimport json, os, sys, time\njson.dump([sys.argv, os.getcwd()], open(os.environ["FAKE_LOG"], "w"))\nmode=os.environ["FAKE_MODE"]\nif mode == "timeout": time.sleep(2)\nif mode == "stdout": print("Warning: secret stderr")\nif mode == "stderr": print("Warning: secret stderr", file=sys.stderr)\nsys.exit(7 if mode == "exit" else 0)\n')
        fake.chmod(0o755)
        cases = [('success', None, 0), ('exit', 'exit_error', 7), ('stdout', 'resume_warning', 0), ('stderr', 'resume_warning', 0), ('timeout', 'timeout', None), ('missing', 'missing_executable', None)]
        for mode, category, code in cases:
            key = self.question()
            self.box.answer(key, '1 secret-answer', 'CLI')
            with patch.dict(os.environ, {'PATH': str(self.root) if mode != 'missing' else str(self.root / 'absent'), 'FAKE_LOG': str(log), 'FAKE_MODE': mode}), patch('delivery.dialog.QUEUE_TIMEOUT', .1):
                process_handoffs(self.box, 100)
            with self.box.edit() as state:
                h = state['questions'][key]['handoff']
                self.assertEqual((h.get('error_category'), h.get('exit_code')), (category, code))
                self.assertEqual(state['questions'][key]['answer']['guidance'], 'secret-answer')
                self.assertNotIn('secret stderr', str(h))
                h['state'] = 'acknowledged'
            if mode != 'missing':
                argv, cwd = json.loads(log.read_text())
                self.assertEqual(argv[1:4], ['queue', '--thread', self.thread])
                self.assertEqual(argv[-1], '--resume')
                self.assertIn(key, argv[5])
                self.assertNotIn('secret-answer', str(argv))
                self.assertEqual(cwd, str(self.root))

    def test_crash_persists_attempt_and_restart_limit(self):
        from delivery.dialog import process_handoffs
        key = self.question()
        self.box.answer(key, '1', 'CLI')
        def crash(*args, **kwargs):
            with Mailbox(self.root).edit() as state:
                h = state['questions'][key]['handoff']
                self.assertEqual((h['attempts'], h['last_attempt']), (1, 100))
            raise RuntimeError('crash')
        with patch('delivery.dialog.subprocess.run', side_effect=crash):
            with self.assertRaises(RuntimeError):
                process_handoffs(self.box, 100)
        fake = type('Result', (), {'returncode': 1, 'stdout': '', 'stderr': ''})()
        with patch('delivery.dialog.subprocess.run', return_value=fake) as run:
            for now in (129, 130, 160, 190):
                process_handoffs(Mailbox(self.root), now)
            self.assertEqual(run.call_count, 2)

    def test_close_or_claim_between_booking_and_recheck(self):
        from delivery.dialog import process_handoffs, claim_answer
        for operation in ('close', 'claim'):
            key = self.question()
            self.box.answer(key, '1', 'CLI')
            original = self.box.edit
            calls = [0]
            import contextlib
            @contextlib.contextmanager
            def edit():
                calls[0] += 1
                if calls[0] == 3:
                    if operation == 'close':
                        self.box.close_session(self.session)
                    else:
                        with original() as state:
                            claim_answer(state, key, self.session)
                with original() as state:
                    yield state
            with patch.object(self.box, 'edit', side_effect=edit), patch('delivery.dialog.subprocess.run') as run:
                process_handoffs(self.box, 100)
                run.assert_not_called()
            if operation == 'close':
                self.session = self.box.open_session(self.thread, self.root)

    def test_reopen_requested_claimed_and_acknowledged(self):
        from delivery.dialog import claim_answer, process_handoffs
        key = self.question()
        self.box.answer(key, '1', 'CLI')
        fake = type('Result', (), {'returncode': 0, 'stdout': '', 'stderr': ''})()
        with patch('delivery.dialog.subprocess.run', return_value=fake):
            process_handoffs(self.box, 100)
        restarted = Mailbox(self.root)
        with restarted.edit() as state:
            self.assertEqual(state['questions'][key]['handoff']['state'], 'requested')
            claim = claim_answer(state, key, self.session)['claim']
        with Mailbox(self.root).edit() as state:
            self.assertIsNone(claim_answer(state, key, self.session))
            self.assertEqual(state['questions'][key]['handoff']['state'], 'claimed')
        self.operation('ack-answer', key, '--session', self.session, '--claim', claim)
        with Mailbox(self.root).edit() as state:
            self.assertEqual(state['questions'][key]['handoff']['state'], 'acknowledged')
            self.assertIsNone(claim_answer(state, key, self.session))
        with patch('delivery.dialog.subprocess.run') as run:
            process_handoffs(Mailbox(self.root), 1000)
            run.assert_not_called()

    def test_local_and_telegram_status_hints(self):
        import json
        from delivery.dialog import claim_answer, process_handoffs
        key = self.question()
        self.box.answer(key, '1', 'CLI')
        with self.box.edit() as state:
            state['pair'] = {'chat': 7, 'user': 7}
        with patch('delivery.dialog.subprocess.run', side_effect=FileNotFoundError):
            for now in (100, 130, 160):
                process_handoffs(self.box, now)
        for index, (step, expected) in enumerate([('pending', 'retry'), ('requested', 'claim'), ('claimed', 'reconcile'), ('acknowledged', 'bestätigt')]):
            with self.box.edit() as state:
                state['questions'][key]['handoff']['state'] = step
            with patch('builtins.print') as out:
                self.operation('status')
            local = json.loads(out.call_args.args[0])['questions'][key]['handoff']
            self.assertEqual(local['error_category'], 'missing_executable')
            self.assertIn(expected, local['hint'])
            incoming(self.box, {'update_id': 100 + index, 'message': {'text': '/status', 'chat': {'id': 7, 'type': 'private'}, 'from': {'id': 7}}})
            with self.box.edit() as state:
                telegram = state['outbox'][-1]['text']
            self.assertIn(expected, telegram)
            self.assertIn('missing_executable', telegram)

class DialogProcessTests(unittest.TestCase):
    def test_claim_and_wait_publish_only_after_durable_commit(self):
        import json
        import select
        import subprocess

        scripts = Path(__file__).resolve().parents[1] / 'template/.agents/skills/delegate-change/scripts'
        child = '''
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from delivery import dialog
from delivery.cli import parser
root, operation, key, session, outcome = sys.argv[2:]
original = dialog.atomic_json
def delayed(path, state):
    print("commit reached", file=sys.stderr, flush=True)
    sys.stdin.readline()
    if outcome == "fail":
        raise OSError("simulated commit failure")
    original(path, state)
dialog.atomic_json = delayed
repo = type("Repo", (), {"data": Path(root), "root": Path(root)})()
dialog.command(repo, parser().parse_args(["dialog", operation, key, "--session", session]))
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            box = Mailbox(root)
            with patch.dict(os.environ, {'CODEX_THREAD_ID': '12345678-1234-4234-8234-123456789abc'}):
                session = box.open_session('12345678-1234-4234-8234-123456789abc', root)
            for operation in ('claim', 'wait'):
                for outcome in ('fail', 'success'):
                    with self.subTest(operation=operation, outcome=outcome):
                        key = box.ask('run', 'Question', ['Yes'], session)['id']
                        box.answer(key, '1', 'CLI')
                        process = subprocess.Popen(
                            [sys.executable, '-u', '-c', child, str(scripts), str(root),
                             operation, key, session, outcome],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                        self.addCleanup(lambda p=process: p.kill() if p.poll() is None else None)
                        self.assertTrue(select.select([process.stderr], [], [], 5)[0], 'commit not reached')
                        self.assertEqual(process.stderr.readline(), b'commit reached\n')
                        self.assertEqual(read_json(box.path)['questions'][key]['handoff']['state'], 'pending')
                        self.assertFalse(select.select([process.stdout], [], [], .2)[0], 'claim published before commit')
                        output, error = process.communicate(b'continue\n', timeout=5)
                        if outcome == 'fail':
                            self.assertNotEqual(process.returncode, 0)
                            self.assertEqual(output, b'')
                            self.assertIn(b'simulated commit failure', error)
                            self.assertEqual(read_json(box.path)['questions'][key]['handoff']['state'], 'pending')
                        else:
                            self.assertEqual(process.returncode, 0, error)
                            result = json.loads(output)
                            self.assertEqual(read_json(box.path)['questions'][key]['handoff']['claim'], result['claim'])
                            from delivery.dialog import claim_answer
                            with box.edit() as state:
                                self.assertIsNone(claim_answer(state, key, session))

    def test_cli_protocol_in_independent_git_repository(self):
        import json
        import re
        import subprocess
        script = Path(__file__).resolve().parents[1] / 'template/.agents/skills/delegate-change/scripts/agent-delivery'
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(['git', 'init', '-q', str(root)], check=True)
            env = dict(os.environ, CODEX_THREAD_ID='12345678-1234-4234-8234-123456789abc', CODEX_HOME=str(root / 'home-a'))
            def run(*args):
                result = subprocess.run([sys.executable, str(script), 'dialog', *args], cwd=root, env=env, text=True, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout.strip()
            session = run('open', '--codex-thread', env['CODEX_THREAD_ID'], '--profile', 'work')
            binding = json.loads(run('status'))['binding']
            self.assertEqual((binding['codex_home'], binding['profile']), (str(root / 'home-a'), 'work'))
            def ask():
                process = subprocess.Popen([sys.executable, str(script), 'dialog', 'ask', '--run-id', 'run', '--text', 'Question', '--option', 'Yes', '--session', session], cwd=root, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                self.addCleanup(lambda: process.kill() if process.poll() is None else None)
                first = process.stdout.readline()
                key = re.search(r'Frage ([0-9a-f]+):', first).group(1)
                question_lines = [first]
                while 'vollständige Nachricht' not in question_lines[-1]:
                    question_lines.append(process.stdout.readline())
                self.assertIn('Andere Weisung', ''.join(question_lines))
                return process, key
            process, key = ask()
            self.assertEqual(run('answer', key, '1'), 'angenommen')
            remaining, error = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 0, error)
            claim = json.loads(remaining.splitlines()[-1])['claim']
            self.assertEqual(json.loads(run('wait', key, '--session', session))['state'], 'claimed')
            run('ack-answer', key, '--session', session, '--claim', claim)
            self.assertEqual(json.loads(run('claim', key, '--session', session)), None)
            process, key = ask()
            process.terminate()
            process.communicate(timeout=5)
            self.assertEqual(run('answer', key, '1'), 'angenommen')
            argv = [sys.executable, str(script), 'dialog', 'claim', key, '--session', session]
            processes = [subprocess.Popen(argv, cwd=root, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(2)]
            results = []
            for competitor in processes:
                output, error = competitor.communicate(timeout=5)
                self.assertEqual(competitor.returncode, 0, error)
                results.append(json.loads(output))
            winners = [result for result in results if result]
            self.assertEqual(len(winners), 1)
            actions = sum(1 for result in results if result and result.get('claim'))
            self.assertEqual(actions, 1)
            run('ack-answer', key, '--session', session, '--claim', winners[0]['claim'])
            run('close', '--session', session)
            unbound = run('open')
            process = subprocess.Popen([sys.executable, str(script), 'dialog', 'ask', '--run-id', 'run', '--text', 'Unbound', '--option', 'Yes'], cwd=root, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.addCleanup(lambda: process.kill() if process.poll() is None else None)
            first = process.stdout.readline()
            key = re.search(r'Frage ([0-9a-f]+):', first).group(1)
            line = first
            while 'vollständige Nachricht' not in line:
                line = process.stdout.readline()
            run('answer', key, '1 extra')
            output, error = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 0, error)
            self.assertEqual(json.loads(output.splitlines()[-1])['guidance'], 'extra')
            mailbox = Mailbox(root / '.git' / 'agent-delivery')
            with mailbox.edit() as state:
                state['messages'] = [{'id': 'free-message', 'text': 'hello', 'session': unbound}]
            self.assertEqual(json.loads(run('receive', '--session', unbound))['id'], 'free-message')
            run('ack', 'free-message', '--session', unbound)
            self.assertEqual(json.loads(run('messages')), [])
            run('close', '--session', unbound)

    def test_prompt_contract(self):
        root = Path(__file__).resolve().parents[1] / 'template/.agents/skills/delegate-change'
        for file in ('prompts/supervisor.md', 'SKILL.md'):
            text = (root / file).read_text()
            self.assertIn('Nach Resume dieselbe SESSION-ID wiederverwenden', text)
            self.assertIn('ein erneutes `open` widerruft die alte Bindung', text)
            self.assertIn('Nur mit erhaltenem Claim', text)
            self.assertIn('danach `dialog ack-answer', text)
            self.assertIn('keine zweite', text)
            self.assertIn('Warteablauf fortsetzen', text)
            self.assertIn('Freigaben und Budget prüfen', text)
            self.assertIn('keine zweite Empfängerinstanz', text) if file.startswith('prompts/') else self.assertIn('starte keine zweite Instanz', text)
        text = (root / 'prompts/supervisor.md').read_text()
        self.assertNotIn('Im Detached-Modus', text)
        self.assertIn('Freier Dialog und ungebundene Fragen', text)


if __name__ == '__main__':
    unittest.main()
