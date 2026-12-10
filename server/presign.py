"""Which object keys a training client may upload, and presigned PUT URL minting."""
import re

from storage import S3Storage

# Explicit allowlist, each pattern anchored start-to-end (\Z, so no trailing-newline slip).
_ALLOWED_PATTERNS = [
    re.compile(r"training/status\.json\Z"),
    re.compile(r"training/current\.json\Z"),
    re.compile(r"training/samples/sample_step_[0-9]+\.wav\Z"),
    re.compile(r"training/models/[A-Za-z0-9._-]+/model\.onnx\Z"),
    re.compile(r"training/models/[A-Za-z0-9._-]+/model\.onnx\.json\Z"),
]


def is_allowed_upload_key(key: str) -> bool:
    if not isinstance(key, str) or not key:
        return False
    if ".." in key or key.startswith("/") or "\\" in key or "|" in key:
        return False
    return any(p.match(key) for p in _ALLOWED_PATTERNS)


def generate_put_url(storage, key: str, expires: int = 900) -> str:
    if not isinstance(storage, S3Storage):
        raise TypeError("presigned URLs require S3Storage")
    return storage.client.generate_presigned_url(
        "put_object", Params={"Bucket": storage.bucket, "Key": key}, ExpiresIn=expires
    )
