import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

import weekly

from workload import Capacity, Stopped, counters


class LoadTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform in ("darwin", "win32", "linux"), "Desktop platforms")
    def test_native_counters(self):
        total, idle, pressure = counters()
        self.assertGreater(total, 0)
        self.assertTrue(0 <= idle <= total)
        self.assertIsInstance(pressure, bool)

    def setUp(self):
        self.seconds = self.total = self.idle = 0
        self.read = Mock()
        self.gate = Capacity(self.read, lambda: self.seconds)

    def measure(self, usage, pressure=False, elapsed=0.5):
        self.seconds += elapsed
        self.total += 100
        self.idle += 100 - usage
        self.read.return_value = self.total, self.idle, pressure
        return self.gate.sample()

    def test_speed_and_sustained_recovery(self):
        self.assertEqual(self.measure(0), 500)
        self.assertFalse(self.gate.ready.is_set())
        for load, delay in [(10, 80), (30, 250), (50, 750), (69, 750)]:
            self.measure(load)
            self.assertTrue(self.gate.ready.is_set())
            self.assertEqual(self.gate.delay, delay)
            self.assertEqual(self.gate.auto_effort,{10:20,30:10,50:2,69:2}[load])
        self.assertEqual(self.measure(70), 2500)
        self.assertFalse(self.gate.ready.is_set())
        for load in (10, 10, 50, 10, 10):
            self.measure(load, elapsed=2.5)
            self.assertFalse(self.gate.ready.is_set())
        self.measure(10, elapsed=2.5)
        self.assertTrue(self.gate.ready.is_set())
        self.assertEqual(self.gate.delay, 80)
        self.assertEqual(self.gate.reason, "")

    def test_turbo_respects_pressure_and_saturation(self):
        self.gate.turbo=True
        self.measure(10)
        self.measure(10)
        self.assertEqual(self.gate.delay,10)
        self.measure(80)
        self.assertTrue(self.gate.ready.is_set())
        self.measure(95)
        self.assertFalse(self.gate.ready.is_set())
        self.measure(0,pressure=True)
        self.assertFalse(self.gate.ready.is_set())

    def test_memory_pressure_overrides_low_cpu(self):
        self.measure(1)
        self.measure(1)
        self.assertTrue(self.gate.ready.is_set())
        for pressure in (True, False, False, True, False, False):
            self.measure(1, pressure=pressure, elapsed=2.5)
            self.assertFalse(self.gate.ready.is_set())
        self.measure(1, elapsed=2.5)
        self.assertTrue(self.gate.ready.is_set())

    def test_no_work_on_missing_stale_or_reset_counters(self):
        self.read.side_effect = OSError()
        self.assertEqual(self.gate.sample(), 10000)
        self.assertFalse(self.gate.ready.is_set())
        self.read.side_effect = None
        self.measure(5)
        self.measure(5)
        self.assertTrue(self.gate.ready.is_set())
        self.measure(5, elapsed=100)
        self.assertFalse(self.gate.ready.is_set())
        self.measure(5)
        self.assertTrue(self.gate.ready.is_set())
        self.total = self.idle = 0
        self.measure(5)
        self.assertFalse(self.gate.ready.is_set())

    def test_stopped_job_does_not_fetch_weekly_batch(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            weekly.write_once(root / "slot.json", "1")
            self.measure(5)
            self.measure(5)
            with patch("weekly.get_json", return_value=weekly.read(weekly.SCHEDULE)), \
                    patch.object(weekly, "Dictionary", return_value=object()), \
                    patch.object(weekly, "collect") as collect, patch.object(weekly, "plan") as plan:
                def assigned(*args, **kwargs):
                    self.gate.stop()
                    return {"1": {"week": "2026-12-14", "slot": "1"}}
                plan.side_effect = assigned
                with self.assertRaises(Stopped):
                    weekly.tick(root, checkpoint=self.gate.checkpoint)
                collect.assert_not_called()

    def test_hold_requires_fresh_sample_and_stop_releases_sleepers(self):
        self.measure(5)
        self.measure(5)
        self.gate.hold()
        self.measure(5)
        self.assertFalse(self.gate.ready.is_set())
        with ThreadPoolExecutor(1) as worker:
            try:
                resume = worker.submit(self.gate.checkpoint)
                self.measure(5)
                resume.result(timeout=3)
                self.measure(99)
                cancel = worker.submit(self.gate.checkpoint)
            finally:
                self.gate.stop()
            with self.assertRaises(Stopped):
                cancel.result(timeout=3)
