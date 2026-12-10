"""Colab-side client for the voice backend. Holds NO Backblaze key.

Talks only to the backend (passphrase header) and uploads via the short-lived
presigned PUT URLs the backend issues. Every key used here must be in the
backend's allow-list (see server/presign.py).
"""
import json
import shutil
import time
import urllib.request
from pathlib import Path

PASSPHRASE_HEADER = "X-Voice-Passphrase"


def _urllib_request(method, url, headers=None, data=None):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    with urllib.request.urlopen(req, timeout=300) as resp:
        return resp.read()


def _urllib_download(url, headers, dest_path):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=300) as resp, open(dest_path, "wb") as out:
        shutil.copyfileobj(resp, out)


class BackendClient:
    def __init__(self, base_url, passphrase, _request=_urllib_request, _download=_urllib_download):
        self._base = base_url.rstrip("/")
        self._auth = {PASSPHRASE_HEADER: passphrase}
        self._request = _request
        self._download = _download

    def download_dataset(self, dest_zip):
        self._download(self._base + "/api/download", dict(self._auth), str(Path(dest_zip)))

    def put(self, key, data):
        body = json.dumps({"key": key}).encode()
        headers = {**self._auth, "Content-Type": "application/json"}
        resp = self._request("POST", self._base + "/api/train/upload-url", headers, body)
        url = json.loads(resp)["url"]
        self._request("PUT", url, {}, data)

    def write_status(self, status):
        payload = {**status, "updated_at": int(time.time())}
        self.put("training/status.json", json.dumps(payload).encode())

    def publish_sample(self, step, wav_bytes):
        name = "sample_step_%04d.wav" % int(step)
        self.put("training/samples/" + name, wav_bytes)
        return name

    def publish_model(self, version, onnx, onnx_json):
        base = "training/models/%s/" % version
        self.put(base + "model.onnx", onnx)
        self.put(base + "model.onnx.json", onnx_json)
        # Pointer goes live only after the objects it names exist.
        pointer = {"version": version, "model": base + "model.onnx", "config": base + "model.onnx.json"}
        self.put("training/current.json", json.dumps(pointer).encode())
