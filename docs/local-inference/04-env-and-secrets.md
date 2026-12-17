# Environment & secrets (local inference service)

Every secret lives in an environment variable on your PC (set in `run.bat`, which
is gitignored). Nothing secret goes in the frontend, in git, or in logs - the
service silences request logging and `LocalSettings` hides tokens/keys from
`repr`. The cloud backend's own env (on Render) is unchanged for the
quick-tunnel path.

## Local PC environment variables

| Variable | Needed for | Notes |
|---|---|---|
| `VOICE_BACKEND_URL` | registration | e.g. `https://voice-tool-api-mqcs.onrender.com` |
| `VOICE_COLAB_TOKEN` | registration + passphrase fetch | site -> profile menu -> "Copy Colab token" (secret) |
| `VOICE_PASSPHRASE` | `/speak` auth | **leave unset** - the launcher fetches it from the backend so it always matches. Set only for offline testing (secret) |
| `VOICE_SERVICE_HOST` | bind | default `127.0.0.1` |
| `VOICE_SERVICE_PORT` | bind | default `9900` (cloudflared points here) |
| `VOICE_MAX_CHARS` | request limit | default `1000` |
| `VOICE_GEN_TIMEOUT_S` | generation timeout | default `180` |
| `VOICE_HEARTBEAT_S` | re-register cadence | default `120` (backend treats >5 min old as offline) |
| `VOICE_CLOUDFLARED` | tunnel | full path to `cloudflared.exe` if not on PATH |
| `B2_KEY_ID` | fine-tuned weights | **read-only** B2 key id (secret) |
| `B2_APP_KEY` | fine-tuned weights | **read-only** B2 application key (secret) |
| `B2_BUCKET` | fine-tuned weights | the bucket holding the weights |
| `B2_ENDPOINT` | fine-tuned weights | the bucket's S3 endpoint URL |
| `B2_REGION` | fine-tuned weights | optional |
| `VOICE_WEIGHTS_CACHE` | weight cache | default `weights_cache` (gitignored) |

The `B2_*` and cache vars are **only needed once you serve fine-tuned weights**.
Local zero-shot from a reference file needs none of them, and boto3 is imported
lazily so it does not even need to be installed until then.

## B2 bucket layout for voices

Each voice's assets live under a per-account prefix (mirrors the backend's
`accounts/<id>/...` namespacing):

```
accounts/<account_id>/voices/<voice>/
    reference.wav      # zero-shot: the reference clip
    reference.txt      # zero-shot: the exact transcript of that clip
    gpt.ckpt           # fine-tuned: the trained GPT weights
    sovits.pth         # fine-tuned: the trained SoVITS weights
```

The resolver downloads a voice once, caches it under
`VOICE_WEIGHTS_CACHE/<account_id>/<voice>/`, and reuses it. It picks
**fine-tuned** if both weights are present, otherwise **zero-shot** from the
reference. Training on Kaggle/Colab (later) just uploads `gpt.ckpt` + `sovits.pth`
into the voice's prefix; nothing in the service changes.

## Access control

`account_id` and `voice` are validated against `^[A-Za-z0-9_-]+$`, so a request
can only ever reach assets under its own `accounts/<id>/voices/<voice>/` prefix -
no `..`, no slashes, no crossing into another account's namespace. An invalid id
is refused before any download.

## Creating the read-only B2 key (when you reach fine-tuned weights)

In Backblaze: create an **application key** restricted to the weights bucket with
**read-only** (listBuckets/listFiles/readFiles) capability - never a
read-write/master key. Put its id/secret in `B2_KEY_ID` / `B2_APP_KEY` in
`run.bat`. If it ever leaks, it can only read that one bucket, and you rotate it
in Backblaze.
