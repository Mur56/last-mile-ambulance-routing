"""Construct the configured ordinary object-store adapter."""

from __future__ import annotations

from backend.app.settings import Settings

from .contracts import ObjectStoreFailure, ObjectStorePort
from .filesystem import FilesystemObjectStore
from .s3 import S3ObjectStore


def build_ordinary_object_store(settings: Settings) -> ObjectStorePort:
    allowed_buckets = frozenset(
        {
            settings.object_store_operational_audio_bucket,
            settings.object_store_artifact_bucket,
        }
    )
    if settings.object_store_backend == "filesystem":
        return FilesystemObjectStore(
            settings.resolved_object_store_filesystem_root(),
            allowed_buckets=allowed_buckets,
            max_concurrency=settings.object_store_max_concurrency,
            max_object_bytes=settings.max_audio_bytes,
        )
    credentials = settings.read_ordinary_s3_credentials()
    if credentials is None:
        raise ObjectStoreFailure("ORDINARY_OBJECT_STORE_CREDENTIAL_FILES_UNREADABLE")
    access_key, secret_key = credentials
    return S3ObjectStore(
        endpoint_url=settings.object_store_ordinary_internal_endpoint,
        public_endpoint_url=settings.object_store_ordinary_public_endpoint,
        region=settings.object_store_region,
        access_key=access_key.get_secret_value(),
        secret_key=secret_key.get_secret_value(),
        allowed_buckets=allowed_buckets,
        max_concurrency=settings.object_store_max_concurrency,
        max_object_bytes=settings.max_audio_bytes,
        connect_timeout_s=settings.object_store_connect_timeout_s,
        read_timeout_s=settings.object_store_read_timeout_s,
        path_style=settings.object_store_path_style,
        presign_max_ttl_s=settings.object_store_presign_max_ttl_s,
    )
