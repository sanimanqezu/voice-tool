"""Read-only Backblaze B2 (S3-compatible) download with on-disk caching.

The cache logic is kept pure and injectable (pass a `download_fn`) so it is
testable without boto3 or network. `make_downloader`/`make_lister` build the real
boto3-backed callables and lazy-import boto3, so local zero-shot mode never needs
boto3 installed. Credentials come only from LocalSettings (env); never logged.
"""
from pathlib import Path


def download_cached(key: str, dest_path, download_fn, min_bytes: int = 1) -> Path:
    """Return a local path for `key`, downloading once via download_fn(key, tmp)
    only if it is not already cached. Download is atomic (temp then replace), and
    a failed download leaves no partial file behind.
    """
    dest = Path(dest_path)
    if dest.exists() and dest.stat().st_size >= min_bytes:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    try:
        download_fn(key, str(tmp))
        tmp.replace(dest)
    finally:
        if tmp.exists():
            tmp.unlink()
    return dest


def _client(settings):
    """Build a boto3 S3 client pointed at B2. Lazy import so zero-shot needs no boto3."""
    missing = [n for n, v in {
        "B2_KEY_ID": settings.b2_key_id,
        "B2_APP_KEY": settings.b2_app_key,
        "B2_BUCKET": settings.b2_bucket,
        "B2_ENDPOINT": settings.b2_endpoint,
    }.items() if not v]
    if missing:
        raise RuntimeError("B2 not configured; missing: " + ", ".join(missing))
    import boto3  # lazy
    return boto3.client(
        "s3",
        endpoint_url=settings.b2_endpoint,
        aws_access_key_id=settings.b2_key_id,
        aws_secret_access_key=settings.b2_app_key,
        region_name=settings.b2_region,
    )


def make_downloader(settings):
    """A download_fn(key, dest_path) backed by B2; raises KeyError if absent."""
    client = _client(settings)
    bucket = settings.b2_bucket

    def download(key: str, dest_path: str):
        try:
            client.download_file(bucket, key, dest_path)
        except client.exceptions.ClientError as e:
            code = e.response.get("Error", {}).get("Code")
            if code in ("404", "NoSuchKey", "NotFound"):
                raise KeyError(key) from None
            raise

    return download


def make_lister(settings):
    """A lister(prefix) -> list[str] of object keys under prefix, from B2."""
    client = _client(settings)
    bucket = settings.b2_bucket

    def lister(prefix: str):
        keys, token = [], None
        while True:
            kwargs = {"Bucket": bucket, "Prefix": prefix}
            if token:
                kwargs["ContinuationToken"] = token
            resp = client.list_objects_v2(**kwargs)
            keys.extend(obj["Key"] for obj in resp.get("Contents", []))
            if not resp.get("IsTruncated"):
                return keys
            token = resp["NextContinuationToken"]

    return lister
