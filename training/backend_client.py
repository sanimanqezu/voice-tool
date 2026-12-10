"""Colab-side client for the voice backend. Holds NO Backblaze key.

Talks only to the backend with a per-account Colab token (Bearer): downloads
that account's recorded reference clips (via the backend's /api/download zip)
and registers the live Colab tunnel URL so the site's /api/speak can proxy to it.

Get the token from the site: open the profile menu and choose "Copy Colab token".
"""
import json
import shutil
import urllib.request
from pathlib import Path


def _bearer(token):
    return {"Authorization": "Bearer " + token}


def _urllib_download(url, headers, dest_path):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=300) as resp, open(dest_path, "wb") as out:
        shutil.copyfileobj(resp, out)


def _http_post_status(url, headers, data):
    req = urllib.request.Request(url, data=data, method="POST", headers=headers or {})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.status


def register_endpoint(base_url, token, public_url, http_post=_http_post_status):
    """Tell the backend where the live Colab voice is reachable.

    POSTs {"url": public_url} to <base_url>/api/voice/endpoint with the account's
    Colab token and returns the HTTP status. http_post is injectable.
    """
    url = base_url.rstrip("/") + "/api/voice/endpoint"
    headers = dict(_bearer(token))
    headers["Content-Type"] = "application/json"
    data = json.dumps({"url": public_url}).encode()
    return http_post(url, headers, data)


class BackendClient:
    def __init__(self, base_url, token, _download=_urllib_download):
        self._base = base_url.rstrip("/")
        self._auth = _bearer(token)
        self._download = _download

    def download_dataset(self, dest_zip):
        self._download(self._base + "/api/download", dict(self._auth), str(Path(dest_zip)))
