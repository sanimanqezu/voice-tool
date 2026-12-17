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
TOKEN_SECRET = "test-token-secret"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("VOICE_PASSPHRASE", PASS)
    monkeypatch.setenv("LOCAL_STORAGE_ROOT", str(tmp_path))
    monkeypatch.setenv("AUTH_TOKEN_SECRET", TOKEN_SECRET)
    monkeypatch.setenv("MAX_ACCOUNTS", "5")
    import serve
    # Most tests post short tones; the 60s floor is exercised in its own tests.
    monkeypatch.setattr(serve, "MIN_CLIP_SECONDS", 0)
    return TestClient(serve.app)


def signup(client, email="a@ex.com", password="hunter2", name="Ada", phone=None):
    body = {"email": email, "password": password, "name": name}
    if phone:
        body["phone"] = phone
    return client.post("/api/auth/signup", json=body)


def login(client, email="a@ex.com", password="hunter2"):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def bearer(token):
    return {"Authorization": "Bearer " + token}


def auth_h(client):
    """Bearer headers for a booth account on this client (one per client)."""
    h = getattr(client, "_auth_h", None)
    if h is None:
        r = signup(client, email="booth@ex.com")
        h = {"Authorization": "Bearer " + r.json()["token"]}
        client._auth_h = h
    return h


def tone(seconds, amp=0.3):
    t = np.arange(int(RATE * seconds)) / RATE
    return (amp * np.sin(2 * np.pi * 220 * t)).astype("<f4").tobytes()


def post_clip(client, body, headers=None, prompt="Hello there.", **extra):
    if headers is None:
        headers = auth_h(client)
    params = {"src_rate": RATE, "prompt_text": prompt, **extra}
    return client.post("/api/clips", params=params, content=body, headers=headers)


def written(root: Path):
    return [p for p in root.rglob("*") if p.is_file()]


def wavs(root: Path):
    return [p for p in root.rglob("*.wav") if p.is_file()]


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
    assert wavs(tmp_path) == []


def test_digital_silence_response_is_valid_json(client, tmp_path):
    silence = np.zeros(RATE * 3, dtype="<f4").tobytes()
    r = post_clip(client, silence)
    assert r.status_code in (200, 422)
    assert "Infinity" not in r.text and "NaN" not in r.text


def test_quiet_audible_clip_is_normalized_and_saved(client, tmp_path):
    # Below the raw floor (~-51 dBFS) but clearly audible; capture-gain
    # normalization lifts it so it saves instead of being rejected "too quiet".
    r = post_clip(client, tone(3, amp=0.004))
    assert r.status_code == 200, r.text
    assert wavs(tmp_path) != []
    json.loads(r.text, parse_constant=lambda c: pytest.fail("non-finite " + c))


def test_progress_reflects_saved_clip(client):
    assert client.get("/api/progress", headers=auth_h(client)).json()["recorded"] == []
    post_clip(client, tone(3), prompt="First prompt.")
    p = client.get("/api/progress", headers=auth_h(client)).json()
    assert p["recorded"] == ["First prompt."]
    assert p["total"] >= 1 and "next_index" in p


def test_prompts(client):
    r = client.get("/api/prompts", headers=auth_h(client)).json()
    assert r["total"] == len(r["prompts"]) > 0


def test_noise_returns_rms(client):
    r = client.post("/api/noise", params={"src_rate": RATE}, content=tone(1, 0.01), headers=auth_h(client))
    assert r.status_code == 200 and r.json()["noise_rms"] > 0


def test_download_returns_zip_bytes(client):
    post_clip(client, tone(3))
    r = client.get("/api/download", headers=auth_h(client))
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
        headers=auth_h(client),
    )
    assert r.status_code == 422
    assert "src_rate" in r.json()["reason"]
    assert wavs(tmp_path) == []


def test_noise_nonpositive_src_rate_is_422(client):
    r = client.post("/api/noise", params={"src_rate": 0}, content=tone(1.0), headers=auth_h(client))
    assert r.status_code == 422


# ---- training endpoints removed (Piper retired) ----

def test_train_routes_removed(client):
    # The custom train routes are gone; the StaticFiles catch-all answers instead
    # (404 for an unknown GET path, 405 for a POST it will not serve).
    assert client.get("/api/train/status").status_code == 404
    assert client.post("/api/train/upload-url", json={"key": "training/status.json"}, headers=auth_h(client)).status_code in (404, 405)
    assert client.get("/api/train/sample/sample_step_0001.wav", headers=auth_h(client)).status_code == 404


# ---- prompt store endpoints ----

def test_put_prompts_requires_passphrase(client):
    assert client.put("/api/prompts", json={"prompts": ["x"]}).status_code == 401


def test_put_prompts_cleans_and_get_matches(client):
    r = client.put("/api/prompts", json={"prompts": ["Call R50 now!", "a|b", "  "]}, headers=auth_h(client))
    assert r.status_code == 200
    assert r.json() == {"prompts": ["Call fifty rand now!", "a b"], "total": 2}
    assert client.get("/api/prompts", headers=auth_h(client)).json() == r.json()


def test_put_prompts_accepts_bare_list(client):
    r = client.put("/api/prompts", json=["One.", "Two."], headers=auth_h(client))
    assert r.json() == {"prompts": ["One.", "Two."], "total": 2}


def test_put_prompts_bad_body_422(client):
    assert client.put("/api/prompts", json={"prompts": "nope"}, headers=auth_h(client)).status_code == 422
    assert client.put("/api/prompts", json={"x": 1}, headers=auth_h(client)).status_code == 422


def test_progress_uses_stored_prompts(client):
    client.put("/api/prompts", json={"prompts": ["One.", "Two."]}, headers=auth_h(client))
    p = client.get("/api/progress", headers=auth_h(client)).json()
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
    return client.post("/api/voice/endpoint", json={"url": url}, headers=auth_h(client))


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
    r = client.post("/api/voice/endpoint", json={"url": url}, headers=auth_h(client))
    assert r.status_code == 422
    assert not (tmp_path / "voice" / "endpoint.json").exists()


def test_register_endpoint_accepts_trycloudflare(client):
    r = _register(client)
    assert r.status_code == 200 and r.json() == {"ok": True}


def test_status_reflects_freshness(client, monkeypatch):
    import serve
    assert client.get("/api/voice/status", headers=auth_h(client)).json() == {"ready": False}
    monkeypatch.setattr(serve, "_now", lambda: 1000.0)
    _register(client)
    monkeypatch.setattr(serve, "_now", lambda: 1100.0)
    assert client.get("/api/voice/status", headers=auth_h(client)).json() == {"ready": True}
    monkeypatch.setattr(serve, "_now", lambda: 1400.0)
    assert client.get("/api/voice/status", headers=auth_h(client)).json() == {"ready": False}


def test_speak_requires_passphrase(client):
    assert client.post("/api/speak", json={"text": "hi"}).status_code == 401


def test_speak_422_empty_and_too_long(client):
    assert client.post("/api/speak", json={"text": "  "}, headers=auth_h(client)).status_code == 422
    assert client.post("/api/speak", json={"text": "a" * 601}, headers=auth_h(client)).status_code == 422


def test_speak_503_when_no_endpoint(client):
    r = client.post("/api/speak", json={"text": "hello"}, headers=auth_h(client))
    assert r.status_code == 503 and "reason" in r.json()


def test_speak_proxies_and_streams_wav(client, monkeypatch):
    import serve
    calls = []
    monkeypatch.setattr(
        serve, "_post_speak",
        lambda url, text, passphrase: calls.append((url, text, passphrase)) or b"RIFFfake",
    )
    _register(client)
    r = client.post("/api/speak", json={"text": "hello"}, headers=auth_h(client))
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
    r = client.post("/api/speak", json={"text": "hello"}, headers=auth_h(client))
    assert r.status_code == 502 and "reason" in r.json()


def test_speak_504_on_timeout(client, monkeypatch):
    import serve
    import httpx

    def slow(url, text, passphrase):
        raise httpx.ReadTimeout("too slow", request=httpx.Request("POST", url))

    monkeypatch.setattr(serve, "_post_speak", slow)
    _register(client)
    r = client.post("/api/speak", json={"text": "hello"}, headers=auth_h(client))
    assert r.status_code == 504
    assert "reason" in r.json() and "shorter" in r.json()["reason"].lower()


def test_speak_502_reports_upstream_status(client, monkeypatch):
    import serve
    import httpx

    def bad_status(url, text, passphrase):
        req = httpx.Request("POST", url)
        resp = httpx.Response(500, request=req)
        raise httpx.HTTPStatusError("boom", request=req, response=resp)

    monkeypatch.setattr(serve, "_post_speak", bad_status)
    _register(client)
    r = client.post("/api/speak", json={"text": "hello"}, headers=auth_h(client))
    assert r.status_code == 502
    assert "500" in r.json()["reason"]


def test_speak_502_on_unreachable(client, monkeypatch):
    import serve
    import httpx

    def unreachable(url, text, passphrase):
        raise httpx.ConnectError("no route", request=httpx.Request("POST", url))

    monkeypatch.setattr(serve, "_post_speak", unreachable)
    _register(client)
    r = client.post("/api/speak", json={"text": "hello"}, headers=auth_h(client))
    assert r.status_code == 502
    assert "unreachable" in r.json()["reason"].lower()


def test_read_capped_returns_body_under_cap():
    import serve
    assert serve._read_capped(iter([b"ab", b"cd"]), cap=100) == b"abcd"


def test_read_capped_rejects_oversized_body():
    import serve
    chunks = [b"x" * 1024] * 10  # 10 KiB over a 5 KiB cap
    with pytest.raises(serve.UpstreamTooLarge):
        serve._read_capped(iter(chunks), cap=5 * 1024)


# ---- Phase 1: accounts ----

def test_signup_then_me_roundtrips(client):
    r = signup(client)
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    assert r.json()["account"]["email"] == "a@ex.com"
    assert "pw_hash" not in r.json()["account"]
    me = client.get("/api/auth/me", headers=bearer(token))
    assert me.status_code == 200 and me.json()["account"]["email"] == "a@ex.com"


def test_signup_duplicate_email_409(client):
    assert signup(client).status_code == 200
    assert signup(client, name="Al", password="other").status_code == 409


def test_signup_cap_reached_403(client, monkeypatch):
    monkeypatch.setenv("MAX_ACCOUNTS", "1")
    assert signup(client, email="u0@ex.com").status_code == 200
    assert signup(client, email="u1@ex.com").status_code == 403


def test_signup_invalid_422(client):
    assert signup(client, email="").status_code == 422


def test_login_good_and_bad(client):
    signup(client)
    assert login(client).status_code == 200
    assert login(client, password="nope").status_code == 401
    assert login(client, email="ghost@ex.com").status_code == 401


def test_me_requires_valid_token(client):
    signup(client)
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers=bearer("garbage")).status_code == 401
    tok = signup(client, email="b@ex.com").json()["token"]
    payload, sig = tok.split(".", 1)
    assert client.get("/api/auth/me", headers=bearer(payload + "." + sig[:-2] + "xx")).status_code == 401


def test_me_rejects_expired_token(client):
    import session
    import time
    tok = session.issue("acct", now=time.time() - 100000, secret=TOKEN_SECRET, ttl=1)
    assert client.get("/api/auth/me", headers=bearer(tok)).status_code == 401


def test_gated_endpoint_accepts_token(client):
    token = signup(client).json()["token"]
    assert client.get("/api/prompts", headers=bearer(token)).status_code == 200


def test_scoped_endpoint_rejects_passphrase_only(client):
    # Phase 2: the shared passphrase no longer authorizes account-scoped endpoints.
    assert client.get("/api/prompts", headers={"X-Voice-Passphrase": PASS}).status_code == 401


# ---- Phase 2: per-account voices ----

def acc(client, email):
    return {"Authorization": "Bearer " + signup(client, email=email).json()["token"]}


def test_clips_isolated_between_accounts(client):
    a = acc(client, "a2@ex.com")
    b = acc(client, "b2@ex.com")
    r = client.post("/api/clips", params={"src_rate": RATE, "prompt_text": "Mine."},
                    content=tone(3), headers=a)
    assert r.status_code == 200, r.text
    assert client.get("/api/progress", headers=b).json()["recorded"] == []
    zb = client.get("/api/download", headers=b)
    assert zipfile.ZipFile(io.BytesIO(zb.content)).namelist() == []
    assert client.get("/api/progress", headers=a).json()["recorded"] == ["Mine."]


def test_speak_uses_callers_endpoint(client, monkeypatch):
    import serve
    calls = []
    monkeypatch.setattr(serve, "_post_speak",
                        lambda url, text, passphrase: calls.append(url) or b"RIFF")
    a = acc(client, "a3@ex.com")
    b = acc(client, "b3@ex.com")
    client.post("/api/voice/endpoint", json={"url": "https://aaa.trycloudflare.com"}, headers=a)
    client.post("/api/voice/endpoint", json={"url": "https://bbb.trycloudflare.com"}, headers=b)
    r = client.post("/api/speak", json={"text": "hi"}, headers=a)
    assert r.status_code == 200
    assert calls == ["https://aaa.trycloudflare.com"]


def test_colab_token_registers_for_its_account(client):
    a = acc(client, "a4@ex.com")
    ct = client.get("/api/auth/colab-token", headers=a)
    assert ct.status_code == 200
    colab = {"Authorization": "Bearer " + ct.json()["token"]}
    assert client.post("/api/voice/endpoint", json={"url": "https://ccc.trycloudflare.com"},
                       headers=colab).status_code == 200
    # The account's own browser token now sees its voice as live.
    assert client.get("/api/voice/status", headers=a).json() == {"ready": True}


def test_colab_token_requires_account(client):
    assert client.get("/api/auth/colab-token").status_code == 401


def test_voice_passphrase_returned_for_account(client):
    a = acc(client, "vp@ex.com")
    r = client.get("/api/voice/passphrase", headers=a)
    assert r.status_code == 200
    assert r.json() == {"passphrase": PASS}


def test_voice_passphrase_requires_account(client):
    # No token at all -> 401.
    assert client.get("/api/voice/passphrase").status_code == 401
    # Passphrase-only callers are rejected too (account token required).
    assert client.get("/api/voice/passphrase",
                      headers={"X-Voice-Passphrase": PASS}).status_code == 401


# ---- Phase 3: 60-second minimum ----

def test_clip_under_min_seconds_rejected_422(client, tmp_path, monkeypatch):
    import serve
    monkeypatch.setattr(serve, "MIN_CLIP_SECONDS", 2)
    r = post_clip(client, tone(1))  # 1s < 2s floor
    assert r.status_code == 422
    assert "second" in r.json()["reason"].lower()
    assert wavs(tmp_path) == []


def test_clip_at_or_over_min_seconds_accepted(client, monkeypatch):
    import serve
    monkeypatch.setattr(serve, "MIN_CLIP_SECONDS", 2)
    r = post_clip(client, tone(3))  # 3s >= 2s floor
    assert r.status_code == 200, r.text


def test_clip_full_passage_length_accepted(client, monkeypatch):
    # The booth now records one ~1-minute passage. A 65s clip is over the 60s
    # floor and must also clear the quality ceiling (the old 15s cap would kill it).
    import serve
    monkeypatch.setattr(serve, "MIN_CLIP_SECONDS", 60)
    r = post_clip(client, tone(65))
    assert r.status_code == 200, r.text


# ---- hardening: body-size cap, rate limiting, prompt isolation ----

def test_clip_oversized_body_is_413_and_writes_nothing(client, tmp_path, monkeypatch):
    import serve
    monkeypatch.setattr(serve, "MAX_UPLOAD_BYTES", 1024)  # 1 KiB cap
    r = post_clip(client, b"\x00" * 4096)  # 4 KiB > cap
    assert r.status_code == 413
    assert "limit" in r.json()["reason"]
    assert wavs(tmp_path) == []


def test_noise_oversized_body_is_413(client, monkeypatch):
    import serve
    monkeypatch.setattr(serve, "MAX_UPLOAD_BYTES", 1024)
    r = client.post("/api/noise", params={"src_rate": RATE},
                    content=b"\x00" * 4096, headers=auth_h(client))
    assert r.status_code == 413


def test_speak_rate_limited_429(client, monkeypatch):
    import serve
    monkeypatch.setattr(serve, "_post_speak", lambda url, text, passphrase: b"RIFF")
    monkeypatch.setattr(serve, "RATE_LIMIT_PER_MINUTE", 3)
    serve._reset_rate_limits()
    _register(client)
    h = auth_h(client)
    codes = [client.post("/api/speak", json={"text": "hi"}, headers=h).status_code
             for _ in range(5)]
    assert codes.count(200) == 3 and codes.count(429) == 2


def test_prompts_isolated_between_accounts(client):
    a = acc(client, "pa@ex.com")
    b = acc(client, "pb@ex.com")
    client.put("/api/prompts", json={"prompts": ["Alpha only."]}, headers=a)
    # b never wrote prompts; it must not see a's list (it seeds its own default).
    bp = client.get("/api/prompts", headers=b).json()["prompts"]
    assert "Alpha only." not in bp
    assert client.get("/api/prompts", headers=a).json()["prompts"] == ["Alpha only."]


def test_concurrent_signups_both_persist(client, tmp_path):
    # Sign-up is a read-modify-write of accounts/index.json; without a lock two
    # concurrent sign-ups can clobber each other (lost account) or exceed the cap.
    # Call the route directly in two threads: TestClient serializes requests
    # through its portal and would hide the race.
    import threading
    import serve
    import accounts as accts_mod
    from storage import LocalStorage

    storage = LocalStorage(tmp_path)
    started = threading.Event()
    release = threading.Event()
    orig_save = accts_mod._save

    def slow_save(st, records):
        started.set()
        release.wait(3)
        return orig_save(st, records)

    accts_mod._save = slow_save
    try:
        def do(email):
            serve.auth_signup({"email": email, "password": "hunter2", "name": "X"}, storage)

        a = threading.Thread(target=do, args=("one@ex.com",))
        a.start()
        assert started.wait(3)  # first signup is mid-save, holding the lock if one exists
        b = threading.Thread(target=do, args=("two@ex.com",))
        b.start()
        release.set()
        a.join(5)
        b.join(5)
    finally:
        accts_mod._save = orig_save
    emails = {r["email"] for r in accts_mod.load(storage)}
    assert emails == {"one@ex.com", "two@ex.com"}, "a signup was clobbered by a concurrent one"


# --- Task 4: dataset / session / segment routes ---

import soundfile  # noqa: E402


def wav24(seconds=3.0):
    buf = io.BytesIO()
    soundfile.write(buf, np.zeros(int(24000 * seconds), dtype=np.int16), 24000, subtype="PCM_16", format="WAV")
    return buf.getvalue()


def _mk_dataset(client, h, name="A"):
    return client.post("/api/datasets", json={"name": name}, headers=h).json()["id"]


def _mk_session(client, h, dsid, source="upload", original_name="memo.m4a"):
    return client.post(
        f"/api/datasets/{dsid}/sessions",
        json={"source": source, "original_name": original_name}, headers=h,
    ).json()["id"]


def seg_fields(session_id, key="k1", transcript="hello there", dur=3.0):
    return {
        "transcript": transcript, "transcript_source": "typed", "duration_s": str(dur),
        "quality": json.dumps({"rms": 0.1, "peak": 0.5, "clipped_pct": 0.0, "silence_ratio": 0.1, "too_short": False}),
        "session_id": session_id, "idempotency_key": key,
    }


def _other_h(client):
    r = signup(client, email="other@ex.com")
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_create_list_dataset_roundtrip(client):
    h = auth_h(client)
    r = client.post("/api/datasets", json={"name": "A"}, headers=h)
    assert r.status_code == 201
    r = client.get("/api/datasets", headers=h)
    assert [d["name"] for d in r.json()["datasets"]] == ["A"]


def test_dataset_routes_need_account_token(client):
    assert client.get("/api/datasets", headers=H).status_code == 401
    assert client.get("/api/datasets").status_code == 401


def test_patch_rename_and_segment_config(client):
    h = auth_h(client)
    dsid = _mk_dataset(client, h, "Old")
    r = client.patch(f"/api/datasets/{dsid}", json={"name": "New", "segment_config": {"max_s": 10.0}}, headers=h)
    assert r.status_code == 200
    assert r.json()["name"] == "New" and r.json()["segment_config"]["max_s"] == 10.0


def test_segment_upload_rejects_bad_wav(client):
    h = auth_h(client)
    dsid = _mk_dataset(client, h)
    sid = _mk_session(client, h, dsid)
    r = client.post(
        f"/api/datasets/{dsid}/segments",
        files={"audio": ("s.wav", b"nope", "audio/wav")}, data=seg_fields(sid), headers=h,
    )
    assert r.status_code == 400


def test_segment_upload_roundtrip_and_idempotent(client):
    h = auth_h(client)
    dsid = _mk_dataset(client, h)
    sid = _mk_session(client, h, dsid)
    files = {"audio": ("s.wav", wav24(3.0), "audio/wav")}
    a = client.post(f"/api/datasets/{dsid}/segments", files=files, data=seg_fields(sid, key="k"), headers=h)
    assert a.status_code == 201 and a.json()["duplicate"] is False
    files = {"audio": ("s.wav", wav24(3.0), "audio/wav")}
    b = client.post(f"/api/datasets/{dsid}/segments", files=files, data=seg_fields(sid, key="k"), headers=h)
    assert b.status_code == 201 and b.json()["duplicate"] is True
    segs = client.get(f"/api/datasets/{dsid}/segments", headers=h).json()["segments"]
    assert len(segs) == 1
    audio_resp = client.get(f"/api/datasets/{dsid}/segments/{segs[0]['id']}/audio", headers=h)
    assert audio_resp.status_code == 200 and audio_resp.headers["content-type"] == "audio/wav"


def test_segment_same_key_different_audio_conflicts(client):
    h = auth_h(client)
    dsid = _mk_dataset(client, h)
    sid = _mk_session(client, h, dsid)
    client.post(f"/api/datasets/{dsid}/segments", files={"audio": ("s.wav", wav24(3.0), "audio/wav")}, data=seg_fields(sid, key="k"), headers=h)
    r = client.post(f"/api/datasets/{dsid}/segments", files={"audio": ("s.wav", wav24(4.0), "audio/wav")}, data=seg_fields(sid, key="k", dur=4.0), headers=h)
    assert r.status_code == 409


def test_other_account_cannot_read_segment(client):
    h = auth_h(client)
    dsid = _mk_dataset(client, h)
    sid = _mk_session(client, h, dsid)
    files = {"audio": ("s.wav", wav24(3.0), "audio/wav")}
    segid = client.post(f"/api/datasets/{dsid}/segments", files=files, data=seg_fields(sid), headers=h).json()["id"]
    other = _other_h(client)
    assert client.get(f"/api/datasets/{dsid}/segments/{segid}/audio", headers=other).status_code == 404


def test_patch_transcript_and_delete_segment(client):
    h = auth_h(client)
    dsid = _mk_dataset(client, h)
    sid = _mk_session(client, h, dsid)
    files = {"audio": ("s.wav", wav24(3.0), "audio/wav")}
    segid = client.post(f"/api/datasets/{dsid}/segments", files=files, data=seg_fields(sid), headers=h).json()["id"]
    r = client.patch(f"/api/datasets/{dsid}/segments/{segid}", json={"transcript": "fixed text"}, headers=h)
    assert r.status_code == 200 and r.json()["reviewed"] is True
    assert client.delete(f"/api/datasets/{dsid}/segments/{segid}", headers=h).status_code == 204
    assert client.get(f"/api/datasets/{dsid}/segments", headers=h).json()["segments"] == []


def _fail_wav_delete(storage):
    real = storage.delete

    def _delete(key):
        if key.endswith(".wav"):
            raise RuntimeError("simulated storage failure")
        return real(key)

    return _delete


def test_delete_partial_failure_keeps_dataset(client, monkeypatch):
    import serve
    h = auth_h(client)
    dsid = _mk_dataset(client, h)
    sid = _mk_session(client, h, dsid, source="record", original_name=None)
    files = {"audio": ("s.wav", wav24(3.0), "audio/wav")}
    client.post(f"/api/datasets/{dsid}/segments", files=files, data=seg_fields(sid), headers=h)
    st = serve._storage_for(serve.get_settings())
    monkeypatch.setattr(st, "delete", _fail_wav_delete(st))
    r = client.delete(f"/api/datasets/{dsid}", headers=h)
    assert r.status_code == 409 and r.json()["failed"]
    listed = client.get("/api/datasets", headers=h).json()["datasets"]
    assert any(d["id"] == dsid for d in listed)


def test_export_endpoint_streams_zip(client):
    h = auth_h(client)
    dsid = _mk_dataset(client, h)
    sid = _mk_session(client, h, dsid)
    files = {"audio": ("s.wav", wav24(3.0), "audio/wav")}
    client.post(f"/api/datasets/{dsid}/segments", files=files, data=seg_fields(sid), headers=h)
    r = client.get(f"/api/datasets/{dsid}/export", headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert "dataset/metadata.csv" in names
    assert any(n.startswith("dataset/masters/") for n in names)


# --- Task 6: generation persistence + library ---


def test_speak_sets_library_saved_header(client, monkeypatch):
    import serve
    monkeypatch.setattr(serve, "_post_speak", lambda url, text, passphrase: b"RIFFwav")
    _register(client)
    r = client.post("/api/speak", json={"text": "hello"}, headers=auth_h(client))
    assert r.status_code == 200 and r.content == b"RIFFwav"
    assert r.headers["X-Library-Saved"] == "true"
    gens = client.get("/api/generations", headers=auth_h(client)).json()["generations"]
    assert len(gens) == 1


def test_speak_still_returns_audio_when_library_save_fails(client, monkeypatch):
    import serve
    monkeypatch.setattr(serve, "_post_speak", lambda url, text, passphrase: b"RIFFwav")
    monkeypatch.setattr(serve.generations, "save_generation", lambda *a, **k: None)
    _register(client)
    r = client.post("/api/speak", json={"text": "hello"}, headers=auth_h(client))
    assert r.status_code == 200 and r.content == b"RIFFwav"
    assert r.headers["X-Library-Saved"] == "false"


def test_generation_audio_and_delete_endpoints(client, monkeypatch):
    import serve
    monkeypatch.setattr(serve, "_post_speak", lambda url, text, passphrase: b"RIFFwav")
    _register(client)
    client.post("/api/speak", json={"text": "hello"}, headers=auth_h(client))
    gid = client.get("/api/generations", headers=auth_h(client)).json()["generations"][0]["id"]
    a = client.get(f"/api/generations/{gid}/audio", headers=auth_h(client))
    assert a.status_code == 200 and a.content == b"RIFFwav"
    assert client.delete(f"/api/generations/{gid}", headers=auth_h(client)).status_code == 204
    assert client.get("/api/generations", headers=auth_h(client)).json()["generations"] == []


def test_generation_audio_404_when_missing(client):
    assert client.get("/api/generations/deadbeef/audio", headers=auth_h(client)).status_code == 404


# --- Task 7: migration endpoint ---


def test_migrate_endpoint_imports_legacy(client):
    import dataset
    import serve
    h = auth_h(client)
    acct = client.get("/api/auth/me", headers=h).json()["account"]["id"]
    st = serve._storage_for(serve.get_settings())
    dataset.save_clip(st, "prompt 0", wav24(2.0), wav24(2.0), None, prefix=f"accounts/{acct}/dataset/")
    r = client.post("/api/migrate", headers=h)
    assert r.status_code == 200 and r.json()["report"]["imported"] == 1
    names = [d["name"] for d in client.get("/api/datasets", headers=h).json()["datasets"]]
    assert "Imported voice" in names


def test_speak_save_runs_under_write_lock(client, monkeypatch):
    # The generations index is a read-modify-write; like delete_generation it must
    # hold _write_lock so concurrent /api/speak saves for one account can't lost-update.
    import serve
    monkeypatch.setattr(serve, "_post_speak", lambda url, text, passphrase: b"RIFFwav")
    held = {"locked_during_save": False}
    real_save = serve.generations.save_generation

    def _save(*a, **k):
        held["locked_during_save"] = serve._write_lock.locked()
        return real_save(*a, **k)

    monkeypatch.setattr(serve.generations, "save_generation", _save)
    _register(client)
    r = client.post("/api/speak", json={"text": "hello"}, headers=auth_h(client))
    assert r.status_code == 200
    assert held["locked_during_save"] is True
