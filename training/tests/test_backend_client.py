import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import backend_client  # noqa: E402


def test_register_endpoint_posts_url_and_passphrase():
    calls = []

    def stub(url, headers, data):
        calls.append((url, headers, data))
        return 200

    status = backend_client.register_endpoint(
        "https://api.example.com/", "secret", "https://abc.trycloudflare.com", http_post=stub
    )

    assert status == 200
    assert len(calls) == 1
    url, headers, data = calls[0]
    assert url == "https://api.example.com/api/voice/endpoint"
    assert headers[backend_client.PASSPHRASE_HEADER] == "secret"
    assert json.loads(data) == {"url": "https://abc.trycloudflare.com"}
