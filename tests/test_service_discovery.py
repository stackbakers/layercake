import queue
import threading
import unittest

from mdma.service_discovery import AsyncDiscovery


class BlockingDevices:
    def __init__(self):
        self.calls = queue.Queue()
        self.responses = queue.Queue()

    def devices(self):
        self.calls.put(threading.get_ident())
        result = self.responses.get(timeout=5)
        if isinstance(result, Exception):
            raise result
        return result


class AsyncDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.source = BlockingDevices()
        self.mainloop = queue.Queue()
        self.changes = []
        self.discovery = AsyncDiscovery(self.source, self.mainloop.put, self.changes.append)
        self.addCleanup(self.discovery.close)

    def complete(self, result):
        self.source.responses.put(result)
        self.mainloop.get(timeout=2)()

    def test_nonblocking_coalescing_and_generation_race(self):
        first = self.discovery.request_refresh()
        self.source.calls.get(timeout=2)
        self.assertFalse(self.discovery.snapshot().ready)
        second = self.discovery.request_refresh()
        third = self.discovery.request_refresh()
        self.assertEqual((first, second, third), (1, 2, 3))
        self.complete(["stale"])
        self.assertEqual(self.changes, [])
        self.source.calls.get(timeout=2)
        self.assertTrue(self.source.calls.empty())
        self.complete(["current"])
        snapshot = self.discovery.snapshot()
        self.assertEqual((snapshot.devices, snapshot.generation, snapshot.ready),
                         (("current",), third, True))
        self.assertEqual(self.changes, [snapshot])
        self.assertTrue(self.source.calls.empty())

    def test_invalidation_discards_inflight_and_clears_cache(self):
        self.discovery.request_refresh()
        self.source.calls.get(timeout=2)
        self.complete(["old"])
        self.assertTrue(self.discovery.snapshot().ready)
        self.discovery.request_refresh()
        self.source.calls.get(timeout=2)
        self.discovery.invalidate()
        snapshot = self.discovery.snapshot()
        self.assertFalse(snapshot.ready)
        self.assertEqual(snapshot.devices, ())
        self.complete(["stale"])
        self.assertEqual(len(self.changes), 1)
        self.assertTrue(self.source.calls.empty())

    def test_error_is_sanitized_and_recovery_works(self):
        self.discovery.request_refresh()
        self.source.calls.get(timeout=2)
        self.complete(OSError("private details"))
        snapshot = self.discovery.snapshot()
        self.assertEqual(snapshot.error, "unavailable")
        self.assertFalse(snapshot.ready)
        self.assertEqual(snapshot.devices, ())
        self.discovery.request_refresh()
        self.source.calls.get(timeout=2)
        self.complete(["recovered"])
        self.assertTrue(self.discovery.snapshot().ready)
        self.assertIsNone(self.discovery.snapshot().error)

    def test_snapshots_are_defensive_copies(self):
        original = [{"mounts": ["one"]}]
        self.discovery.request_refresh()
        self.source.calls.get(timeout=2)
        self.complete(original)
        original[0]["mounts"].append("external")
        self.changes[0].devices[0]["mounts"].append("callback")
        self.discovery.snapshot().devices[0]["mounts"].append("caller")
        self.assertEqual(self.discovery.snapshot().devices, ({"mounts": ["one"]},))

    def test_close_discards_pending_result_and_rejects_requests(self):
        self.discovery.request_refresh()
        self.source.calls.get(timeout=2)
        self.discovery.close()
        self.complete(["late"])
        self.assertEqual(self.changes, [])
        self.assertFalse(self.discovery.snapshot().ready)
        with self.assertRaises(RuntimeError):
            self.discovery.request_refresh()
        self.discovery.close()


if __name__ == "__main__":
    unittest.main()
