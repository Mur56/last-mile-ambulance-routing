"""Secret-safe conformance smoke for the ordinary SeaweedFS S3 boundary."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit

import boto3  # type: ignore[import-untyped]
import httpx
from botocore.client import Config  # type: ignore[import-untyped]

from backend.app.settings import Settings
from backend.app.storage import ObjectStoreFailure, new_opaque_object_key
from backend.app.storage.bootstrap import APPROVED_ORDINARY_BUCKETS, ensure_ordinary_buckets
from backend.app.storage.s3 import S3ObjectStore

_CHECKS = (
    "BUCKET_CREATE_HEAD",
    "PUT_HEAD",
    "FULL_GET",
    "RANGE_GET",
    "PRESIGN_SHAPE",
    "UNSIGNED_DENIED",
    "DELETE",
)


def _secret(path: Path) -> str:
    value = path.read_text(encoding="utf-8").strip()
    if not value:
        raise RuntimeError("SECRET_UNAVAILABLE")
    return value


def _admin_client(settings: Settings) -> object:
    access_key = _secret(Path(".secrets/ordinary_s3_bootstrap_access_key"))
    secret_key = _secret(Path(".secrets/ordinary_s3_bootstrap_secret_key"))
    try:
        return boto3.client(
            "s3",
            endpoint_url=settings.object_store_ordinary_public_endpoint,
            region_name=settings.object_store_region,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            config=Config(
                signature_version="s3v4",
                connect_timeout=2,
                read_timeout=10,
                retries={"total_max_attempts": 1, "mode": "standard"},
                s3={"addressing_style": "path"},
            ),
        )
    finally:
        access_key = ""
        secret_key = ""


async def _run() -> tuple[bool, str]:
    settings = Settings(_env_file=(".env", ".env.local"))
    credentials = settings.read_ordinary_s3_credentials()
    if credentials is None:
        return False, "BUCKET_CREATE_HEAD"
    access_key, secret_key = credentials
    bucket = settings.object_store_artifact_bucket
    key = new_opaque_object_key()
    payload = b"participant-free-synthetic-s3-conformance-v1"
    digest = hashlib.sha256(payload).hexdigest()
    store = S3ObjectStore(
        endpoint_url=settings.object_store_ordinary_public_endpoint,
        public_endpoint_url=settings.object_store_ordinary_public_endpoint,
        region=settings.object_store_region,
        access_key=access_key.get_secret_value(),
        secret_key=secret_key.get_secret_value(),
        allowed_buckets=APPROVED_ORDINARY_BUCKETS,
        max_concurrency=2,
        max_object_bytes=1024,
        connect_timeout_s=2,
        read_timeout_s=10,
        path_style=True,
        presign_max_ttl_s=settings.object_store_presign_max_ttl_s,
    )
    created = False
    failed_check = "BUCKET_CREATE_HEAD"
    try:
        ensure_ordinary_buckets(_admin_client(settings), APPROVED_ORDINARY_BUCKETS)
        failed_check = "PUT_HEAD"
        stored = await store.put_verified_immutable(
            bucket=bucket,
            key=key,
            content=payload,
            expected_sha256=digest,
            mime_type="application/octet-stream",
            data_class="NON_SENSITIVE_EXPERIMENT_ARTIFACT",
        )
        created = True
        headed = await store.head(bucket=bucket, key=key)
        if headed is None or headed.etag != stored.etag or headed.sha256 != digest:
            return False, failed_check

        failed_check = "FULL_GET"
        if await store.read(bucket=bucket, key=key) != payload:
            return False, failed_check

        failed_check = "RANGE_GET"
        if await store.read_range(bucket=bucket, key=key, start=3, end=12) != payload[3:13]:
            return False, failed_check

        failed_check = "PRESIGN_SHAPE"
        signed_url = await store.presign_get(bucket=bucket, key=key, ttl_s=60)
        parsed_signed = urlsplit(signed_url)
        expected_endpoint = urlsplit(settings.object_store_ordinary_public_endpoint)
        if (
            parsed_signed.scheme != expected_endpoint.scheme
            or parsed_signed.netloc != expected_endpoint.netloc
            or "X-Amz-Signature=" not in parsed_signed.query
        ):
            return False, failed_check

        failed_check = "UNSIGNED_DENIED"
        unsigned_url = (
            f"{settings.object_store_ordinary_public_endpoint}/"
            f"{quote(bucket, safe='')}/{quote(key, safe='/')}"
        )
        async with httpx.AsyncClient(timeout=5, trust_env=False, follow_redirects=False) as client:
            unsigned = await client.get(unsigned_url)
        if unsigned.status_code != 403:
            return False, failed_check

        failed_check = "DELETE"
        await store.delete(bucket=bucket, key=key)
        created = False
        if await store.head(bucket=bucket, key=key) is not None:
            return False, failed_check
        return True, "COMPLETE"
    except (ObjectStoreFailure, OSError, RuntimeError, httpx.HTTPError):
        return False, failed_check
    finally:
        if created:
            try:
                await store.delete(bucket=bucket, key=key)
            except ObjectStoreFailure:
                pass


def main() -> None:
    try:
        ok, status = asyncio.run(_run())
    except Exception:
        ok, status = False, "BUCKET_CREATE_HEAD"
    allowed = set(_CHECKS) | {"COMPLETE"}
    safe_status = status if status in allowed else "BUCKET_CREATE_HEAD"
    print(json.dumps({"ok": ok, "status": safe_status}, sort_keys=True))
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
