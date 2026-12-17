import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import avatar_engine  # noqa: E402
import avatar_worker  # noqa: E402
import gpu  # noqa: E402


class FakeClient:
    def __init__(self, jobs=None, audio=b"WAVDATA", portrait=(b"PNGDATA", "image/png"), cancel=False):
        self._jobs = list(jobs or [])
        self.audio = audio
        self.portrait = portrait
        self.cancel = cancel
        self.completed = []
        self.failed = []
        self.heartbeats = 0

    def claim(self):
        return self._jobs.pop(0) if self._jobs else None

    def fetch_job_audio(self, jid):
        return self.audio

    def fetch_portrait(self, pid):
        return self.portrait

    def heartbeat(self, jid, progress=None):
        self.heartbeats += 1
        return {"cancel_requested": self.cancel, "status": "processing"}

    def complete(self, jid, video_path):
        with open(video_path, "rb") as f:
            self.completed.append((jid, f.read()))

    def fail(self, jid, error, recoverable):
        self.failed.append((jid, error, recoverable))


def job(jid="j1", **kw):
    return {"id": jid, "portrait_id": "p1", "resolution": 256, "settings": {}, **kw}


def mgr():
    return gpu.ModelManager(lock=threading.RLock())


class ProcessJobTests(unittest.TestCase):
    def setUp(self):
        self.wd = Path(tempfile.mkdtemp())

    def test_completed_uploads_video(self):
        client = FakeClient()
        engine = avatar_engine.FakeAvatarEngine(out_bytes=b"MP4OUT")
        result = avatar_worker.process_job(job(), client=client, engine=engine, manager=mgr(), workdir=self.wd)
        self.assertEqual(result, "completed")
        self.assertEqual(client.completed, [("j1", b"MP4OUT")])
        self.assertEqual(client.failed, [])

    def test_oom_fails_recoverably(self):
        client = FakeClient()
        engine = avatar_engine.FakeAvatarEngine(raises=avatar_engine.AvatarOOM("cuda oom"))
        result = avatar_worker.process_job(job(), client=client, engine=engine, manager=mgr(), workdir=self.wd)
        self.assertEqual(result, "failed")
        self.assertEqual(len(client.failed), 1)
        self.assertTrue(client.failed[0][2])  # recoverable

    def test_other_error_fails_non_recoverably(self):
        client = FakeClient()
        engine = avatar_engine.FakeAvatarEngine(raises=avatar_engine.AvatarError("bad image"))
        result = avatar_worker.process_job(job(), client=client, engine=engine, manager=mgr(), workdir=self.wd)
        self.assertEqual(result, "failed")
        self.assertFalse(client.failed[0][2])  # not recoverable

    def test_not_ready_engine_fails_the_job(self):
        client = FakeClient()
        engine = avatar_engine.NotReadyAvatarEngine()
        result = avatar_worker.process_job(job(), client=client, engine=engine, manager=mgr(), workdir=self.wd)
        self.assertEqual(result, "failed")
        self.assertFalse(client.failed[0][2])

    def test_cancellation_is_reported_as_cancelled(self):
        client = FakeClient(cancel=True)
        engine = avatar_engine.FakeAvatarEngine()  # honours is_cancelled -> raises AvatarCancelled
        result = avatar_worker.process_job(job(), client=client, engine=engine, manager=mgr(), workdir=self.wd)
        self.assertEqual(result, "cancelled")
        self.assertEqual(client.completed, [])

    def test_frees_gpu_after_job(self):
        client = FakeClient()
        engine = avatar_engine.FakeAvatarEngine()
        m = mgr()
        avatar_worker.process_job(job(), client=client, engine=engine, manager=m, workdir=self.wd)
        self.assertIsNone(m.resident)  # released VRAM

    def test_unloads_resident_voice_model_before_avatar(self):
        client = FakeClient()
        engine = avatar_engine.FakeAvatarEngine()
        m = mgr()
        unloaded = []
        with m.use("voice", loader=lambda: "V", unloader=lambda x: unloaded.append(x)):
            pass
        avatar_worker.process_job(job(), client=client, engine=engine, manager=m, workdir=self.wd)
        self.assertEqual(unloaded, ["V"])  # voice freed to make room for avatar


class RunOnceTests(unittest.TestCase):
    def test_run_once_processes_one_then_reports_idle(self):
        client = FakeClient(jobs=[job("j1")])
        engine = avatar_engine.FakeAvatarEngine()
        m = mgr()
        self.assertTrue(avatar_worker.run_once(client=client, engine=engine, manager=m))
        self.assertFalse(avatar_worker.run_once(client=client, engine=engine, manager=m))
        self.assertEqual(client.completed[0][0], "j1")


class MainTests(unittest.TestCase):
    def test_missing_env_returns_error_code(self):
        self.assertEqual(avatar_worker.main(env={}), 2)
        self.assertEqual(avatar_worker.main(env={"VOICE_BACKEND_URL": "x"}), 2)

    def test_stub_engine_runs_cleanly(self):
        # Real load_engine returns the NotReady stub; worker_loop returns
        # "engine-unavailable" without touching the network. Clean exit 0.
        code = avatar_worker.main(env={"VOICE_BACKEND_URL": "https://x", "VOICE_ACCOUNT_TOKEN": "tok"})
        self.assertEqual(code, 0)

    def test_ready_engine_invokes_worker_loop(self):
        calls = {}

        def fake_run(*, client, engine, manager, stop_event, **kw):
            calls["ran"] = engine.ready
            return "stopped"

        code = avatar_worker.main(
            env={"VOICE_BACKEND_URL": "https://x", "VOICE_ACCOUNT_TOKEN": "tok"},
            load=lambda settings: avatar_engine.FakeAvatarEngine(ready=True),
            run=fake_run,
        )
        self.assertEqual(code, 0)
        self.assertTrue(calls["ran"])


if __name__ == "__main__":
    unittest.main()
