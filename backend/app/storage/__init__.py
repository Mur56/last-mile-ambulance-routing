"""Ordinary, participant-free object-storage boundary."""

from .contracts import (
    ObjectMetadata,
    ObjectStoreFailure,
    ObjectStorePort,
    new_opaque_object_key,
)
from .factory import build_ordinary_object_store

__all__ = [
    "ObjectMetadata",
    "ObjectStoreFailure",
    "ObjectStorePort",
    "build_ordinary_object_store",
    "new_opaque_object_key",
]
