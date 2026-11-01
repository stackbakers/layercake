"""Channel races, authorization, durable waiting and independent digest delivery."""
import concurrent.futures
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '.agents/skills/delegate-change/scripts'))
from delivery.dialog import Mailbox, Telegram, incoming, flush, wait, command
from delivery.config import DeliveryError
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
        self.api = FakeAPI()

    def receive(self, text, user=7, chat=7):
        incoming(self.box, self.api, {'message': {'text': text,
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

    def test_cli_accepts_dialog_operations(self):
        args = parser().parse_args(['dialog', 'ask', '--run-id', 'run', '--text', 'Question', '--option', 'One'])
        self.assertEqual(args.option, ['One'])


if __name__ == '__main__':
    unittest.main()
