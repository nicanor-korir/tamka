"""In-memory `ObjectStore` for tests (no network, no moto)."""

from urllib.parse import quote

from tamka.storage.base import SIGNED_URL_TTL_S, StoredObject


class InMemoryObjectStore:
    def __init__(self, bucket: str = "test-bucket") -> None:
        self.bucket = bucket
        self.objects: dict[str, StoredObject] = {}
        self.puts = 0
        self.deletes = 0

    def put(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str,
        metadata: dict[str, str] | None = None,
        cache_control: str | None = None,
    ) -> None:
        self.objects[key] = StoredObject(data, content_type, dict(metadata or {}))
        self.puts += 1

    def head_metadata(self, key: str) -> dict[str, str] | None:
        obj = self.objects.get(key)
        return None if obj is None else dict(obj.metadata)

    def get(self, key: str) -> bytes | None:
        obj = self.objects.get(key)
        return None if obj is None else obj.data

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)
        self.deletes += 1

    def presigned_get_url(self, key: str, expires_in: int = SIGNED_URL_TTL_S) -> str:
        return f"memory://{self.bucket}/{quote(key)}?expires_in={expires_in}"
