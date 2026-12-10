import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "training"))

from backend_client import BackendClient  # noqa: E402


class FakeHttp:
    """Records every request; answers upload-url calls with a fake presigned URL."""

    def __init__(self):
        self.calls = []

    def __call__(self, method, url, headers=None, data=None):
        self.calls.append({"method": method, "url": url, "headers": headers or {}, "data": data})
        if url.endswith("/api/train/upload-url"):
            key = json.loads(data)["key"]
            return json.dumps({"url": "https://b2.example/" + key + "?sig=1"}).encode()
        return b""

    def puts(self):
        return [c for c in self.calls if c["method"] == "PUT"]


def make():
    http = FakeHttp()
    return BackendClient("https://api.example/", "pw", _request=http), http


def test_put_asks_for_url_then_puts_bytes():
    c, http = make()
    c.put("training/status.json", b"hello")
    ask, put = http.calls
    assert ask["method"] == "POST"
    assert ask["url"] == "https://api.example/api/train/upload-url"
    assert json.loads(ask["data"]) == {"key": "training/status.json"}
    assert ask["headers"]["X-Voice-Passphrase"] == "pw"
    assert put["method"] == "PUT"
    assert put["url"] == "https://b2.example/training/status.json?sig=1"
    assert put["data"] == b"hello"
    assert "X-Voice-Passphrase" not in put["headers"]


def test_put_sends_key_unchanged_without_validation():
    c, http = make()
    c.put("evil/key", b"x")
    assert json.loads(http.calls[0]["data"]) == {"key": "evil/key"}


def test_write_status_sets_updated_at():
    c, http = make()
    c.write_status({"status": "training", "step": 3, "updated_at": 1})
    ask = http.calls[0]
    assert json.loads(ask["data"])["key"] == "training/status.json"
    body = json.loads(http.puts()[0]["data"])
    assert body["status"] == "training" and body["step"] == 3
    assert body["updated_at"] > 1_000_000_000


def test_publish_sample_zero_pads_and_returns_name():
    c, http = make()
    name = c.publish_sample(40, b"RIFF")
    assert name == "sample_step_0040.wav"
    assert json.loads(http.calls[0]["data"])["key"] == "training/samples/sample_step_0040.wav"
    assert http.puts()[0]["data"] == b"RIFF"


def test_publish_model_uploads_objects_before_pointer():
    c, http = make()
    c.publish_model("v1", b"onnx", b'{"a":1}')
    keys = [json.loads(x["data"])["key"] for x in http.calls if x["method"] == "POST"]
    assert keys == [
        "training/models/v1/model.onnx",
        "training/models/v1/model.onnx.json",
        "training/current.json",
    ]
    puts = http.puts()
    assert puts[0]["data"] == b"onnx"
    assert puts[1]["data"] == b'{"a":1}'
    assert json.loads(puts[2]["data"]) == {
        "version": "v1",
        "model": "training/models/v1/model.onnx",
        "config": "training/models/v1/model.onnx.json",
    }


def test_download_dataset_streams_to_file(tmp_path):
    calls = []
    dest = tmp_path / "d.zip"

    def stream(url, headers, dest_path):
        calls.append((url, headers))
        Path(dest_path).write_bytes(b"ZIP")

    c = BackendClient("https://api.example", "pw", _download=stream)
    c.download_dataset(dest)
    assert dest.read_bytes() == b"ZIP"
    assert calls[0][0] == "https://api.example/api/download"
    assert calls[0][1]["X-Voice-Passphrase"] == "pw"
