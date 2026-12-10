from unittest.mock import MagicMock

import pytest

from presign import generate_put_url, is_allowed_upload_key
from storage import LocalStorage, S3Storage


@pytest.mark.parametrize("key", [
    "training/status.json",
    "training/current.json",
    "training/samples/sample_step_0001.wav",
    "training/samples/sample_step_12.wav",
    "training/models/v3/model.onnx",
    "training/models/v3/model.onnx.json",
    "training/models/v1.2_beta-3/model.onnx",
])
def test_allowed_keys(key):
    assert is_allowed_upload_key(key)


@pytest.mark.parametrize("key", [
    "dataset/x",
    "training/../secret",
    "../x",
    "/etc/passwd",
    "/training/status.json",
    "training/evil.sh",
    "",
    "training/status.json|x",
    "training\\status.json",
    "training/samples/sample_step_.wav",
    "training/samples/sample_step_1a.wav",
    "training/samples/sample_step_0001.wav.exe",
    "training/models//model.onnx",
    "training/models/v3/other.onnx",
    "training/models/v3/x/model.onnx",
    "training/models/../model.onnx",
    "training/status.json\n",
])
def test_rejected_keys(key):
    assert not is_allowed_upload_key(key)


def test_generate_put_url_s3():
    client = MagicMock()
    client.generate_presigned_url.return_value = "https://signed"
    s = S3Storage("bkt", client)
    assert generate_put_url(s, "training/status.json") == "https://signed"
    client.generate_presigned_url.assert_called_once_with(
        "put_object", Params={"Bucket": "bkt", "Key": "training/status.json"}, ExpiresIn=900
    )


def test_generate_put_url_custom_expiry():
    client = MagicMock()
    s = S3Storage("bkt", client)
    generate_put_url(s, "k", expires=60)
    assert client.generate_presigned_url.call_args.kwargs["ExpiresIn"] == 60


def test_generate_put_url_local_raises(tmp_path):
    with pytest.raises(TypeError):
        generate_put_url(LocalStorage(tmp_path), "training/status.json")
