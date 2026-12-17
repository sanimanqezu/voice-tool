# Voice Dataset Manager - Backend Implementation Plan (Phase 3A)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the backend for a multi-session voice-dataset manager - datasets/sessions/segments in object storage, segment upload with validation + idempotency, a Colab-compatible export, persisted speech generations, and a non-destructive migration of existing clips - without touching the current booth, `/api/clips`, `/api/download`, the Colab notebook, or the old `dataset/` tree.

**Architecture:** Extend the existing single-file FastAPI app and the `Storage` abstraction. New data lives under `accounts/<id>/datasets/<dsid>/` and `accounts/<id>/generations/`. The backend stays a thin storage + API layer: it validates WAV headers (soundfile, already a dep) but does no resampling, segmentation, or transcription - the browser (Phase 3B) sends finished 24 kHz mono WAVs. Stats are cached in each dataset manifest and rebuildable from the segment objects.

**Tech Stack:** Python 3.11, FastAPI, uvicorn `--workers 1`, soundfile/numpy/scipy, boto3 (Backblaze B2), pytest against `LocalStorage`.

**Spec:** `docs/superpowers/specs/2026-12-17-voice-dataset-manager-design.md` (and its supplement sections 10-20); inspection facts in `docs/PHASE_3_IMPLEMENTATION_AUDIT.md`.

## Global Constraints

- Everything an account owns stays under `accounts/<id>/` (`accounts.account_base`). Re-check account → dataset → session → segment ownership on every request.
- **No new secret and no new secrets system.** Reuse the existing `S3_*` from the age vault.
- **No SQL database.** Object storage + JSON manifests only.
- **No server-side ML and no heavy audio processing** (supplement section 20): no Whisper, no resampling, no decode-to-samples of whole uploads. Header validation only.
- Run under `--workers 1`; use the existing process-local write lock for every manifest/audio write and extend it over related multi-object operations.
- **Do not modify** `training/voice_clone.ipynb`, `training/backend_client.py`, `POST /api/clips`, `GET /api/download`, or the existing `accounts/<id>/dataset/` tree.
- Apply the existing `MAX_UPLOAD_BYTES` cap and per-IP rate limiter to every new upload route.
- The existing test suite must stay green (`test_notebook_bootstrap.py` included).
- Commits authored **solely** as `Sanele Khanyile <sanimanqezu@gmail.com>`; **no** `Co-Authored-By: Claude` and **no** "Generated with" trailer. Commit with `-c commit.gpgsign=false`.
- Export clips are **24 kHz** (decision D1); migration **copies** old audio and leaves the old tree intact (decision D2).

## Review Focus

- **Idempotency-key reuse with a different payload** - same key + different audio checksum must return a conflict, never duplicate or overwrite a segment. (Task 2 test.)
- **Malformed / non-conforming upload** - a body that is not a mono 24 kHz PCM16 WAV is rejected and leaves **no** orphaned object or metadata. (Task 3 + Task 4 tests.)
- **Interrupted multi-object write** - audio is written before index/manifest so a crash never leaves metadata pointing at a missing object; a half-written manifest is detected, not trusted. (Task 1 + Task 2 tests.)
- **Partial delete** - if some objects fail to delete, the API reports failure and the index is not left claiming success. (Task 1 test.)
- **Interrupted migration re-run** - re-running resumes, creates no duplicates, and verifies imported count against the source. (Task 7 test.)

---

### Task 1: Dataset model, index, manifest (safe CRUD + delete)

**Files:**
- Create: `server/datasets.py`
- Test: `server/tests/test_datasets.py`

**Interfaces:**
- Consumes: `accounts.account_base(account_id)`; `storage` Protocol (`put/get/exists/list/delete`).
- Produces:
  - `datasets_index_key(account_id) -> str` = `account_base + "datasets/index.json"`
  - `dataset_prefix(account_id, dataset_id) -> str` = `account_base + "datasets/<dataset_id>/"`
  - `manifest_key(account_id, dataset_id) -> str`
  - `list_datasets(storage, account_id) -> list[dict]` - each `{id, name, created_at, active, stats}`
  - `create_dataset(storage, account_id, name, now) -> dict`
  - `rename_dataset(storage, account_id, dataset_id, name) -> dict`
  - `set_active(storage, account_id, dataset_id) -> None`
  - `get_manifest(storage, account_id, dataset_id) -> dict` - raises `DatasetNotFound` if absent, `ManifestCorrupt` if unparseable/wrong-shape
  - `delete_dataset(storage, account_id, dataset_id) -> dict` - returns `{deleted: int, failed: list[str]}`
  - `EMPTY_STATS` = `{segment_count:0, total_seconds:0.0, usable_seconds:0.0, transcribed_count:0, flagged_count:0, needs_review_count:0, updated_at: <now>}`
  - Exceptions: `InvalidInput`, `DatasetNotFound`, `ManifestCorrupt`

- [ ] **Step 1: Write failing tests**

```python
def test_create_then_list_returns_dataset_with_empty_stats(storage):
    d = datasets.create_dataset(storage, "acc1", "My Voice v1", now=1000.0)
    assert d["name"] == "My Voice v1" and d["active"] is True
    got = datasets.list_datasets(storage, "acc1")
    assert [x["id"] for x in got] == [d["id"]]
    assert got[0]["stats"]["segment_count"] == 0

def test_set_active_makes_exactly_one_active(storage):
    a = datasets.create_dataset(storage, "acc1", "A", now=1.0)
    b = datasets.create_dataset(storage, "acc1", "B", now=2.0)
    datasets.set_active(storage, "acc1", a["id"])
    actives = [x["id"] for x in datasets.list_datasets(storage, "acc1") if x["active"]]
    assert actives == [a["id"]]

def test_get_manifest_missing_raises(storage):
    with pytest.raises(datasets.DatasetNotFound):
        datasets.get_manifest(storage, "acc1", "nope")

def test_get_manifest_corrupt_raises(storage):
    storage.put(datasets.manifest_key("acc1", "d1"), b"{not json")
    with pytest.raises(datasets.ManifestCorrupt):
        datasets.get_manifest(storage, "acc1", "d1")

def test_delete_reports_failures_and_keeps_index_entry(storage, monkeypatch):
    d = datasets.create_dataset(storage, "acc1", "A", now=1.0)
    storage.put(datasets.dataset_prefix("acc1", d["id"]) + "segments/x.wav", b"RIFF")
    # make one delete fail
    monkeypatch.setattr(storage, "delete", raising_delete_for("x.wav", storage))
    report = datasets.delete_dataset(storage, "acc1", d["id"])
    assert report["failed"]
    assert d["id"] in [x["id"] for x in datasets.list_datasets(storage, "acc1")]  # not falsely removed
```

- [ ] **Step 2: Run to verify they fail** - `pytest server/tests/test_datasets.py -v` - Expected: FAIL (module/functions missing).
- [ ] **Step 3: Implement `server/datasets.py`.** IDs via `secrets.token_hex(8)`. Index and manifest are JSON objects; name is trimmed and non-empty (`InvalidInput` otherwise). `create_dataset` writes the manifest first, then appends to the index (so a crash never leaves an index entry without a manifest); it sets the new dataset active and clears others. The manifest includes `segment_config` = `{min_s: 3.0, target_s: 8.0, max_s: 12.0}` (supplement 11.1, configurable per dataset) and `stats` = `EMPTY_STATS`. `get_manifest` treats `KeyError`→`DatasetNotFound`, `ValueError`/missing keys→`ManifestCorrupt`. `delete_dataset` lists the dataset prefix, deletes each object collecting failures, and **only removes the index entry when `failed` is empty**.
- [ ] **Step 4: Run to verify pass** - `pytest server/tests/test_datasets.py -v` - Expected: PASS.
- [ ] **Step 5: Commit** - `git -c commit.gpgsign=false commit -m "feat(datasets): dataset index, manifest and safe delete"`

---

### Task 2: Sessions + segments (add/list/get/update/delete, idempotency, stats roll-up)

**Files:**
- Modify: `server/datasets.py`
- Test: `server/tests/test_datasets.py`

**Interfaces:**
- Consumes: Task 1 functions; `hashlib.sha256`.
- Produces:
  - `create_session(storage, account_id, dataset_id, source, original_name, now) -> dict` - `source in {"record","upload"}`; returns `{id, source, original_name, created_at, segment_ids:[]}`
  - `put_session_original(storage, account_id, dataset_id, session_id, data, ext) -> str` - stores `sessions/<sid>/original.<ext>` (supplement 11.4; caller skips it when source audio equals the segment)
  - `add_segment(storage, account_id, dataset_id, *, wav_bytes, transcript, transcript_source, duration_s, quality, session_id, idempotency_key, now) -> dict` - returns `{id, duplicate: bool}`. `quality` = `{rms, peak, clipped_pct, silence_ratio, too_short}`. Writes the WAV object first, then the segment JSON, then refreshes the manifest stats roll-up.
  - `list_segments(storage, account_id, dataset_id) -> list[dict]`
  - `get_segment(storage, account_id, dataset_id, segment_id) -> dict`
  - `get_segment_audio(storage, account_id, dataset_id, segment_id) -> bytes`
  - `update_transcript(storage, account_id, dataset_id, segment_id, transcript, now) -> dict` - sets `transcript`, `transcript_source="typed"`, `reviewed=True`, `transcript_modified_at=now`
  - `delete_segment(storage, account_id, dataset_id, segment_id) -> None`
  - `rebuild_stats(storage, account_id, dataset_id) -> dict`
  - `is_usable(segment: dict, *, min_s: float, max_s: float) -> bool` - non-empty transcript AND `min_s <= duration_s <= max_s` AND not clipped
  - Exceptions add: `SegmentNotFound`, `IdempotencyConflict`

- [ ] **Step 1: Write failing tests**

```python
def test_add_segment_updates_rollup(storage):
    d = datasets.create_dataset(storage, "a", "A", now=1.0)
    s = datasets.create_session(storage, "a", d["id"], "upload", "memo.m4a", now=1.0)
    datasets.add_segment(storage, "a", d["id"], wav_bytes=wav(3.0), transcript="hello there",
        transcript_source="typed", duration_s=3.0, quality=clean_quality(), session_id=s["id"],
        idempotency_key="k1", now=2.0)
    m = datasets.get_manifest(storage, "a", d["id"])
    assert m["stats"]["segment_count"] == 1
    assert abs(m["stats"]["total_seconds"] - 3.0) < 1e-6
    assert m["stats"]["usable_seconds"] == pytest.approx(3.0)

def test_same_idempotency_key_same_payload_returns_existing(storage):
    d = datasets.create_dataset(storage, "a", "A", now=1.0)
    s = datasets.create_session(storage, "a", d["id"], "record", None, now=1.0)
    body = dict(wav_bytes=wav(3.0), transcript="x", transcript_source="typed",
        duration_s=3.0, quality=clean_quality(), session_id=s["id"], idempotency_key="dup", now=2.0)
    first = datasets.add_segment(storage, "a", d["id"], **body)
    second = datasets.add_segment(storage, "a", d["id"], **body)
    assert second["id"] == first["id"] and second["duplicate"] is True
    assert len(datasets.list_segments(storage, "a", d["id"])) == 1

def test_same_key_different_payload_conflicts(storage):
    d = datasets.create_dataset(storage, "a", "A", now=1.0)
    s = datasets.create_session(storage, "a", d["id"], "record", None, now=1.0)
    datasets.add_segment(storage, "a", d["id"], wav_bytes=wav(3.0), transcript="x",
        transcript_source="typed", duration_s=3.0, quality=clean_quality(), session_id=s["id"],
        idempotency_key="k", now=2.0)
    with pytest.raises(datasets.IdempotencyConflict):
        datasets.add_segment(storage, "a", d["id"], wav_bytes=wav(4.0), transcript="y",
            transcript_source="typed", duration_s=4.0, quality=clean_quality(), session_id=s["id"],
            idempotency_key="k", now=3.0)

def test_update_transcript_marks_reviewed(storage):
    # add an auto-draft segment, then correct it
    ...
    seg = datasets.update_transcript(storage, "a", d["id"], seg_id, "corrected text", now=5.0)
    assert seg["reviewed"] is True and seg["transcript_source"] == "typed"

def test_delete_segment_refreshes_rollup(storage):
    ...  # count returns to 0 and audio object is gone
```

- [ ] **Step 2: Run to verify they fail** - `pytest server/tests/test_datasets.py -v` - Expected: FAIL.
- [ ] **Step 3: Implement the session/segment functions.** Segment id `secrets.token_hex(8)`; audio key `segments/<id>.wav`, metadata key `segments/<id>.json`. Idempotency: keep `idempotency` map `{key: {segment_id, checksum}}` in the manifest; checksum = `sha256(wav_bytes).hexdigest()`; same key + matching checksum → return existing `{duplicate:True}`, same key + different checksum → `IdempotencyConflict`. Write audio object first, then segment JSON, then `rebuild_stats`-style roll-up update under the write lock. `rebuild_stats` lists `segments/*.json`, recomputes the roll-up from scratch, writes it into the manifest. `is_usable` uses the manifest's `segment_config` min/max (defaults 3.0/12.0).
- [ ] **Step 4: Run to verify pass** - `pytest server/tests/test_datasets.py -v` - Expected: PASS.
- [ ] **Step 5: Commit** - `git -c commit.gpgsign=false commit -m "feat(datasets): sessions, segments, idempotency and cached stats"`

---

### Task 3: Server-side WAV validation

**Files:**
- Modify: `server/audio.py`
- Test: `server/tests/test_audio.py`

**Interfaces:**
- Consumes: `soundfile`, `io`.
- Produces: `validate_training_wav(data: bytes, *, max_seconds: float = 12.0) -> ValidatedWav` where `ValidatedWav` is a dataclass `{ok: bool, reason: str | None, duration_s: float, sample_rate: int, channels: int, subtype: str}`. Rules: parses the header via `soundfile.info` on a `BytesIO`; `ok=False` with a reason when not a readable WAV, not mono, not 24000 Hz, not a PCM16 subtype, or longer than `max_seconds`. Never raises on bad bytes - returns `ok=False`.

- [ ] **Step 1: Write failing tests**

```python
def test_validate_accepts_mono_24k_pcm16():
    v = audio.validate_training_wav(mono_24k_pcm16_wav(seconds=3.0))
    assert v.ok and v.sample_rate == 24000 and v.channels == 1

def test_validate_rejects_stereo():
    assert audio.validate_training_wav(stereo_24k_wav()).ok is False

def test_validate_rejects_wrong_rate():
    assert audio.validate_training_wav(mono_48k_pcm16_wav()).ok is False

def test_validate_rejects_non_wav_bytes():
    v = audio.validate_training_wav(b"not audio at all")
    assert v.ok is False and v.reason

def test_validate_rejects_too_long():
    assert audio.validate_training_wav(mono_24k_pcm16_wav(seconds=20.0), max_seconds=12.0).ok is False
```

- [ ] **Step 2: Run to verify they fail** - `pytest server/tests/test_audio.py -k validate -v` - Expected: FAIL.
- [ ] **Step 3: Implement `validate_training_wav`.** Use `soundfile.info(io.BytesIO(data))`; map subtype check to `{"PCM_16"}`; wrap all soundfile errors into `ok=False, reason=...`.
- [ ] **Step 4: Run to verify pass** - `pytest server/tests/test_audio.py -k validate -v` - Expected: PASS.
- [ ] **Step 5: Commit** - `git -c commit.gpgsign=false commit -m "feat(audio): validate uploaded training WAV header"`

---

### Task 4: HTTP routes for datasets, sessions, segments

**Files:**
- Modify: `server/serve.py`
- Test: `server/tests/test_api.py`

**Interfaces:**
- Consumes: Task 1-3 functions; existing `require_account`, `MAX_UPLOAD_BYTES`, the rate limiter, `make_storage`.
- Produces (all require the account Bearer token; all re-check ownership; 404 on a dataset/segment not owned by the caller):
  - `GET /api/datasets` → `{datasets:[...]}`
  - `POST /api/datasets {name}` → `201 {id,...}`
  - `PATCH /api/datasets/{dsid} {name?, active?, segment_config?}` → `200 {...}` (`segment_config` lets the browser set per-dataset min/target/max segment lengths)
  - `DELETE /api/datasets/{dsid}` → `200 {deleted, failed}` (status `409`/`500`-style body when `failed` non-empty, and the dataset is kept)
  - `POST /api/datasets/{dsid}/sessions {source, original_name?}` → `201 {id}`
  - `POST /api/datasets/{dsid}/segments` (multipart: `audio` file + fields `transcript, transcript_source, duration_s, quality(json), session_id, idempotency_key`) → `201 {id, duplicate}`; `400` invalid WAV (Task 3), `409` idempotency conflict, `413` over cap
  - `GET /api/datasets/{dsid}/segments` → `{segments:[...]}`
  - `GET /api/datasets/{dsid}/segments/{sid}/audio` → `audio/wav`
  - `PATCH /api/datasets/{dsid}/segments/{sid} {transcript}` → `200 {...}`
  - `DELETE /api/datasets/{dsid}/segments/{sid}` → `204`

- [ ] **Step 1: Write failing tests** (FastAPI `TestClient`, `LocalStorage` via the existing fixture; auth with a signed token):

```python
def test_create_list_dataset_roundtrip(client, token):
    r = client.post("/api/datasets", json={"name": "A"}, headers=bearer(token)); assert r.status_code == 201
    r = client.get("/api/datasets", headers=bearer(token))
    assert [d["name"] for d in r.json()["datasets"]] == ["A"]

def test_segment_upload_rejects_bad_wav(client, token, dsid):
    r = client.post(f"/api/datasets/{dsid}/segments",
        files={"audio": ("s.wav", b"nope", "audio/wav")},
        data=valid_fields(), headers=bearer(token))
    assert r.status_code == 400

def test_segment_upload_idempotent(client, token, dsid):
    files = {"audio": ("s.wav", mono_24k_pcm16_wav(3.0), "audio/wav")}
    a = client.post(f"/api/datasets/{dsid}/segments", files=files, data=fields(key="k"), headers=bearer(token))
    b = client.post(f"/api/datasets/{dsid}/segments", files=files, data=fields(key="k"), headers=bearer(token))
    assert a.status_code == 201 and b.json()["duplicate"] is True

def test_other_account_cannot_read_segment(client, token, other_token, dsid, sid):
    assert client.get(f"/api/datasets/{dsid}/segments/{sid}/audio", headers=bearer(other_token)).status_code == 404

def test_delete_partial_failure_keeps_dataset(client, token, dsid, monkeypatch):
    # force one object delete to fail → response signals failure, GET still lists the dataset
    ...
```

- [ ] **Step 2: Run to verify they fail** - `pytest server/tests/test_api.py -k "dataset or segment" -v` - Expected: FAIL.
- [ ] **Step 3: Implement the routes in `serve.py`.** Reuse the existing account dependency and rate limiter; enforce `MAX_UPLOAD_BYTES` on the uploaded file; call `audio.validate_training_wav` before `datasets.add_segment`; map `IdempotencyConflict`→409, invalid WAV→400, `DatasetNotFound`/not-owned→404. Ownership: the dataset/segment must exist under the caller's `account_base`; never leak existence across accounts (404, not 403).
- [ ] **Step 4: Run to verify pass** - `pytest server/tests/test_api.py -k "dataset or segment" -v` - Expected: PASS.
- [ ] **Step 5: Commit** - `git -c commit.gpgsign=false commit -m "feat(api): dataset, session and segment routes"`

---

### Task 5: Colab-compatible export

**Files:**
- Modify: `server/datasets.py`, `server/serve.py`
- Test: `server/tests/test_datasets.py`, `server/tests/test_api.py`

**Interfaces:**
- Consumes: Task 2 (`list_segments`, `get_segment_audio`, `is_usable`), the `_Sink` streaming pattern from `dataset.py`.
- Produces:
  - `build_export_stream(storage, account_id, dataset_id) -> Iterator[bytes]` - streams a zip rooted at `dataset/` containing `dataset/metadata.csv`, `dataset/wavs/clip_NNNN.wav`, `dataset/masters/clip_NNNN.wav`. **Only usable segments** (Task 2 `is_usable`). `wavs/` and `masters/` hold the **same 24 kHz** bytes. `metadata.csv` lines `wavs/clip_NNNN.wav|transcript` (newlines flattened), deterministic ordering by segment `created_at` then id, filenames numbered `clip_%04d.wav` in that order.
  - `GET /api/datasets/{dsid}/export` → streamed `application/zip`.

- [ ] **Step 1: Write failing tests**

```python
def test_export_has_metadata_wavs_and_masters(storage):
    # dataset with 2 usable + 1 untranscribed segment
    ...
    names = zip_names(b"".join(datasets.build_export_stream(storage, "a", dsid)))
    assert "dataset/metadata.csv" in names
    assert sum(n.startswith("dataset/wavs/") for n in names) == 2
    assert sum(n.startswith("dataset/masters/") for n in names) == 2   # untranscribed excluded

def test_export_metadata_lines_match_masters(storage):
    data = b"".join(datasets.build_export_stream(storage, "a", dsid))
    meta = read_in_zip(data, "dataset/metadata.csv").decode().splitlines()
    for line in meta:
        name = line.split("|")[0].split("/")[-1]
        assert f"dataset/masters/{name}" in zip_names(data)  # notebook reads masters/<name>
```

- [ ] **Step 2: Run to verify they fail** - Expected: FAIL.
- [ ] **Step 3: Implement `build_export_stream` and the route.** Reuse `dataset._Sink`; sort usable segments deterministically; renumber to `clip_%04d.wav`; write each segment's 24 kHz bytes to both `wavs/` and `masters/`; build `metadata.csv` to match. Stream the route with `StreamingResponse`.
- [ ] **Step 4: Run to verify pass** - `pytest server/tests/test_datasets.py server/tests/test_api.py -k export -v` - Expected: PASS.
- [ ] **Step 5: Commit** - `git -c commit.gpgsign=false commit -m "feat(datasets): Colab-compatible LJSpeech export"`

---

### Task 6: Generation persistence + audio library

**Files:**
- Create: `server/generations.py`
- Modify: `server/serve.py`
- Test: `server/tests/test_generations.py`, `server/tests/test_api.py`

**Interfaces:**
- Consumes: `accounts.account_base`; `storage`.
- Produces:
  - `save_generation(storage, account_id, *, text, wav_bytes, now, dataset_id=None, voice=None, max_keep=50) -> dict | None` - writes `generations/<id>.wav`, appends to `generations/index.json`, prunes oldest beyond `max_keep`. Returns the record, or `None` if storage failed (never raises).
  - `list_generations(storage, account_id) -> list[dict]`
  - `get_generation_audio(storage, account_id, generation_id) -> bytes`
  - `delete_generation(storage, account_id, generation_id) -> None`
  - `GET /api/generations` → `{generations:[...]}`; `GET /api/generations/{id}/audio` → `audio/wav`; `DELETE /api/generations/{id}` → `204`
  - `/api/speak` change: after producing the WAV, call `save_generation` best-effort; add `library_saved: bool` to a response header (`X-Library-Saved`) so the response body/stream is unchanged. A persistence failure never changes the 200 audio response.

- [ ] **Step 1: Write failing tests**

```python
def test_save_and_list_generation(storage):
    rec = generations.save_generation(storage, "a", text="hi", wav_bytes=wav(1.0), now=1.0)
    assert rec and generations.list_generations(storage, "a")[0]["id"] == rec["id"]

def test_save_generation_prunes_to_cap(storage):
    for i in range(55):
        generations.save_generation(storage, "a", text=str(i), wav_bytes=wav(0.5), now=float(i), max_keep=50)
    assert len(generations.list_generations(storage, "a")) == 50

def test_save_generation_returns_none_on_storage_error(failing_storage):
    assert generations.save_generation(failing_storage, "a", text="x", wav_bytes=wav(1.0), now=1.0) is None

def test_speak_still_returns_audio_when_library_save_fails(client, token, monkeypatch):
    # stub the voice proxy to return wav; force save_generation to fail
    r = client.post("/api/speak", json={"text": "hello"}, headers=bearer(token))
    assert r.status_code == 200 and r.headers["X-Library-Saved"] == "false"
```

- [ ] **Step 2: Run to verify they fail** - Expected: FAIL.
- [ ] **Step 3: Implement `generations.py` and wrap `/api/speak`.** Keep the existing proxy/error behaviour of `/api/speak` exactly; only add a best-effort `save_generation` and the `X-Library-Saved` header. `dataset_id`/`voice` stay `None` for now (the request body is unchanged).
- [ ] **Step 4: Run to verify pass** - `pytest server/tests/test_generations.py server/tests/test_api.py -k "speak or generation" -v` - Expected: PASS.
- [ ] **Step 5: Commit** - `git -c commit.gpgsign=false commit -m "feat(generations): persist speech output and audio library"`

---

### Task 7: Non-destructive migration of legacy clips

**Files:**
- Create: `server/migrate.py`
- Modify: `server/serve.py`
- Test: `server/tests/test_migrate.py`, `server/tests/test_api.py`

**Interfaces:**
- Consumes: `dataset` (old tree: `load_progress`, `_wav_key`, `_master_key`, `_name`), Task 1-2.
- Produces:
  - `migration_marker_key(account_id) -> str` = `account_base + "datasets/migration.json"`
  - `migrate_legacy(storage, account_id, now) -> dict` - idempotent, resumable, non-destructive. Creates (once) the "Imported voice" dataset; for each legacy clip creates a session + segment whose audio is **copied** from the old `masters/`/`wavs/` into the new layout (old tree untouched); transcript = the stored `prompt_text` (`transcript_source="prompt"`, `reviewed=False`); clips longer than the max segment length get `needs_split=True`. Tracks per-clip status `pending|in_progress|completed|failed` in the marker; on re-run, skips `completed`, retries others. Verifies imported count == source count before marking the marker `completed`; returns a report `{status, imported, total, failed:[{clip_id, reason}]}`.
  - `POST /api/migrate` → `200 {report}` (runs/resumes the migration for the caller).

- [ ] **Step 1: Write failing tests**

```python
def test_migrate_copies_without_touching_old_tree(storage):
    seed_legacy_clips(storage, "a", n=2)
    before = set(storage.list(accounts.account_base("a") + "dataset/"))
    report = migrate.migrate_legacy(storage, "a", now=1.0)
    assert report["status"] == "completed" and report["imported"] == 2
    assert set(storage.list(accounts.account_base("a") + "dataset/")) == before  # unchanged

def test_migrate_is_idempotent(storage):
    seed_legacy_clips(storage, "a", n=2)
    migrate.migrate_legacy(storage, "a", now=1.0)
    ds = datasets.list_datasets(storage, "a"); segs_before = count_all_segments(storage, "a")
    migrate.migrate_legacy(storage, "a", now=2.0)  # re-run
    assert datasets.list_datasets(storage, "a") == ds and count_all_segments(storage, "a") == segs_before

def test_migrate_resumes_after_interruption(storage, monkeypatch):
    seed_legacy_clips(storage, "a", n=3)
    fail_after_n_copies(monkeypatch, storage, n=1)
    with pytest.raises(Exception):
        migrate.migrate_legacy(storage, "a", now=1.0)
    undo_failure(monkeypatch)
    report = migrate.migrate_legacy(storage, "a", now=2.0)
    assert report["status"] == "completed" and report["imported"] == 3  # no duplicates
```

- [ ] **Step 2: Run to verify they fail** - Expected: FAIL.
- [ ] **Step 3: Implement `migrate.py` and the route.** Read the old progress map; create the dataset once (guard on the marker); per clip copy `masters/clip_NNNN.wav` (and `wavs/`) bytes into a new session+segment via Task 2 helpers with `now`-based ids; never delete/rename old objects; persist the marker after each clip so a re-run resumes; verify counts; build the report.
- [ ] **Step 4: Run to verify pass** - `pytest server/tests/test_migrate.py server/tests/test_api.py -k migrate -v` - Expected: PASS.
- [ ] **Step 5: Commit** - `git -c commit.gpgsign=false commit -m "feat(migrate): non-destructive import of legacy clips"`

---

### Task 8: Full-suite green + deploy note

**Files:** none (verification only)

- [ ] **Step 1: Run the whole suite** - `cd server && python -m pytest -q` - Expected: PASS, including the pre-existing tests and `test_notebook_bootstrap.py`.
- [ ] **Step 2: Confirm untouched files** - `git diff --stat` shows no change to `training/voice_clone.ipynb`, `training/backend_client.py`, and no behavioural change to `POST /api/clips` or `GET /api/download`.
- [ ] **Step 3: Commit any fixes** - `git -c commit.gpgsign=false commit -m "test: Phase 3A backend suite green"` (only if fixes were needed).

---

## Notes for the frontend plan (Phase 3B, written next)
Consumes the routes above: dataset manager (`/api/datasets*`), segment upload (multipart, with browser-measured `quality` and an `idempotency_key`), transcript edit, export download, and the audio library (`/api/generations*`). Browser owns decode/resample-to-24 kHz/segment/transcribe and sends finished WAVs; it uploads one segment at a time with a stable idempotency key and resumes safely after a refresh (supplement 16, 19). transformers.js (Whisper) and the silence segmenter run in Web Workers (supplement 13, 20).
