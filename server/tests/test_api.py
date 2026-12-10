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


def test_ping_ungated(client):
    r = client.get("/api/ping")
    assert r.status_code == 200
    assert r.json() == {"ok": True}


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


# ---- training endpoints ----

def test_train_status_ungated(client):
    r = client.get("/api/train/status")
    assert r.status_code == 200 and r.json() == {"status": "idle"}


def test_train_sample_requires_passphrase(client):
    assert client.get("/api/train/sample/sample_step_0001.wav").status_code == 401


@pytest.mark.parametrize(
    "name",
    ["sample_step_1.wav%2F..%2Fx", "..", "sample_step_.wav", "sample_step_1.mp3",
     "xsample_step_1.wav", "sample_step_1.wav%0A", "sample_step_a.wav"],
)
def test_train_sample_bad_name_never_hits_storage(client, monkeypatch, name):
    from storage import LocalStorage
    calls = []
    monkeypatch.setattr(LocalStorage, "get", lambda self, key: calls.append(key) or b"")
    r = client.get("/api/train/sample/" + name, headers=H)
    assert r.status_code in (404, 422)
    assert calls == []


def test_train_sample_bad_name_is_422(client):
    r = client.get("/api/train/sample/sample_step_1.mp3", headers=H)
    assert r.status_code == 422


def test_train_sample_streams(client, tmp_path):
    p = tmp_path / "training" / "samples"
    p.mkdir(parents=True)
    (p / "sample_step_0040.wav").write_bytes(b"RIFFdata")
    r = client.get("/api/train/sample/sample_step_0040.wav", headers=H)
    assert r.status_code == 200
    assert r.headers["content-type"] == "audio/wav"
    assert r.content == b"RIFFdata"


def test_train_sample_missing_404(client):
    assert client.get("/api/train/sample/sample_step_0099.wav", headers=H).status_code == 404


def test_upload_url_requires_passphrase(client):
    r = client.post("/api/train/upload-url", json={"key": "training/status.json"})
    assert r.status_code == 401


def test_upload_url_rejects_disallowed_key(client):
    r = client.post("/api/train/upload-url", json={"key": "dataset/x"}, headers=H)
    assert r.status_code == 422


def test_upload_url_ok(client, monkeypatch):
    import presign
    monkeypatch.setattr(presign, "generate_put_url", lambda storage, key, expires=900: "https://fake/" + key)
    r = client.post("/api/train/upload-url", json={"key": "training/status.json"}, headers=H)
    assert r.status_code == 200 and r.json() == {"url": "https://fake/training/status.json"}


# ---- prompt store endpoints ----

def test_put_prompts_requires_passphrase(client):
    assert client.put("/api/prompts", json={"prompts": ["x"]}).status_code == 401


def test_put_prompts_cleans_and_get_matches(client):
    r = client.put("/api/prompts", json={"prompts": ["Call R50 now!", "a|b", "  "]}, headers=H)
    assert r.status_code == 200
    assert r.json() == {"prompts": ["Call fifty rand now!", "a b"], "total": 2}
    assert client.get("/api/prompts", headers=H).json() == r.json()


def test_put_prompts_accepts_bare_list(client):
    r = client.put("/api/prompts", json=["One.", "Two."], headers=H)
    assert r.json() == {"prompts": ["One.", "Two."], "total": 2}


def test_put_prompts_bad_body_422(client):
    assert client.put("/api/prompts", json={"prompts": "nope"}, headers=H).status_code == 422
    assert client.put("/api/prompts", json={"x": 1}, headers=H).status_code == 422


def test_progress_uses_stored_prompts(client):
    client.put("/api/prompts", json={"prompts": ["One.", "Two."]}, headers=H)
    p = client.get("/api/progress", headers=H).json()
    assert p["total"] == 2 and p["next_index"] == 0


def test_cors_allows_put_preflight(tmp_path, monkeypatch):
    monkeypatch.setenv("VOICE_PASSPHRASE", PASS)
    monkeypatch.setenv("LOCAL_STORAGE_ROOT", str(tmp_path))
    monkeypatch.setenv("CORS_ORIGIN", "https://ok.example")
    import importlib
    import serve
    importlib.reload(serve)
    c = TestClient(serve.app)
    r = c.options("/api/prompts", headers={
        "Origin": "https://ok.example",
        "Access-Control-Request-Method": "PUT",
        "Access-Control-Request-Headers": "X-Voice-Passphrase",
    })
    assert r.status_code == 200
    assert "PUT" in r.headers["access-control-allow-methods"]


# ---- voice endpoint registry + speak proxy ----

TUNNEL = "https://abc.trycloudflare.com"


def _register(client, url=TUNNEL):
    return client.post("/api/voice/endpoint", json={"url": url}, headers=H)


def test_register_endpoint_requires_passphrase(client, tmp_path):
    r = client.post("/api/voice/endpoint", json={"url": TUNNEL})
    assert r.status_code == 401
    assert not (tmp_path / "voice" / "endpoint.json").exists()


@pytest.mark.parametrize(
    "url",
    ["http://abc.trycloudflare.com", "https://evil.example",
     "https://abc.trycloudflare.com.evil.com", "not-a-url"],
)
def test_register_endpoint_rejects_bad_url(client, tmp_path, url):
    r = client.post("/api/voice/endpoint", json={"url": url}, headers=H)
    assert r.status_code == 422
    assert not (tmp_path / "voice" / "endpoint.json").exists()


def test_register_endpoint_accepts_trycloudflare(client):
    r = _register(client)
    assert r.status_code == 200 and r.json() == {"ok": True}


def test_status_reflects_freshness(client, monkeypatch):
    import serve
    assert client.get("/api/voice/status").json() == {"ready": False}
    monkeypatch.setattr(serve, "_now", lambda: 1000.0)
    _register(client)
    monkeypatch.setattr(serve, "_now", lambda: 1100.0)
    assert client.get("/api/voice/status").json() == {"ready": True}
    monkeypatch.setattr(serve, "_now", lambda: 1400.0)
    assert client.get("/api/voice/status").json() == {"ready": False}


def test_speak_requires_passphrase(client):
    assert client.post("/api/speak", json={"text": "hi"}).status_code == 401


def test_speak_422_empty_and_too_long(client):
    assert client.post("/api/speak", json={"text": "  "}, headers=H).status_code == 422
    assert client.post("/api/speak", json={"text": "a" * 601}, headers=H).status_code == 422


def test_speak_503_when_no_endpoint(client):
    r = client.post("/api/speak", json={"text": "hello"}, headers=H)
    assert r.status_code == 503 and "reason" in r.json()


def test_speak_proxies_and_streams_wav(client, monkeypatch):
    import serve
    calls = []
    monkeypatch.setattr(
        serve, "_post_speak",
        lambda url, text, passphrase: calls.append((url, text, passphrase)) or b"RIFFfake",
    )
    _register(client)
    r = client.post("/api/speak", json={"text": "hello"}, headers=H)
    assert r.status_code == 200
    assert r.headers["content-type"] == "audio/wav"
    assert r.content == b"RIFFfake"
    assert calls == [(TUNNEL, "hello", PASS)]


def test_speak_502_on_upstream_error(client, monkeypatch):
    import serve

    def boom(url, text, passphrase):
        raise RuntimeError("upstream down")

    monkeypatch.setattr(serve, "_post_speak", boom)
    _register(client)
    r = client.post("/api/speak", json={"text": "hello"}, headers=H)
    assert r.status_code == 502 and "reason" in r.json()
