"""Bounded adapter for an authenticated S3-compatible ordinary store."""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections.abc import Callable
from typing import Any, TypeVar, cast

import boto3  # type: ignore[import-untyped]
from botocore.client import Config  # type: ignore[import-untyped]
from botocore.exceptions import BotoCoreError, ClientError  # type: ignore[import-untyped]

from .contracts import (
    ObjectMetadata,
    ObjectStoreFailure,
    OrdinaryDataClass,
    validate_data_class,
    validate_opaque_key,
    validate_sha256,
)

T = TypeVar("T")
_NOT_FOUND_CODES = frozenset({"404", "NoSuchKey", "NoSuchBucket", "NotFound"})


class S3ObjectStore:
    backend_name = "SEAWEEDFS_S3_ORDINARY_V1"

    def __init__(
        self,
        *,
        endpoint_url: str,
        public_endpoint_url: str,
        region: str,
        access_key: str,
        secret_key: str,
        allowed_buckets: frozenset[str],
        max_concurrency: int,
        max_object_bytes: int,
        connect_timeout_s: float,
        read_timeout_s: float,
        path_style: bool,
        presign_max_ttl_s: int,
        client: Any | None = None,
        presign_client: Any | None = None,
    ) -> None:
        self._allowed_buckets = allowed_buckets
        self._max_object_bytes = max_object_bytes
        self._presign_max_ttl_s = presign_max_ttl_s
        self._semaphore = asyncio.Semaphore(max_concurrency)
        client_config = Config(
            signature_version="s3v4",
            connect_timeout=connect_timeout_s,
            read_timeout=read_timeout_s,
            retries={"total_max_attempts": 1, "mode": "standard"},
            s3={"addressing_style": "path" if path_style else "virtual"},
        )
        self._client = client or boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            region_name=region,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            config=client_config,
        )
        self._presign_client = presign_client or boto3.client(
            "s3",
            endpoint_url=public_endpoint_url,
            region_name=region,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            config=client_config,
        )

    async def _run(self, function: Callable[..., T], *args: object, **kwargs: object) -> T:
        async with self._semaphore:
            try:
                return await asyncio.to_thread(function, *args, **kwargs)
            except ObjectStoreFailure:
                raise
            except (BotoCoreError, ClientError, OSError) as exc:
                raise ObjectStoreFailure("OBJECT_STORE_REQUEST_FAILED") from exc

    def _validate_location(self, bucket: str, key: str) -> None:
        if bucket not in self._allowed_buckets:
            raise ObjectStoreFailure("OBJECT_BUCKET_OUTSIDE_ORDINARY_ALLOWLIST")
        validate_opaque_key(key)

    @staticmethod
    def _error_code(exc: ClientError) -> str:
        response = cast(dict[str, Any], exc.response)
        error = response.get("Error")
        return str(error.get("Code", "")) if isinstance(error, dict) else ""

    def _head_sync(self, bucket: str, key: str) -> dict[str, Any] | None:
        try:
            return cast(dict[str, Any], self._client.head_object(Bucket=bucket, Key=key))
        except ClientError as exc:
            if self._error_code(exc) in _NOT_FOUND_CODES:
                return None
            raise

    @staticmethod
    def _content_length(response: dict[str, Any]) -> int:
        value = response.get("ContentLength")
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ObjectStoreFailure("OBJECT_CONTENT_LENGTH_INVALID")
        return value

    @staticmethod
    def _read_response_body(response: dict[str, Any], max_bytes: int) -> bytes:
        body = response.get("Body")
        if body is None:
            raise ObjectStoreFailure("OBJECT_READ_BODY_MISSING")
        try:
            content = cast(bytes, body.read(max_bytes + 1))
            if len(content) > max_bytes:
                raise ObjectStoreFailure("OBJECT_SIZE_LIMIT_EXCEEDED")
            return content
        finally:
            close = getattr(body, "close", None)
            if callable(close):
                close()

    def _get_sync(
        self,
        bucket: str,
        key: str,
        range_header: str | None = None,
        max_bytes: int | None = None,
    ) -> bytes:
        arguments: dict[str, object] = {"Bucket": bucket, "Key": key}
        if range_header is not None:
            arguments["Range"] = range_header
        try:
            response = cast(dict[str, Any], self._client.get_object(**arguments))
        except ClientError as exc:
            if self._error_code(exc) in _NOT_FOUND_CODES:
                raise ObjectStoreFailure("OBJECT_NOT_FOUND") from exc
            raise
        return self._read_response_body(response, max_bytes or self._max_object_bytes)

    async def put_verified_immutable(
        self,
        *,
        bucket: str,
        key: str,
        content: bytes,
        expected_sha256: str,
        mime_type: str,
        data_class: OrdinaryDataClass,
    ) -> ObjectMetadata:
        self._validate_location(bucket, key)
        validate_sha256(expected_sha256)
        validate_data_class(data_class)
        if len(content) > self._max_object_bytes:
            raise ObjectStoreFailure("OBJECT_SIZE_LIMIT_EXCEEDED")
        if hashlib.sha256(content).hexdigest() != expected_sha256:
            raise ObjectStoreFailure("OBJECT_INPUT_HASH_MISMATCH")
        if await self._run(self._head_sync, bucket, key) is not None:
            raise ObjectStoreFailure("OBJECT_KEY_CONFLICT")

        write_token = uuid.uuid4().hex
        put_started = False
        try:
            put_started = True
            put_response = await self._run(
                self._client.put_object,
                Bucket=bucket,
                Key=key,
                Body=content,
                ContentType=mime_type,
                Metadata={
                    "sha256": expected_sha256,
                    "data-class": data_class,
                    "write-token": write_token,
                },
            )
            head = await self._run(self._head_sync, bucket, key)
            if head is None:
                raise ObjectStoreFailure("OBJECT_POST_WRITE_HEAD_MISSING")
            response_metadata = head.get("Metadata")
            metadata = response_metadata if isinstance(response_metadata, dict) else {}
            if self._content_length(head) != len(content):
                raise ObjectStoreFailure("OBJECT_POST_WRITE_SIZE_MISMATCH")
            if metadata.get("sha256") != expected_sha256:
                raise ObjectStoreFailure("OBJECT_POST_WRITE_METADATA_MISMATCH")
            if metadata.get("write-token") != write_token:
                raise ObjectStoreFailure("OBJECT_POST_WRITE_TOKEN_MISMATCH")
            verified = await self._run(self._get_sync, bucket, key)
            if len(verified) != len(content):
                raise ObjectStoreFailure("OBJECT_POST_WRITE_SIZE_MISMATCH")
            if hashlib.sha256(verified).hexdigest() != expected_sha256:
                raise ObjectStoreFailure("OBJECT_POST_WRITE_HASH_MISMATCH")
            put_mapping = put_response if isinstance(put_response, dict) else {}
            etag_value = head.get("ETag") or put_mapping.get("ETag")
            if not isinstance(etag_value, str) or not etag_value.strip('"'):
                raise ObjectStoreFailure("OBJECT_POST_WRITE_ETAG_MISSING")
            return ObjectMetadata(
                bucket=bucket,
                key=key,
                byte_count=len(content),
                sha256=expected_sha256,
                mime_type=str(head.get("ContentType") or mime_type),
                etag=etag_value.strip('"'),
                backend=self.backend_name,
                provenance={
                    "adapter": "s3-compatible-v1",
                    "implementation": "SEAWEEDFS_4_29",
                    "verification": "PRE_HEAD_POST_HEAD_AND_FULL_SHA256",
                    "immutability": "OPAQUE_UUID_WITH_COLLISION_HEAD_CHECK",
                    "conditional_put_used": False,
                    "data_class": data_class,
                },
            )
        except ObjectStoreFailure as exc:
            if put_started:
                await self._cleanup_failed_write(bucket, key, write_token, exc.code)
            raise

    async def _cleanup_failed_write(
        self, bucket: str, key: str, write_token: str, original_code: str
    ) -> None:
        try:
            head = await self._run(self._head_sync, bucket, key)
            if head is None:
                return
            metadata_value = head.get("Metadata")
            metadata = metadata_value if isinstance(metadata_value, dict) else {}
            if metadata.get("write-token") != write_token:
                raise ObjectStoreFailure("OBJECT_FAILED_WRITE_OWNERSHIP_UNKNOWN")
            await self._run(self._client.delete_object, Bucket=bucket, Key=key)
            if await self._run(self._head_sync, bucket, key) is not None:
                raise ObjectStoreFailure("OBJECT_FAILED_WRITE_CLEANUP_UNVERIFIED")
        except ObjectStoreFailure as exc:
            raise ObjectStoreFailure(
                f"OBJECT_FAILED_WRITE_CLEANUP_FAILED:{original_code}"
            ) from exc

    async def head(self, *, bucket: str, key: str) -> ObjectMetadata | None:
        self._validate_location(bucket, key)
        response = await self._run(self._head_sync, bucket, key)
        if response is None:
            return None
        response_metadata = response.get("Metadata")
        metadata = response_metadata if isinstance(response_metadata, dict) else {}
        digest = str(metadata.get("sha256", ""))
        validate_sha256(digest)
        etag = str(response.get("ETag", "")).strip('"')
        if not etag:
            raise ObjectStoreFailure("OBJECT_ETAG_MISSING")
        return ObjectMetadata(
            bucket=bucket,
            key=key,
            byte_count=self._content_length(response),
            sha256=digest,
            mime_type=str(response.get("ContentType") or "application/octet-stream"),
            etag=etag,
            backend=self.backend_name,
            provenance={"adapter": "s3-compatible-v1", "verification": "HEAD_METADATA"},
        )

    async def read(self, *, bucket: str, key: str) -> bytes:
        self._validate_location(bucket, key)
        head = await self._run(self._head_sync, bucket, key)
        if head is None:
            raise ObjectStoreFailure("OBJECT_NOT_FOUND")
        if self._content_length(head) > self._max_object_bytes:
            raise ObjectStoreFailure("OBJECT_SIZE_LIMIT_EXCEEDED")
        return await self._run(self._get_sync, bucket, key)

    async def read_range(self, *, bucket: str, key: str, start: int, end: int) -> bytes:
        self._validate_location(bucket, key)
        if start < 0 or end < start:
            raise ObjectStoreFailure("OBJECT_RANGE_INVALID")
        length = end - start + 1
        if length > self._max_object_bytes:
            raise ObjectStoreFailure("OBJECT_SIZE_LIMIT_EXCEEDED")
        return await self._run(
            self._get_sync,
            bucket,
            key,
            f"bytes={start}-{end}",
            length,
        )

    async def delete(self, *, bucket: str, key: str) -> None:
        self._validate_location(bucket, key)
        await self._run(self._client.delete_object, Bucket=bucket, Key=key)

    async def presign_get(self, *, bucket: str, key: str, ttl_s: int) -> str:
        self._validate_location(bucket, key)
        if ttl_s < 1 or ttl_s > self._presign_max_ttl_s:
            raise ObjectStoreFailure("OBJECT_PRESIGN_TTL_OUT_OF_BOUNDS")
        return await self._run(
            self._presign_client.generate_presigned_url,
            "get_object",
            Params={"Bucket": bucket, "Key": key},
            ExpiresIn=ttl_s,
        )
