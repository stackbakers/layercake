import os
import shutil
import subprocess
import sys
import unittest
import json
from types import SimpleNamespace
from unittest.mock import Mock

from mdma.service_notifications import result_message
from mdma.service_dbus import AutomationNotifications, JobNotifications


class JobNotificationsTest(unittest.TestCase):
    def setUp(self):
        self.notifier = Mock()
        self.busy = False
        self.forwarder = JobNotifications(self.notifier,
            SimpleNamespace(_occupies_slot=lambda row: self.busy))
        self.row = {'job_id': 'job', 'sequence': 1, 'phase': 'completed',
                    'outcome': 'completed', 'request': '{}', 'snapshot': json.dumps({
                        'result': {'backup_coverage': {'selected_media_confirmed': True,
                                                       'whole_card_covered': False}}})}

    def test_completion_waits_for_worker_and_preserves_unknown_files(self):
        self.busy = True
        self.forwarder.observe(self.row)
        self.notifier.notify_result.assert_not_called()
        self.busy = False
        self.forwarder.observe(self.row)
        self.forwarder.observe(self.row)
        self.notifier.notify_result.assert_called_once_with('completed', unknown_files=True)

    def test_unconfirmed_completion_is_not_reported_as_saved(self):
        self.row['snapshot'] = '{}'
        self.forwarder.observe(self.row)
        self.notifier.notify_result.assert_not_called()

    def test_actionable_events_are_deduplicated_by_sequence(self):
        self.row['outcome'] = 'failed'
        self.forwarder.observe(self.row)
        self.forwarder.observe(self.row)
        self.row.update(outcome='waiting', sequence=2)
        self.forwarder.observe(self.row)
        self.assertEqual([call.args for call in self.notifier.notify_result.call_args_list],
                         [('failed',), ('waiting',)])

    def test_repeated_progress_does_not_repeat_actionable_notification(self):
        self.row['outcome'] = 'waiting'
        self.forwarder.observe(self.row)
        self.row['sequence'] += 1
        self.forwarder.observe(self.row)
        self.assertEqual(self.notifier.notify_result.call_count, 1)
        self.row['outcome'] = 'running'
        self.forwarder.observe(self.row)
        self.row['outcome'] = 'waiting'
        self.forwarder.observe(self.row)
        self.assertEqual(self.notifier.notify_result.call_count, 2)
        # A short retry can finish between polls, without an observed running row.
        self.row['current_attempt'] = 'new-attempt'
        self.forwarder.observe(self.row)
        self.assertEqual(self.notifier.notify_result.call_count, 3)

    def test_automation_errors_are_reported_once_until_resolved(self):
        forwarder = AutomationNotifications(self.notifier)
        device = {'device_id': '/device', 'automation_error': {'code': 'profile_configuration'}}
        forwarder.observe([device])
        forwarder.observe([device])
        self.assertEqual(self.notifier.notify_automation_error.call_count, 1)
        forwarder.observe([dict(device, automation_error=None)])
        forwarder.observe([device])
        self.assertEqual(self.notifier.notify_automation_error.call_count, 2)


class NotificationMessagesTest(unittest.TestCase):
    def test_completion_does_not_claim_unmount_or_full_coverage(self):
        _, body = result_message("completed", unknown_files=True)
        self.assertIn("Other files may not be backed up", body)
        self.assertNotIn("unmounted", body)

    def test_unmount_failure_is_separate_from_saved_media(self):
        _, body = result_message("completed", removal="failed")
        self.assertIn("Selected media were saved", body)
        self.assertIn("could not be unmounted", body)

    def test_unknown_files_remain_visible_after_unmount(self):
        _, body = result_message("completed_with_issues", removal="unmounted")
        self.assertIn("Other files may not be backed up", body)
        self.assertIn("medium was unmounted", body)

    def test_incomplete_import_cannot_report_removal(self):
        with self.assertRaises(ValueError):
            result_message("failed", removal="unmounted")
        with self.assertRaises(ValueError):
            result_message("running")

    @unittest.skipUnless(shutil.which("dbus-run-session"), "dbus-run-session unavailable")
    def test_absent_notification_service_in_private_bus_process(self):
        code = '''
from gi.repository import Gio, GLib
from mdma.service_notifications import DesktopNotifier
bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
notifier = DesktopNotifier(bus)
notifier.notify_result("completed")
loop = GLib.MainLoop()
GLib.timeout_add(500, lambda: (loop.quit(), False)[1])
loop.run()
print("completed")
'''
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(sys.path)
        result = subprocess.run(["dbus-run-session", "--", sys.executable, "-c", code],
                                env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "completed")
