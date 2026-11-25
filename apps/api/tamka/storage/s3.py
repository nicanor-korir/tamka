"""boto3-backed `ObjectStore`. Works with SeaweedFS (path-style) and Cloudflare R2."""

from functools import lru_cache
from typing import TYPE_CHECKING

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from tamka.core.settings import Settings, get_settings
from tamka.storage.base import SIGNED_URL_TTL_S

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


# S-01: botocore's defaults are 60 s to connect, 60 s to read and up to 5 legacy retries, so a
# request touching a dead store could hang for minutes. These fail within ~half a minute; the API
# then answers 503 storage_unavailable (tamka.core.errors). Signing URLs never calls storage.
CONNECT_TIMEOUT_S = 3
READ_TIMEOUT_S = 10
MAX_ATTEMPTS = 2


def client_config() -> Config:
    return Config(
        signature_version="s3v4",
        s3={"addressing_style": "path"},
        connect_timeout=CONNECT_TIMEOUT_S,
        read_timeout=READ_TIMEOUT_S,
        retries={"max_attempts": MAX_ATTEMPTS, "mode": "standard"},
    )


def _client(settings: Settings, endpoint_url: str | None) -> "S3Client":
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=settings.s3_access_key_id,
        aws_secret_access_key=settings.s3_secret_access_key,
        region_name=settings.s3_region,
        config=client_config(),
    )


class S3ObjectStore:
    def __init__(self, client: "S3Client", bucket: str, signer: "S3Client | None" = None) -> None:
        self.client = client
        self.bucket = bucket
        # Signs browser-facing URLs (may use a public endpoint); everything else uses `client`.
        self.signer = signer or client

    @classmethod
    def from_settings(cls, settings: Settings) -> "S3ObjectStore":
        client = _client(settings, settings.s3_endpoint_url)
        public = settings.s3_public_endpoint_url
        signer = _client(settings, public) if public else None
        return cls(client, settings.s3_bucket, signer)

    def put(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str,
        metadata: dict[str, str] | None = None,
        cache_control: str | None = None,
    ) -> None:
        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
            Metadata=metadata or {},
            CacheControl=cache_control or "no-cache",
        )

    def head_metadata(self, key: str) -> dict[str, str] | None:
        try:
            head = self.client.head_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                return None
            raise
        return dict(head.get("Metadata", {}))

    def get(self, key: str) -> bytes | None:
        try:
            obj = self.client.get_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                return None
            raise
        return obj["Body"].read()

    def delete(self, key: str) -> None:
        # S3 (and R2, SeaweedFS) answer 204 for a missing key too, so this is idempotent.
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def presigned_get_url(self, key: str, expires_in: int = SIGNED_URL_TTL_S) -> str:
        return self.signer.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=expires_in
        )


@lru_cache
def get_object_store() -> S3ObjectStore:
    return S3ObjectStore.from_settings(get_settings())
