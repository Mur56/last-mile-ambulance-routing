"""Ordinary object-store immutability and verification tests."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import ClientError

from backend.app.storage import ObjectStoreFailure, new_opaque_object_key
from backend.app.storage.bootstrap import (
    APPROVED_ORDINARY_BUCKETS,
    BucketBootstrapFailure,
    ensure_ordinary_buckets,
)
from backend.app.storage.filesystem import FilesystemObjectStore
from backend.app.storage.s3 import S3ObjectStore


def _not_found(operation: str) -> ClientError:
    return ClientError({"Error": {"Code": "NoSuchKey"}}, operation)


class _FakeS3Client:
    def __init__(self, base_url: str = "http://store.test") -> None:
        self.objects: dict[tuple[str, str], dict[str, Any]] = {}
        self.corrupt_reads = False
        self.malformed_content_length = False
        self.base_url = base_url

    def head_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        try:
            value = self.objects[(Bucket, Key)]
        except KeyError:
            raise _not_found("HeadObject") from None
        return {
            "ContentLength": (
                "not-an-integer" if self.malformed_content_length else len(value["content"])
            ),
            "ContentType": value["content_type"],
            "Metadata": dict(value["metadata"]),
            "ETag": value["etag"],
        }

    def put_object(self, **kwargs: Any) -> dict[str, str]:
        content = bytes(kwargs["Body"])
        etag = f'"{hashlib.md5(content, usedforsecurity=False).hexdigest()}"'
        self.objects[(kwargs["Bucket"], kwargs["Key"])] = {
            "content": content,
            "content_type": kwargs["ContentType"],
            "metadata": dict(kwargs["Metadata"]),
            "etag": etag,
        }
        return {"ETag": etag}

    def get_object(self, **kwargs: Any) -> dict[str, io.BytesIO]:
        try:
            content = bytes(self.objects[(kwargs["Bucket"], kwargs["Key"])]["content"])
        except KeyError:
            raise _not_found("GetObject") from None
        range_value = kwargs.get("Range")
        if range_value:
            start_text, end_text = str(range_value).removeprefix("bytes=").split("-", 1)
            content = content[int(start_text) : int(end_text) + 1]
        elif self.corrupt_reads:
            content = content[:-1] + bytes([content[-1] ^ 1])
        return {"Body": io.BytesIO(content)}

    def delete_object(self, *, Bucket: str, Key: str) -> dict[str, object]:
        self.objects.pop((Bucket, Key), None)
        return {}

    def generate_presigned_url(self, *_args: object, **kwargs: Any) -> str:
        params = kwargs["Params"]
        return (
            f"{self.base_url}/{params['Bucket']}/{params['Key']}"
            "?X-Amz-Signature=not-a-real-signature"
        )


def _s3_store(client: _FakeS3Client) -> S3ObjectStore:
    presign_client = _FakeS3Client("http://localhost:8333")
    return S3ObjectStore(
        endpoint_url="http://store.test",
        public_endpoint_url="http://localhost:8333",
        region="local",
        access_key="test-access",
        secret_key="test-secret",  # noqa: S106 - inert adapter double credential
        allowed_buckets=APPROVED_ORDINARY_BUCKETS,
        max_concurrency=2,
        max_object_bytes=1024,
        connect_timeout_s=1,
        read_timeout_s=1,
        path_style=True,
        presign_max_ttl_s=300,
        client=client,
        presign_client=presign_client,
    )


@pytest.mark.asyncio
async def test_filesystem_store_is_exclusive_bounded_and_hash_verified(tmp_path: Path) -> None:
    store = FilesystemObjectStore(
        tmp_path,
        allowed_buckets=APPROVED_ORDINARY_BUCKETS,
        max_concurrency=2,
        max_object_bytes=64,
    )
    content = b"participant-free"
    digest = hashlib.sha256(content).hexdigest()
    key = new_opaque_object_key()
    stored = await store.put_verified_immutable(
        bucket="operational-audio",
        key=key,
        content=content,
        expected_sha256=digest,
        mime_type="audio/wav",
        data_class="PARTICIPANT_FREE_SYNTHETIC",
    )
    assert stored.backend == "FILESYSTEM_ORDINARY_V1"
    assert stored.etag == f"sha256:{digest}"
    assert await store.read(bucket="operational-audio", key=key) == content
    ranged = await store.read_range(bucket="operational-audio", key=key, start=2, end=6)
    assert ranged == content[2:7]
    assert (await store.head(bucket="operational-audio", key=key)).sha256 == digest  # type: ignore[union-attr]

    with pytest.raises(ObjectStoreFailure, match="OBJECT_KEY_CONFLICT"):
        await store.put_verified_immutable(
            bucket="operational-audio",
            key=key,
            content=content,
            expected_sha256=digest,
            mime_type="audio/wav",
            data_class="PARTICIPANT_FREE_SYNTHETIC",
        )
    await store.delete(bucket="operational-audio", key=key)
    assert await store.head(bucket="operational-audio", key=key) is None


@pytest.mark.asyncio
async def test_ordinary_boundary_rejects_paths_buckets_and_data_classes(tmp_path: Path) -> None:
    store = FilesystemObjectStore(
        tmp_path,
        allowed_buckets=APPROVED_ORDINARY_BUCKETS,
        max_concurrency=1,
        max_object_bytes=8,
    )
    content = b"safe"
    digest = hashlib.sha256(content).hexdigest()
    common = {
        "content": content,
        "expected_sha256": digest,
        "mime_type": "application/octet-stream",
        "data_class": "PARTICIPANT_FREE_SYNTHETIC",
    }
    with pytest.raises(ObjectStoreFailure, match="OBJECT_KEY_NOT_OPAQUE"):
        await store.put_verified_immutable(
            bucket="operational-audio", key="../escape", **common  # type: ignore[arg-type]
        )
    with pytest.raises(ObjectStoreFailure, match="OBJECT_BUCKET_OUTSIDE_ORDINARY_ALLOWLIST"):
        await store.put_verified_immutable(
            bucket="research-audio", key=new_opaque_object_key(), **common  # type: ignore[arg-type]
        )
    with pytest.raises(ObjectStoreFailure, match="OBJECT_DATA_CLASS_OUTSIDE_ORDINARY_BOUNDARY"):
        await store.put_verified_immutable(
            bucket="operational-audio",
            key=new_opaque_object_key(),
            content=content,
            expected_sha256=digest,
            mime_type="application/octet-stream",
            data_class="PARTICIPANT_AUDIO",  # type: ignore[arg-type]
        )


@pytest.mark.asyncio
async def test_s3_store_head_get_range_presign_and_delete() -> None:
    client = _FakeS3Client()
    store = _s3_store(client)
    content = b"verified-s3-object"
    digest = hashlib.sha256(content).hexdigest()
    key = new_opaque_object_key()
    stored = await store.put_verified_immutable(
        bucket="experiment-artifacts",
        key=key,
        content=content,
        expected_sha256=digest,
        mime_type="application/octet-stream",
        data_class="NON_SENSITIVE_EXPERIMENT_ARTIFACT",
    )
    assert stored.backend == "SEAWEEDFS_S3_ORDINARY_V1"
    assert stored.provenance["conditional_put_used"] is False
    assert await store.read(bucket="experiment-artifacts", key=key) == content
    ranged = await store.read_range(bucket="experiment-artifacts", key=key, start=1, end=4)
    assert ranged == content[1:5]
    signed_url = await store.presign_get(
        bucket="experiment-artifacts", key=key, ttl_s=60
    )
    assert signed_url.startswith("http://localhost:8333/experiment-artifacts/")
    assert "X-Amz-Signature=" in signed_url
    assert "store.test" not in signed_url
    await store.delete(bucket="experiment-artifacts", key=key)
    assert await store.head(bucket="experiment-artifacts", key=key) is None


@pytest.mark.asyncio
async def test_s3_store_cleans_up_a_post_write_hash_failure() -> None:
    client = _FakeS3Client()
    client.corrupt_reads = True
    store = _s3_store(client)
    content = b"verified-before-upload"
    key = new_opaque_object_key()
    with pytest.raises(ObjectStoreFailure, match="OBJECT_POST_WRITE_HASH_MISMATCH"):
        await store.put_verified_immutable(
            bucket="operational-audio",
            key=key,
            content=content,
            expected_sha256=hashlib.sha256(content).hexdigest(),
            mime_type="audio/wav",
            data_class="PARTICIPANT_FREE_SYNTHETIC",
        )
    assert ("operational-audio", key) not in client.objects


@pytest.mark.asyncio
async def test_s3_store_cleans_up_malformed_post_write_metadata() -> None:
    client = _FakeS3Client()
    client.malformed_content_length = True
    store = _s3_store(client)
    content = b"bounded-metadata-check"
    key = new_opaque_object_key()
    with pytest.raises(ObjectStoreFailure, match="OBJECT_CONTENT_LENGTH_INVALID"):
        await store.put_verified_immutable(
            bucket="operational-audio",
            key=key,
            content=content,
            expected_sha256=hashlib.sha256(content).hexdigest(),
            mime_type="audio/wav",
            data_class="PARTICIPANT_FREE_SYNTHETIC",
        )
    assert ("operational-audio", key) not in client.objects


@pytest.mark.asyncio
async def test_s3_presign_ttl_is_bounded() -> None:
    store = _s3_store(_FakeS3Client())
    with pytest.raises(ObjectStoreFailure, match="OBJECT_PRESIGN_TTL_OUT_OF_BOUNDS"):
        await store.presign_get(
            bucket="experiment-artifacts",
            key=new_opaque_object_key(),
            ttl_s=301,
        )


class _FakeBucketAdmin:
    def __init__(self) -> None:
        self.buckets: set[str] = set()

    def head_bucket(self, *, Bucket: str) -> None:
        if Bucket not in self.buckets:
            raise ClientError({"Error": {"Code": "NoSuchBucket"}}, "HeadBucket")

    def create_bucket(self, *, Bucket: str) -> None:
        self.buckets.add(Bucket)


def test_bootstrap_creates_exactly_the_two_ordinary_buckets() -> None:
    client = _FakeBucketAdmin()
    assert ensure_ordinary_buckets(client, APPROVED_ORDINARY_BUCKETS) == (
        "experiment-artifacts",
        "operational-audio",
    )
    assert client.buckets == APPROVED_ORDINARY_BUCKETS
    with pytest.raises(BucketBootstrapFailure, match="BUCKET_ALLOWLIST_MISMATCH"):
        ensure_ordinary_buckets(client, frozenset({"research-audio"}))
