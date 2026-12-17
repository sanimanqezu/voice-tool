import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import gpu  # noqa: E402


class ModelManagerTests(unittest.TestCase):
    def test_use_loads_and_returns_model(self):
        m = gpu.ModelManager(lock=threading.RLock())
        with m.use("voice", loader=lambda: "VOICE_MODEL", unloader=lambda x: None) as model:
            self.assertEqual(model, "VOICE_MODEL")
        self.assertEqual(m.resident, "voice")

    def test_same_model_not_reloaded(self):
        m = gpu.ModelManager(lock=threading.RLock())
        loads = []
        loader = lambda: loads.append(1) or "M"
        for _ in range(3):
            with m.use("voice", loader=loader, unloader=lambda x: None):
                pass
        self.assertEqual(len(loads), 1)

    def test_switching_model_unloads_previous(self):
        m = gpu.ModelManager(lock=threading.RLock())
        unloaded = []
        with m.use("voice", loader=lambda: "V", unloader=lambda x: unloaded.append(x)):
            pass
        with m.use("avatar", loader=lambda: "A", unloader=lambda x: None):
            pass
        self.assertEqual(unloaded, ["V"])  # voice freed before avatar loaded
        self.assertEqual(m.resident, "avatar")

    def test_lock_released_after_exception_in_body(self):
        m = gpu.ModelManager(lock=threading.RLock())
        with self.assertRaises(ValueError):
            with m.use("voice", loader=lambda: "V", unloader=lambda x: None):
                raise ValueError("inference blew up")
        # Lock must be free: a second use() succeeds without deadlock.
        with m.use("voice", loader=lambda: "V2", unloader=lambda x: None) as model:
            self.assertEqual(model, "V")  # still resident (load failure didn't happen)

    def test_release_unloads_current(self):
        m = gpu.ModelManager(lock=threading.RLock())
        unloaded = []
        with m.use("avatar", loader=lambda: "A", unloader=lambda x: unloaded.append(x)):
            pass
        m.release()
        self.assertIsNone(m.resident)
        self.assertEqual(unloaded, ["A"])

    def test_use_is_mutually_exclusive(self):
        m = gpu.ModelManager(lock=threading.RLock())
        inside = {"count": 0, "max": 0}
        guard = threading.Lock()

        def body():
            with m.use("voice", loader=lambda: "V", unloader=lambda x: None):
                with guard:
                    inside["count"] += 1
                    inside["max"] = max(inside["max"], inside["count"])
                time.sleep(0.02)
                with guard:
                    inside["count"] -= 1

        threads = [threading.Thread(target=body) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(inside["max"], 1)  # never two GPU tasks at once


if __name__ == "__main__":
    unittest.main()
