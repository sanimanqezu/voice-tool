import io

import numpy as np
import pytest
import soundfile
from fastapi.testclient import TestClient

PASS = "test-pass"
TOKEN_SECRET = "test-token-secret"

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 128


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("VOICE_PASSPHRASE", PASS)
    monkeypatch.setenv("LOCAL_STORAGE_ROOT", str(tmp_path))
    monkeypatch.setenv("AUTH_TOKEN_SECRET", TOKEN_SECRET)
    monkeypatch.setenv("MAX_ACCOUNTS", "5")
    import serve
    return TestClient(serve.app)


def auth(client, email="booth@ex.com"):
    r = client.post("/api/auth/signup", json={"email": email, "password": "hunter2", "name": "Ada"})
    return {"Authorization": "Bearer " + r.json()["token"]}


def wav_bytes(seconds=1.0, rate=32000):
    data = np.zeros(int(seconds * rate), dtype="int16")
    buf = io.BytesIO()
    soundfile.write(buf, data, rate, subtype="PCM_16", format="WAV")
    return buf.getvalue()


def upload_portrait(client, h, data=PNG):
    return client.post("/api/avatar/portraits", files={"image": ("face.png", data, "image/png")}, headers=h)


def upload_audio(client, h):
    return client.post("/api/avatar/audio", files={"audio": ("a.wav", wav_bytes(), "audio/wav")}, headers=h)


def make_job(client, h):
    pid = upload_portrait(client, h).json()["id"]
    audio = upload_audio(client, h).json()
    r = client.post("/api/avatar/generate", json={"audio": audio, "portrait_id": pid}, headers=h)
    return r


# --- auth ---

def test_avatar_routes_require_auth(client):
    assert client.get("/api/avatar/jobs").status_code == 401
    assert client.post("/api/avatar/generate", json={}).status_code == 401
    assert client.post("/api/avatar/worker/claim").status_code == 401


# --- portraits ---

def test_upload_list_get_portrait(client):
    h = auth(client)
    r = upload_portrait(client, h)
    assert r.status_code == 201
    pid = r.json()["id"]
    assert client.get("/api/avatar/portraits", headers=h).json()["portraits"][0]["id"] == pid
    img = client.get(f"/api/avatar/portraits/{pid}", headers=h)
    assert img.status_code == 200 and img.headers["content-type"] == "image/png" and img.content == PNG


def test_upload_rejects_non_image(client):
    h = auth(client)
    r = client.post("/api/avatar/portraits", files={"image": ("x.png", b"not an image", "image/png")}, headers=h)
    assert r.status_code == 400


def test_portrait_not_found(client):
    h = auth(client)
    assert client.get("/api/avatar/portraits/nope", headers=h).status_code == 404


# --- generate / jobs ---

def test_generate_creates_queued_job(client):
    h = auth(client)
    r = make_job(client, h)
    assert r.status_code == 201
    job = r.json()
    assert job["status"] == "queued"
    assert "video_key" not in job and "lease_until" not in job  # internals hidden
    assert client.get("/api/avatar/jobs", headers=h).json()["jobs"][0]["id"] == job["id"]
    assert client.get(f"/api/avatar/jobs/{job['id']}", headers=h).json()["status"] == "queued"


def test_generate_missing_portrait_404(client):
    h = auth(client)
    audio = upload_audio(client, h).json()
    r = client.post("/api/avatar/generate", json={"audio": audio, "portrait_id": "ghost"}, headers=h)
    assert r.status_code == 404


def test_generate_missing_audio_404(client):
    h = auth(client)
    pid = upload_portrait(client, h).json()["id"]
    r = client.post("/api/avatar/generate",
                    json={"audio": {"type": "upload", "id": "ghost"}, "portrait_id": pid}, headers=h)
    assert r.status_code == 404


def test_generate_bad_resolution_422(client):
    h = auth(client)
    pid = upload_portrait(client, h).json()["id"]
    audio = upload_audio(client, h).json()
    r = client.post("/api/avatar/generate",
                    json={"audio": audio, "portrait_id": pid, "resolution": 999}, headers=h)
    assert r.status_code == 422


# --- worker pull -> complete -> video ---

def test_worker_claim_complete_and_fetch_video(client):
    h = auth(client)
    job_id = make_job(client, h).json()["id"]

    claimed = client.post("/api/avatar/worker/claim", headers=h)
    assert claimed.status_code == 200 and claimed.json()["id"] == job_id
    assert claimed.json()["status"] == "processing"
    # audio resolves for the worker
    assert client.get(f"/api/avatar/jobs/{job_id}/audio", headers=h).status_code == 200
    # second claim while the lease is fresh hands out nothing
    assert client.post("/api/avatar/worker/claim", headers=h).status_code == 204

    hb = client.post(f"/api/avatar/worker/jobs/{job_id}/heartbeat", json={"progress": 0.4}, headers=h)
    assert hb.json()["cancel_requested"] is False

    done = client.post(f"/api/avatar/worker/jobs/{job_id}/complete",
                       files={"video": ("out.mp4", b"MP4DATA", "video/mp4")}, headers=h)
    assert done.status_code == 200 and done.json()["status"] == "completed"
    vid = client.get(f"/api/avatar/jobs/{job_id}/video", headers=h)
    assert vid.status_code == 200 and vid.content == b"MP4DATA" and vid.headers["content-type"] == "video/mp4"


def test_worker_fail_recoverable_requeues(client):
    h = auth(client)
    job_id = make_job(client, h).json()["id"]
    client.post("/api/avatar/worker/claim", headers=h)
    r = client.post(f"/api/avatar/worker/jobs/{job_id}/fail",
                    json={"error": "cuda oom", "recoverable": True}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "queued"


def test_cancel_queued_then_delete_completed(client):
    h = auth(client)
    job_id = make_job(client, h).json()["id"]
    # queued -> cancel
    r = client.delete(f"/api/avatar/jobs/{job_id}", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"


def test_delete_completed_job_removes_it(client):
    h = auth(client)
    job_id = make_job(client, h).json()["id"]
    client.post("/api/avatar/worker/claim", headers=h)
    client.post(f"/api/avatar/worker/jobs/{job_id}/complete",
                files={"video": ("out.mp4", b"MP4", "video/mp4")}, headers=h)
    assert client.delete(f"/api/avatar/jobs/{job_id}", headers=h).status_code == 204
    assert client.get(f"/api/avatar/jobs/{job_id}", headers=h).status_code == 404


# --- worker status / availability ---

def test_status_not_ready_without_worker(client):
    h = auth(client)
    assert client.get("/api/avatar/status", headers=h).json() == {"ready": False, "worker_online": False}


def test_worker_heartbeat_makes_status_ready(client):
    h = auth(client)
    assert client.post("/api/avatar/worker/heartbeat", json={"engine_ready": True}, headers=h).status_code == 200
    assert client.get("/api/avatar/status", headers=h).json()["ready"] is True


def test_worker_heartbeat_online_but_engine_unavailable(client):
    h = auth(client)
    client.post("/api/avatar/worker/heartbeat", json={"engine_ready": False}, headers=h)
    s = client.get("/api/avatar/status", headers=h).json()
    assert s["ready"] is False and s["worker_online"] is True


# --- account isolation ---

def test_another_account_cannot_see_or_claim(client):
    h1 = auth(client, "one@ex.com")
    h2 = auth(client, "two@ex.com")
    job_id = make_job(client, h1).json()["id"]
    assert client.get("/api/avatar/jobs", headers=h2).json()["jobs"] == []
    assert client.get(f"/api/avatar/jobs/{job_id}", headers=h2).status_code == 404
    assert client.post("/api/avatar/worker/claim", headers=h2).status_code == 204
    assert client.get(f"/api/avatar/jobs/{job_id}/video", headers=h2).status_code == 404
