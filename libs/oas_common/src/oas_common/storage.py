"""Object storage over the S3 API with boto3.

An endpoint override makes the same code work against Amazon S3, SeaweedFS and moto. boto3 is
synchronous, so calls run in a worker thread.
"""

import asyncio
from dataclasses import dataclass
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from pydantic import BaseModel, ConfigDict, SecretStr


class StorageSettings(BaseModel):
    """Embedded in a service's Settings as `storage` (env: OAS_STORAGE__*)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # None means Amazon S3's regional endpoint. Set it for SeaweedFS or moto.
    endpoint_url: str | None = None
    region: str = "ap-south-1"
    # None means boto3's default credential chain (an IAM task role on AWS).
    access_key_id: SecretStr | None = None
    secret_access_key: SecretStr | None = None
    # SeaweedFS and other S3-compatible stores need path-style addressing.
    force_path_style: bool = False
    media_bucket: str = "oas-media"
    bundle_bucket: str = "oas-bundles"


class ObjectNotFound(Exception):
    pass


@dataclass(frozen=True, slots=True)
class StoredObject:
    body: bytes
    content_type: str


class ObjectStore:
    def __init__(self, settings: StorageSettings) -> None:
        self.settings = settings
        kwargs: dict[str, Any] = {
            "region_name": settings.region,
            "config": Config(
                s3={"addressing_style": "path" if settings.force_path_style else "auto"},
                retries={"max_attempts": 3, "mode": "standard"},
                connect_timeout=5,
                read_timeout=30,
            ),
        }
        if settings.endpoint_url:
            kwargs["endpoint_url"] = settings.endpoint_url
        if settings.access_key_id and settings.secret_access_key:
            kwargs["aws_access_key_id"] = settings.access_key_id.get_secret_value()
            kwargs["aws_secret_access_key"] = settings.secret_access_key.get_secret_value()
        self._client = boto3.client("s3", **kwargs)

    def _put(self, bucket: str, key: str, body: bytes, content_type: str, cache: str) -> None:
        self._client.put_object(
            Bucket=bucket, Key=key, Body=body, ContentType=content_type, CacheControl=cache
        )

    def _get(self, bucket: str, key: str) -> StoredObject:
        try:
            response = self._client.get_object(Bucket=bucket, Key=key)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
                raise ObjectNotFound(key) from exc
            raise
        return StoredObject(
            body=response["Body"].read(),
            content_type=str(response.get("ContentType") or "application/octet-stream"),
        )

    def _delete(self, bucket: str, key: str) -> None:
        self._client.delete_object(Bucket=bucket, Key=key)

    def _ensure_bucket(self, bucket: str) -> None:
        try:
            self._client.head_bucket(Bucket=bucket)
        except ClientError:
            self._client.create_bucket(
                Bucket=bucket,
                CreateBucketConfiguration={"LocationConstraint": self.settings.region},
            )

    async def put(
        self,
        bucket: str,
        key: str,
        body: bytes,
        *,
        content_type: str,
        cache_control: str = "private, no-store",
    ) -> None:
        await asyncio.to_thread(self._put, bucket, key, body, content_type, cache_control)

    async def get(self, bucket: str, key: str) -> StoredObject:
        return await asyncio.to_thread(self._get, bucket, key)

    async def delete(self, bucket: str, key: str) -> None:
        await asyncio.to_thread(self._delete, bucket, key)

    async def ensure_bucket(self, bucket: str) -> None:
        """Create the bucket if it is missing (dev and self-hosted; on AWS OpenTofu owns it)."""
        await asyncio.to_thread(self._ensure_bucket, bucket)
