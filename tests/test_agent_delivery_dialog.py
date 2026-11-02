"""Channel races, authorization, durable waiting and independent digest delivery."""
import concurrent.futures
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '.agents/skills/delegate-change/scripts'))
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


if __name__ == '__main__':
    unittest.main()
