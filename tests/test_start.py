import threading
import unittest
from unittest import mock

from nova import start


class TendTest(unittest.TestCase):
    def test_starts_its_own_engine_when_the_one_it_found_goes_away(self):
        stopping, holder = threading.Event(), [None]
        states = iter([True, False])  # running, then gone; after the restart it stays up
        started = object()
        def running():
            try:
                return next(states)
            except StopIteration:
                stopping.set()
                return True
        with mock.patch.object(start, "running", side_effect=running), \
                mock.patch.object(start, "start_ollama", return_value=started) as launch:
            start.tend(holder, stopping, interval=0)
        self.assertEqual(launch.call_count, 1)
        self.assertIs(holder[0], started)

    def test_leaves_a_healthy_engine_alone_and_survives_a_failed_start(self):
        stopping, holder = threading.Event(), [None]
        calls = []
        def running():
            calls.append(1)
            if len(calls) > 3:
                stopping.set()
            return len(calls) == 1
        with mock.patch.object(start, "running", side_effect=running), \
                mock.patch.object(start, "start_ollama", side_effect=SystemExit("not installed")):
            start.tend(holder, stopping, interval=0)  # must not raise
        self.assertIsNone(holder[0])


if __name__ == "__main__":
    unittest.main()
