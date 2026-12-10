import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

PASS = "test-pass"
H = {"X-Voice-Passphrase": PASS}
RATE = 48000


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("VOICE_PASSPHRASE", PASS)
    monkeypatch.setenv("LOCAL_STORAGE_ROOT", str(tmp_path))
    import serve
    return TestClient(serve.app)


def tone(seconds, amp=0.3):
    t = np.arange(int(RATE * seconds)) / RATE
    return (amp * np.sin(2 * np.pi * 220 * t)).astype("<f4").tobytes()


def post_clip(client, body, headers=H, prompt="Hello there.", **extra):
    params = {"src_rate": RATE, "prompt_text": prompt, **extra}
    return client.post("/api/clips", params=params, content=body, headers=headers)


def written(root: Path):
    return [p for p in root.rglob("*") if p.is_file()]


def test_health_ok_without_passphrase(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_clips_without_passphrase_is_401_and_writes_nothing(client, tmp_path):
    r = post_clip(client, tone(3), headers={})
    assert r.status_code == 401
    assert written(tmp_path) == []
    r = post_clip(client, tone(3), headers={"X-Voice-Passphrase": "wrong"})
    assert r.status_code == 401
    assert written(tmp_path) == []


def test_other_endpoints_gated(client):
    for path in ("/api/prompts", "/api/progress", "/api/download"):
        assert client.get(path).status_code == 401
    assert client.post("/api/noise", params={"src_rate": RATE}, content=tone(1)).status_code == 401


def test_clips_with_passphrase_saves_and_returns_path(client, tmp_path):
    r = post_clip(client, tone(3))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["clip_id"] == 1 and body["wav_path"].endswith("clip_0001.wav")
    assert any(p.name == "clip_0001.wav" for p in written(tmp_path))


def test_clips_hard_reject_returns_422_and_no_write(client, tmp_path):
    r = post_clip(client, tone(0.5))
    assert r.status_code == 422
    assert r.json()["reason"]
    assert written(tmp_path) == []


def test_digital_silence_response_is_valid_json(client, tmp_path):
    silence = np.zeros(RATE * 3, dtype="<f4").tobytes()
    r = post_clip(client, silence)
    assert r.status_code in (200, 422)
    assert "Infinity" not in r.text and "NaN" not in r.text
    json.loads(r.text, parse_constant=lambda c: pytest.fail("non-finite " + c))


def test_progress_reflects_saved_clip(client):
    assert client.get("/api/progress", headers=H).json()["recorded"] == []
    post_clip(client, tone(3), prompt="First prompt.")
    p = client.get("/api/progress", headers=H).json()
    assert p["recorded"] == ["First prompt."]
    assert p["total"] >= 1 and "next_index" in p


def test_prompts(client):
    r = client.get("/api/prompts", headers=H).json()
    assert r["total"] == len(r["prompts"]) > 0


def test_noise_returns_rms(client):
    r = client.post("/api/noise", params={"src_rate": RATE}, content=tone(1, 0.01), headers=H)
    assert r.status_code == 200 and r.json()["noise_rms"] > 0


def test_download_returns_zip_bytes(client):
    post_clip(client, tone(3))
    r = client.get("/api/download", headers=H)
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/zip"
    assert 'filename="voice-dataset.zip"' in r.headers["content-disposition"]
    assert zipfile.ZipFile(io.BytesIO(r.content)).namelist()


def test_cors_only_configured_origin(tmp_path, monkeypatch):
    monkeypatch.setenv("VOICE_PASSPHRASE", PASS)
    monkeypatch.setenv("LOCAL_STORAGE_ROOT", str(tmp_path))
    monkeypatch.setenv("CORS_ORIGIN", "https://ok.example")
    import importlib
    import serve
    importlib.reload(serve)
    c = TestClient(serve.app)
    ok = c.get("/api/health", headers={"Origin": "https://ok.example"})
    bad = c.get("/api/health", headers={"Origin": "https://evil.example"})
    assert ok.headers.get("access-control-allow-origin") == "https://ok.example"
    assert "access-control-allow-origin" not in bad.headers


@pytest.mark.parametrize("bad", [0, -48000])
def test_clips_nonpositive_src_rate_is_422_and_writes_nothing(client, tmp_path, bad):
    r = client.post(
        "/api/clips",
        params={"src_rate": bad, "prompt_text": "Hello there."},
        content=tone(1.0),
        headers=H,
    )
    assert r.status_code == 422
    assert "src_rate" in r.json()["reason"]
    assert written(tmp_path) == []


def test_noise_nonpositive_src_rate_is_422(client):
    r = client.post("/api/noise", params={"src_rate": 0}, content=tone(1.0), headers=H)
    assert r.status_code == 422
