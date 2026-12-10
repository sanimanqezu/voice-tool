import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "training"))

import backend_client  # noqa: E402
from backend_client import BackendClient, register_endpoint  # noqa: E402


def test_register_endpoint_sends_bearer_token():
    calls = []

    def stub(url, headers, data):
        calls.append((url, headers, data))
        return 200

    status = register_endpoint(
        "https://api.example/", "tok123", "https://abc.trycloudflare.com", http_post=stub
    )
    assert status == 200
    assert len(calls) == 1
    url, headers, data = calls[0]
    assert url == "https://api.example/api/voice/endpoint"
    assert headers["Authorization"] == "Bearer tok123"
    assert json.loads(data) == {"url": "https://abc.trycloudflare.com"}


def test_download_dataset_sends_bearer_token(tmp_path):
    calls = []
    dest = tmp_path / "d.zip"

    def stream(url, headers, dest_path):
        calls.append((url, headers))
        Path(dest_path).write_bytes(b"ZIP")

    c = BackendClient("https://api.example", "tok123", _download=stream)
    c.download_dataset(dest)
    assert dest.read_bytes() == b"ZIP"
    assert calls[0][0] == "https://api.example/api/download"
    assert calls[0][1]["Authorization"] == "Bearer tok123"
