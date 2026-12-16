"""Create only the two approved ordinary buckets with bootstrap credentials."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, cast

import boto3  # type: ignore[import-untyped]
from botocore.client import Config  # type: ignore[import-untyped]
from botocore.exceptions import BotoCoreError, ClientError  # type: ignore[import-untyped]

APPROVED_ORDINARY_BUCKETS = frozenset({"operational-audio", "experiment-artifacts"})
_NOT_FOUND_CODES = frozenset({"404", "NoSuchBucket", "NotFound"})


class BucketBootstrapFailure(RuntimeError):
    pass


def _read_secret(path_value: str | None) -> str:
    if not path_value:
        raise BucketBootstrapFailure("SECRET_PATH_MISSING")
    try:
        value = Path(path_value).read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise BucketBootstrapFailure("SECRET_FILE_UNREADABLE") from exc
    if not value:
        raise BucketBootstrapFailure("SECRET_FILE_EMPTY")
    return value


def _error_code(exc: ClientError) -> str:
    response = cast(dict[str, Any], exc.response)
    error = response.get("Error")
    return str(error.get("Code", "")) if isinstance(error, dict) else ""


def ensure_ordinary_buckets(client: Any, buckets: frozenset[str]) -> tuple[str, ...]:
    if buckets != APPROVED_ORDINARY_BUCKETS:
        raise BucketBootstrapFailure("BUCKET_ALLOWLIST_MISMATCH")
    for bucket in sorted(buckets):
        try:
            client.head_bucket(Bucket=bucket)
        except ClientError as exc:
            if _error_code(exc) not in _NOT_FOUND_CODES:
                raise BucketBootstrapFailure("BUCKET_HEAD_FAILED") from exc
            try:
                client.create_bucket(Bucket=bucket)
            except (BotoCoreError, ClientError) as create_exc:
                raise BucketBootstrapFailure("BUCKET_CREATE_FAILED") from create_exc
        try:
            client.head_bucket(Bucket=bucket)
        except (BotoCoreError, ClientError) as exc:
            raise BucketBootstrapFailure("BUCKET_POST_CREATE_HEAD_FAILED") from exc
    return tuple(sorted(buckets))


def main() -> None:
    access_key = ""
    secret_key = ""
    try:
        endpoint = os.environ["OBJECT_STORE_ORDINARY_INTERNAL_ENDPOINT"].strip().rstrip("/")
        region = os.environ.get("OBJECT_STORE_REGION", "local")
        access_key = _read_secret(os.environ.get("OBJECT_STORE_BOOTSTRAP_ACCESS_KEY_FILE"))
        secret_key = _read_secret(os.environ.get("OBJECT_STORE_BOOTSTRAP_SECRET_KEY_FILE"))
        client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            region_name=region,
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
        initialized = ensure_ordinary_buckets(client, APPROVED_ORDINARY_BUCKETS)
    except (BucketBootstrapFailure, BotoCoreError, ClientError, KeyError, ValueError):
        print(json.dumps({"status": "FAILED", "stage": "ORDINARY_BUCKET_INITIALIZATION"}))
        raise SystemExit(1) from None
    finally:
        access_key = ""
        secret_key = ""
    print(json.dumps({"status": "READY", "bucket_count": len(initialized)}))


if __name__ == "__main__":
    main()
