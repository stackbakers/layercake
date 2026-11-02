import unittest
from dataclasses import replace

from mdma.config import AutomationProfile
from mdma.removable import Filesystem
from mdma.service_scheduler import DiscoveryScheduler


def device(n, uuid=None):
    return Filesystem('/block/' + str(n), '/drive/' + str(n), 'reader' + str(n),
                      '/dev/x' + str(n), n, uuid or str(n), '', (1, 2, '', 100), ())


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.devices = []
        self.profiles = [AutomationProfile('one', '1', '', False),
                         AutomationProfile('two', '2', '', False)]
        self.scheduler = DiscoveryScheduler(lambda: list(self.devices), lambda: self.profiles)

    def discover(self, now=0):
        self.scheduler.changed(now)
        self.scheduler.poll(now + 0.5)

    def test_debounce_startup_unknown_and_no_repeat(self):
        self.devices = [device(1), device(3)]
        self.scheduler.changed(0)
        self.scheduler.changed(.4)
        self.scheduler.poll(.8)
        self.assertEqual(self.scheduler.take_ready(), [])
        self.scheduler.poll(.9)
        item, = self.scheduler.take_ready()
        self.assertEqual(item.profile, 'one')
        self.scheduler.finished(item.generation)
        self.discover(1)
        self.assertEqual(self.scheduler.take_ready(), [])
        self.devices = []
        self.discover(2)
        self.devices = [device(1)]
        self.discover(3)
        self.assertEqual(len(self.scheduler.take_ready()), 1)

    def test_ambiguous_and_stale_snapshot(self):
        self.devices = [device(1)]
        self.profiles.append(AutomationProfile('duplicate', '1', '', False))
        self.discover()
        self.assertEqual(self.scheduler.take_ready(), [])
        self.assertTrue(self.scheduler.errors)
        self.devices = []
        self.discover(1)
        self.profiles.pop()
        self.devices = [device(1)]
        self.discover(2)
        self.devices = [replace(device(1), media_generation=(2, 3, '', 100))]
        self.assertEqual(self.scheduler.take_ready(), [])

    def test_capacity_and_exit_acknowledgement(self):
        self.devices = [device(1), device(2)]
        self.discover()
        first, = self.scheduler.take_ready()
        self.assertEqual(self.scheduler.take_ready(), [])
        self.scheduler.finished(first.generation)
        second, = self.scheduler.take_ready()
        self.assertEqual(second.profile, 'two')

    def test_parallel_cards(self):
        self.scheduler = DiscoveryScheduler(lambda: self.devices, lambda: self.profiles,
                                            concurrency=2)
        self.devices = [device(1), device(2)]
        self.discover()
        self.assertEqual(len(self.scheduler.take_ready()), 2)

    def test_reinserted_busy_source_does_not_block_other_card(self):
        self.scheduler = DiscoveryScheduler(lambda: self.devices, lambda: self.profiles,
                                            concurrency=2)
        self.devices = [device(1)]
        self.discover()
        first, = self.scheduler.take_ready()
        self.devices = []
        self.discover(1)
        self.devices = [device(1), device(2)]
        self.discover(2)
        second, = self.scheduler.take_ready()
        self.assertEqual(second.profile, 'two')
        self.scheduler.finished(first.generation)
        again, = self.scheduler.take_ready()
        self.assertEqual(again.profile, 'one')

    def test_discovery_error_is_retryable(self):
        calls = []

        def snapshot():
            calls.append(1)
            if len(calls) == 1:
                raise OSError('unavailable')
            return [device(1)]

        self.scheduler = DiscoveryScheduler(snapshot, lambda: self.profiles)
        self.scheduler.changed(0)
        with self.assertRaises(OSError):
            self.scheduler.poll(.5)
        self.scheduler.poll(.6)
        self.assertEqual(len(self.scheduler.take_ready()), 1)


if __name__ == '__main__':
    unittest.main()
