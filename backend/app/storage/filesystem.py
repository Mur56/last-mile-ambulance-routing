"""Bounded local adapter for tests and the lite profile."""

from __future__ import annotations

import asyncio
import hashlib
import os
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from .contracts import (
    ObjectMetadata,
    ObjectStoreFailure,
    OrdinaryDataClass,
    validate_data_class,
    validate_opaque_key,
    validate_sha256,
)

T = TypeVar("T")


class FilesystemObjectStore:
    backend_name = "FILESYSTEM_ORDINARY_V1"

    def __init__(
        self,
        root: Path,
        *,
        allowed_buckets: frozenset[str],
        max_concurrency: int,
        max_object_bytes: int,
    ) -> None:
        self._root = root.resolve()
        self._allowed_buckets = allowed_buckets
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._max_object_bytes = max_object_bytes

    async def _run(self, function: Callable[..., T], *args: object) -> T:
        async with self._semaphore:
            return await asyncio.to_thread(function, *args)

    def _path(self, bucket: str, key: str) -> Path:
        if bucket not in self._allowed_buckets:
            raise ObjectStoreFailure("OBJECT_BUCKET_OUTSIDE_ORDINARY_ALLOWLIST")
        validate_opaque_key(key)
        bucket_root = (self._root / bucket).resolve()
        path = (bucket_root / key).resolve()
        if bucket_root not in path.parents:
            raise ObjectStoreFailure("OBJECT_PATH_OUTSIDE_BOUNDED_ROOT")
        return path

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
        path = self._path(bucket, key)
        validate_sha256(expected_sha256)
        validate_data_class(data_class)
        if len(content) > self._max_object_bytes:
            raise ObjectStoreFailure("OBJECT_SIZE_LIMIT_EXCEEDED")
        if hashlib.sha256(content).hexdigest() != expected_sha256:
            raise ObjectStoreFailure("OBJECT_INPUT_HASH_MISMATCH")
        metadata = await self._run(
            self._put_sync,
            path,
            bucket,
            key,
            content,
            expected_sha256,
            mime_type,
            data_class,
        )
        return metadata

    def _put_sync(
        self,
        path: Path,
        bucket: str,
        key: str,
        content: bytes,
        expected_sha256: str,
        mime_type: str,
        data_class: OrdinaryDataClass,
    ) -> ObjectMetadata:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        except FileExistsError as exc:
            raise ObjectStoreFailure("OBJECT_KEY_CONFLICT") from exc
        except OSError as exc:
            self._cleanup_failed_write(path, "OBJECT_WRITE_FAILED")
            raise ObjectStoreFailure("OBJECT_WRITE_FAILED") from exc

        try:
            verified = path.read_bytes()
            if len(verified) != len(content):
                raise ObjectStoreFailure("OBJECT_POST_WRITE_SIZE_MISMATCH")
            if hashlib.sha256(verified).hexdigest() != expected_sha256:
                raise ObjectStoreFailure("OBJECT_POST_WRITE_HASH_MISMATCH")
        except ObjectStoreFailure:
            self._cleanup_failed_write(path, "OBJECT_POST_WRITE_VERIFICATION_FAILED")
            raise
        except OSError as exc:
            self._cleanup_failed_write(path, "OBJECT_POST_WRITE_READ_FAILED")
            raise ObjectStoreFailure("OBJECT_POST_WRITE_READ_FAILED") from exc

        return ObjectMetadata(
            bucket=bucket,
            key=key,
            byte_count=len(content),
            sha256=expected_sha256,
            mime_type=mime_type,
            etag=f"sha256:{expected_sha256}",
            backend=self.backend_name,
            provenance={
                "adapter": "bounded-filesystem-v1",
                "verification": "EXCLUSIVE_CREATE_AND_FULL_SHA256",
                "immutability": "EXCLUSIVE_CREATE",
                "data_class": data_class,
            },
        )

    @staticmethod
    def _cleanup_failed_write(path: Path, original_code: str) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            raise ObjectStoreFailure(
                f"OBJECT_FAILED_WRITE_CLEANUP_FAILED:{original_code}"
            ) from exc

    async def head(self, *, bucket: str, key: str) -> ObjectMetadata | None:
        path = self._path(bucket, key)
        return await self._run(self._head_sync, path, bucket, key)

    def _head_sync(self, path: Path, bucket: str, key: str) -> ObjectMetadata | None:
        if not path.is_file():
            return None
        try:
            with path.open("rb") as stream:
                content = stream.read(self._max_object_bytes + 1)
        except OSError as exc:
            raise ObjectStoreFailure("OBJECT_READ_FAILED") from exc
        if len(content) > self._max_object_bytes:
            raise ObjectStoreFailure("OBJECT_SIZE_LIMIT_EXCEEDED")
        digest = hashlib.sha256(content).hexdigest()
        return ObjectMetadata(
            bucket=bucket,
            key=key,
            byte_count=len(content),
            sha256=digest,
            mime_type="application/octet-stream",
            etag=f"sha256:{digest}",
            backend=self.backend_name,
            provenance={
                "adapter": "bounded-filesystem-v1",
                "verification": "HEAD_REHASHED_FULL_OBJECT",
            },
        )

    async def read(self, *, bucket: str, key: str) -> bytes:
        path = self._path(bucket, key)
        return await self._run(self._read_sync, path, self._max_object_bytes)

    @staticmethod
    def _read_sync(path: Path, max_bytes: int) -> bytes:
        try:
            with path.open("rb") as stream:
                content = stream.read(max_bytes + 1)
        except FileNotFoundError as exc:
            raise ObjectStoreFailure("OBJECT_NOT_FOUND") from exc
        except OSError as exc:
            raise ObjectStoreFailure("OBJECT_READ_FAILED") from exc
        if len(content) > max_bytes:
            raise ObjectStoreFailure("OBJECT_SIZE_LIMIT_EXCEEDED")
        return content

    async def read_range(self, *, bucket: str, key: str, start: int, end: int) -> bytes:
        if start < 0 or end < start:
            raise ObjectStoreFailure("OBJECT_RANGE_INVALID")
        content = await self.read(bucket=bucket, key=key)
        return content[start : end + 1]

    async def delete(self, *, bucket: str, key: str) -> None:
        path = self._path(bucket, key)
        await self._run(self._delete_sync, path)

    @staticmethod
    def _delete_sync(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            raise ObjectStoreFailure("OBJECT_DELETE_FAILED") from exc

    async def presign_get(self, *, bucket: str, key: str, ttl_s: int) -> str:
        self._path(bucket, key)
        raise ObjectStoreFailure("OBJECT_PRESIGN_UNSUPPORTED_FOR_FILESYSTEM")
