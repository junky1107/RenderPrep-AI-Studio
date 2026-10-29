import sys
import tempfile
import threading
import unittest
from pathlib import Path


from runtime_paths import get_runtime_root

PORTABLE_ROOT = get_runtime_root()
if str(PORTABLE_ROOT) not in sys.path:
    sys.path.insert(0, str(PORTABLE_ROOT))

from app.gpu_scheduler import GPUScheduler, GPUWaitCancelled  # noqa: E402


class GPUSchedulerTests(unittest.TestCase):
    def test_material_render_has_priority_over_waiting_upscale_work(self):
        scheduler = GPUScheduler()
        order = []
        finished = threading.Event()

        def run(owner):
            with scheduler.acquire(owner):
                order.append(owner)
            if len(order) == 2:
                finished.set()

        with scheduler.acquire("upscale"):
            low_priority = threading.Thread(target=run, args=("upscale",), daemon=True)
            high_priority = threading.Thread(target=run, args=("material",), daemon=True)
            low_priority.start()
            self.assertTrue(scheduler.wait_for_waiters(1, timeout=2))
            high_priority.start()
            self.assertTrue(scheduler.wait_for_waiters(2, timeout=2))

        self.assertTrue(finished.wait(2))
        low_priority.join(2)
        high_priority.join(2)
        self.assertEqual(order, ["material", "upscale"])

    def test_waiting_render_can_be_cancelled_before_acquiring_gpu(self):
        scheduler = GPUScheduler()
        cancel_event = threading.Event()
        cancel_event.set()

        with self.assertRaises(GPUWaitCancelled):
            with scheduler.acquire("material", cancel_event=cancel_event):
                self.fail("cancelled render must not enter the GPU critical section")

        self.assertEqual(scheduler.waiting_count, 0)


if __name__ == "__main__":
    unittest.main()
