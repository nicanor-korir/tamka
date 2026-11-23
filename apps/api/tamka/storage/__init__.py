"""Object storage (S3-compatible: SeaweedFS locally, Cloudflare R2 in staging/prod).

Application code only speaks the `ObjectStore` protocol. The bucket is private: learners get
short-lived signed URLs (docs/03-ARCHITECTURE.md → Object storage, docs/05-API.md).
"""

from tamka.storage.base import (
    AUDIO_CONTENT_TYPE,
    AUDIO_EXTENSIONS,
    IMMUTABLE_CACHE_CONTROL,
    SIGNED_URL_TTL_S,
    ObjectStore,
    StoredObject,
    audio_key,
)
from tamka.storage.memory import InMemoryObjectStore
from tamka.storage.s3 import S3ObjectStore, get_object_store

__all__ = [
    "AUDIO_CONTENT_TYPE",
    "AUDIO_EXTENSIONS",
    "IMMUTABLE_CACHE_CONTROL",
    "SIGNED_URL_TTL_S",
    "InMemoryObjectStore",
    "ObjectStore",
    "S3ObjectStore",
    "StoredObject",
    "audio_key",
    "get_object_store",
]
