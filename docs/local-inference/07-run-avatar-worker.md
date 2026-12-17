# Phase 4 - Run the local avatar worker (env, autostart, availability)

This describes how the talking-video work actually gets done: a small **local
worker** on your PC polls the backend for queued avatar jobs, renders each with
SadTalker on your GPU, and uploads the MP4. It authenticates with the **same
account token** the voice path uses - there is no separate worker credential,
and nothing GPU-related runs in the cloud.

> Status today: the worker, its HTTP client, the shared GPU lock, and the engine
> seam are built and tested (`local_service/avatar_worker.py`,
> `avatar_client.py`, `gpu.py`, `avatar_engine.py`). The engine itself is the
> honest `NotReadyAvatarEngine` stub until you finish the SadTalker benchmark
> (`06-benchmark-sadtalker.md`). While it is a stub, the worker reports
> "engine-unavailable" and the Studio page keeps the Generate button disabled -
> by design, so the UI never pretends to render a real video.

## How availability works (why the button is greyed out)

- The Studio page calls `GET /api/avatar/status`. It is `ready` only when your
  worker has sent a recent heartbeat **and** reported its engine is loaded.
- The worker sends that heartbeat (`POST /api/avatar/worker/heartbeat`,
  `{engine_ready: true}`) on every poll while it is running with a real engine.
- No worker running, or a stub engine → `ready: false` → the page shows the
  "not available yet" banner and disables generation. This is the truthful
  default and needs no extra configuration.

## Environment variables

**On the worker (your PC)** - set these before launching it:

| Variable | What | Example |
|----------|------|---------|
| `VOICE_BACKEND_URL` | The backend base URL (same one the frontend uses) | `https://voice-tool-api-mqcs.onrender.com` |
| `VOICE_ACCOUNT_TOKEN` | Your account token (the Colab token from the profile menu "Copy Colab token") | `vt_...` |
| `AVATAR_ENGINE` | Opt in to the real SadTalker engine. **Leave unset** until you have benchmarked it - unset keeps the honest "unavailable" stub | `sadtalker` |
| `SADTALKER_DIR` | Path to your SadTalker checkout (required when `AVATAR_ENGINE=sadtalker`) | `C:\sadtalker` |
| `SADTALKER_PYTHON` | Optional: the Python that has SadTalker's deps, if not the one running the worker | `C:\sadtalker\venv\Scripts\python.exe` |
| `PYTORCH_CUDA_ALLOC_CONF` | Keep OOM down on 4 GB | `max_split_size_mb:128` |

Keep the token out of Git and out of any logs - treat it like a password. It is
the same secret that lets the booth speak in your voice.

**On the backend (Render)** - optional caps, all have safe defaults, override
only if needed:

| Variable | Default | Meaning |
|----------|---------|---------|
| `AVATAR_MAX_IMAGE_BYTES` | 10 MB | Largest portrait upload |
| `AVATAR_MAX_AUDIO_BYTES` | 25 MB | Largest driving-audio upload |
| `AVATAR_MAX_AUDIO_SECONDS` | 120 | Longest driving audio |
| `AVATAR_MAX_VIDEO_BYTES` | 100 MB | Largest rendered video the worker may upload |

## Running it (once the real engine is in)

After the benchmark, `avatar_engine.load_engine()` returns the real SadTalker
engine instead of the stub, and a small entrypoint wires the pieces together:

```python
# the shape of the runnable entrypoint (added with the real engine)
client  = AvatarClient(os.environ["VOICE_BACKEND_URL"], os.environ["VOICE_ACCOUNT_TOKEN"])
engine  = load_engine(settings)          # real SadTalker, bench-tuned mode
manager = ModelManager(lock=GPU_LOCK)    # the one shared GPU lock
worker_loop(client=client, engine=engine, manager=manager, stop_event=stop)
```

You start it from the SadTalker conda env so Torch + checkpoints are importable:

```powershell
conda activate sadtalker
$env:VOICE_BACKEND_URL = "https://voice-tool-api-mqcs.onrender.com"
$env:VOICE_ACCOUNT_TOKEN = "<your token>"
$env:PYTORCH_CUDA_ALLOC_CONF = "max_split_size_mb:128"
python local_service\avatar_worker.py   # run from the repo root, like launch.py
```

The entrypoint already exists and runs today. With `AVATAR_ENGINE` unset it
prints a clear "engine not available yet" line and exits cleanly (0), doing
nothing. **After you benchmark SadTalker**, set `AVATAR_ENGINE=sadtalker` and
`SADTALKER_DIR`, and the same command renders jobs - the SadTalker engine code
is already present (`local_service/sadtalker_engine.py`), off by default and
unverified until your benchmark, so activating it is one env var, not a code
change. If `SADTALKER_DIR` has no `inference.py`, the worker reports unavailable
rather than failing jobs.

Leave the window open while you use the Studio. The GPT-SoVITS voice service and
this avatar worker can run on the same PC: the shared `GPU_LOCK` guarantees only
one of them touches the GPU at a time, loading its model on demand and unloading
before the other runs (the behaviour you confirmed in Part B of the benchmark).

## Autostart (optional, Windows Task Scheduler)

To have it start with your machine, wrap the launch in a `.bat` (set the env
vars, `conda activate`, run the module) and register it:

- Task Scheduler → Create Task → Triggers: **At log on** → Actions: start your
  `.bat` → check **Run only when user is logged on** (it needs your GPU session).

Do not store the token inside the committed `.bat`. Read it from a file outside
the repo, or set it as a user environment variable once
(`setx VOICE_ACCOUNT_TOKEN "<token>"`) and have the `.bat` read `%VOICE_ACCOUNT_TOKEN%`.

## Safety recap

- One shared GPU lock; voice and avatar never run on the GPU at once.
- The worker uses your account token only; the frontend never sees worker
  credentials.
- Portraits, driving audio, and videos stay in your account's private storage.
- Jobs are account-isolated and survive worker restarts (lease-based claim, so a
  crashed render is re-tried, not lost or double-run).
