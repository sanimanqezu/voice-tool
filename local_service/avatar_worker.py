"""The local avatar worker: pull a job, render it, report back.

Pull-based so no multi-minute HTTP call is held open across the quick tunnel.
Runs the engine under the shared GPU ModelManager, so the voice model is unloaded
before SadTalker loads and the GPU is freed afterwards. Every outcome is reported
to the backend: completed (video uploaded), failed (recoverable OOM vs not), or
left cancelled. The engine is injected, so SadTalker can be swapped later.
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))  # so bare imports work when run as a script

from avatar_engine import AvatarCancelled, AvatarOOM  # noqa: E402

_EXT_BY_CTYPE = {"image/png": "png", "image/jpeg": "jpg"}


def _ext_for(content_type: str) -> str:
    return _EXT_BY_CTYPE.get(content_type, "png")


def process_job(job, *, client, engine, manager, workdir) -> str:
    """Render one job to completion and report the outcome. Returns
    'completed' | 'failed' | 'cancelled'. Never raises - a failure is reported,
    not propagated, so one bad job never crashes the worker."""
    jid = job["id"]
    workdir = Path(workdir)
    try:
        audio = client.fetch_job_audio(jid)
        portrait, content_type = client.fetch_portrait(job["portrait_id"])
        audio_path = workdir / "audio.wav"
        img_path = workdir / ("portrait." + _ext_for(content_type))
        out_path = workdir / "out.mp4"
        audio_path.write_bytes(audio)
        img_path.write_bytes(portrait)

        def is_cancelled():
            return bool(client.heartbeat(jid, None).get("cancel_requested"))

        # One GPU task at a time: this unloads the voice model first if resident.
        with manager.use("avatar", loader=lambda: engine, unloader=lambda e: None):
            engine.generate(
                image_path=str(img_path), audio_path=str(audio_path), out_path=str(out_path),
                resolution=job.get("resolution", 256), settings=job.get("settings") or {},
                is_cancelled=is_cancelled,
            )
        client.complete(jid, str(out_path))
        return "completed"
    except AvatarCancelled:
        # The backend already set the job cancelled; nothing to report.
        return "cancelled"
    except AvatarOOM as e:
        client.fail(jid, str(e) or "gpu out of memory", recoverable=True)
        return "failed"
    except Exception as e:  # noqa: BLE001 - any engine/IO failure is reported, not fatal
        client.fail(jid, str(e) or "avatar generation failed", recoverable=False)
        return "failed"
    finally:
        # Hand VRAM back after the heavy job so the next speak has room.
        manager.release()


def run_once(*, client, engine, manager, workdir_root=None) -> bool:
    """Claim and process a single job. Returns True if one was processed, False
    if the queue was empty."""
    job = client.claim()
    if not job:
        return False
    workdir = tempfile.mkdtemp(dir=workdir_root)
    try:
        process_job(job, client=client, engine=engine, manager=manager, workdir=workdir)
    finally:
        _rmtree(workdir)
    return True


def _rmtree(path):
    try:
        import shutil
        shutil.rmtree(path, ignore_errors=True)
    except Exception:
        pass


def worker_loop(*, client, engine, manager, stop_event, idle_sleep=5.0, workdir_root=None):
    """Poll for jobs until stopped. Refuses to run an unavailable engine, so jobs
    are not claimed-and-failed when SadTalker is not installed."""
    if not engine.ready:
        return "engine-unavailable"
    while not stop_event.is_set():
        if hasattr(client, "announce"):
            client.announce(True)  # advertise availability so the UI can enable generation
        try:
            busy = run_once(client=client, engine=engine, manager=manager, workdir_root=workdir_root)
        except Exception:
            busy = False
        if not busy:
            stop_event.wait(idle_sleep)
    return "stopped"


def main(argv=None, *, env=None, load=None, run=None):
    """Runnable entrypoint: wire the client, the engine and the one shared GPU
    lock together and poll. Reads config from the environment; dependencies are
    injectable for tests. Returns a process exit code.

    While the engine is the NotReady stub (SadTalker not yet installed and
    benchmarked), worker_loop returns "engine-unavailable" immediately without
    touching the network, and this exits 0 with a clear message - it is not an
    error, just nothing to do yet.
    """
    import sys
    import threading

    env = os.environ if env is None else env
    backend = env.get("VOICE_BACKEND_URL")
    token = env.get("VOICE_ACCOUNT_TOKEN")
    if not backend or not token:
        print("avatar-worker: set VOICE_BACKEND_URL and VOICE_ACCOUNT_TOKEN", file=sys.stderr)
        return 2

    from avatar_client import AvatarClient
    from avatar_engine import load_engine
    from gpu import GPU_LOCK, ModelManager

    load = load or load_engine
    run = run or worker_loop

    engine = load(env)
    client = AvatarClient(backend, token)
    manager = ModelManager(lock=GPU_LOCK)
    stop_event = threading.Event()

    print(f"avatar-worker: engine '{getattr(engine, 'name', '?')}', ready={getattr(engine, 'ready', False)}")
    result = run(client=client, engine=engine, manager=manager, stop_event=stop_event)
    if result == "engine-unavailable":
        print(
            "avatar-worker: the avatar engine is not available yet - install and "
            "benchmark SadTalker (docs/local-inference/05-install-sadtalker-windows.md), "
            "then the real engine will be wired in. Nothing to do.",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":  # pragma: no cover
    import sys

    sys.exit(main())
