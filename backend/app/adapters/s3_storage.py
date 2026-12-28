"""Private S3-compatible ObjectStoragePort implementation via aioboto3."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import aioboto3
import structlog
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import Settings
from app.ports.object_storage import (
    BatchDeleteResult,
    DeleteFailureItem,
    ObjectMetadata,
    ObjectStorageError,
    PresignedUrlResult,
    _normalize_object_key,
    assert_user_owns_key,
)

logger = structlog.get_logger(__name__)

MAX_PRESIGN_TTL_SECONDS = 900
MIN_PRESIGN_TTL_SECONDS = 60
S3_DELETE_BATCH_LIMIT = 1000


class S3StorageAdapter:
    """Async S3-compatible private object storage adapter supporting AWS S3 & LocalStack."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._bucket = settings.s3_bucket_name
        self._region = settings.s3_region
        self._session = aioboto3.Session()
        self._boto_config = BotoConfig(
            signature_version="s3v4",
            s3={"addressing_style": "path" if settings.s3_use_path_style else "virtual"},
            connect_timeout=3,
            read_timeout=10,
            retries={"max_attempts": 2, "mode": "standard"},
        )

    @asynccontextmanager
    async def _client(self) -> AsyncIterator[Any]:
        kwargs: dict[str, Any] = {
            "region_name": self._region,
            "config": self._boto_config,
        }
        if self._settings.s3_endpoint_url:
            kwargs["endpoint_url"] = self._settings.s3_endpoint_url
        if self._settings.s3_access_key_id and self._settings.s3_secret_access_key:
            kwargs["aws_access_key_id"] = self._settings.s3_access_key_id
            kwargs["aws_secret_access_key"] = self._settings.s3_secret_access_key

        async with self._session.client("s3", **kwargs) as client:
            yield client

    @staticmethod
    def _validate_ttl(expires_seconds: int) -> int:
        if expires_seconds < 1 or expires_seconds > MAX_PRESIGN_TTL_SECONDS:
            raise ObjectStorageError(
                code="INVALID_PRESIGN_TTL",
                message=(
                    f"Signed URL lifetime must be between 1 and {MAX_PRESIGN_TTL_SECONDS} seconds."
                ),
                retryable=False,
            )
        return expires_seconds

    @staticmethod
    def _client_error_code(exc: ClientError) -> str:
        return str(exc.response.get("Error", {}).get("Code", "Unknown"))

    def _encryption_kwargs(self) -> dict[str, Any]:
        """Build optional S3 SSE/KMS parameters from environment configuration."""
        if self._settings.s3_sse_mode == "AES256":
            return {"ServerSideEncryption": "AES256"}
        if self._settings.s3_sse_mode == "aws:kms":
            kwargs: dict[str, Any] = {"ServerSideEncryption": "aws:kms"}
            if self._settings.s3_kms_key_id:
                kwargs["SSEKMSKeyId"] = self._settings.s3_kms_key_id
            return kwargs
        return {}

    async def ensure_bucket_exists(self) -> None:
        """Verify/create private bucket with public-access block and lifecycle rules."""
        try:
            async with self._client() as client:
                try:
                    await client.head_bucket(Bucket=self._bucket)
                except ClientError as exc:
                    code = self._client_error_code(exc)
                    if code not in ("404", "NoSuchBucket", "NotFound"):
                        raise
                    create_kwargs: dict[str, Any] = {"Bucket": self._bucket}
                    if self._region != "us-east-1":
                        create_kwargs["CreateBucketConfiguration"] = {
                            "LocationConstraint": self._region
                        }
                    await client.create_bucket(**create_kwargs)

                try:
                    await client.put_public_access_block(
                        Bucket=self._bucket,
                        PublicAccessBlockConfiguration={
                            "BlockPublicAcls": True,
                            "IgnorePublicAcls": True,
                            "BlockPublicPolicy": True,
                            "RestrictPublicBuckets": True,
                        },
                    )
                except ClientError as exc:
                    logger.warning(
                        "s3_public_access_block_skipped",
                        error_code=self._client_error_code(exc),
                    )

                try:
                    await client.put_bucket_lifecycle_configuration(
                        Bucket=self._bucket,
                        LifecycleConfiguration={
                            "Rules": [
                                {
                                    "ID": "staging-24h-cleanup",
                                    "Filter": {"Prefix": "staging/"},
                                    "Status": "Enabled",
                                    "Expiration": {"Days": 1},
                                    "AbortIncompleteMultipartUpload": {
                                        "DaysAfterInitiation": 1
                                    },
                                },
                                {
                                    "ID": "unsaved-previews-7d-expiry",
                                    "Filter": {"Prefix": "previews/unsaved/"},
                                    "Status": "Enabled",
                                    "Expiration": {
                                        "Days": self._settings.unsaved_preview_ttl_days
                                    },
                                },
                                {
                                    "ID": "noncurrent-versions-24h-expiry",
                                    "Filter": {"Prefix": ""},
                                    "Status": "Enabled",
                                    "NoncurrentVersionExpiration": {"NoncurrentDays": 1},
                                },
                            ]
                        },
                    )
                except ClientError as exc:
                    logger.warning(
                        "s3_lifecycle_rule_skipped",
                        error_code=self._client_error_code(exc),
                    )

                if self._settings.s3_sse_mode in ("AES256", "aws:kms"):
                    sse_rule: dict[str, Any] = {
                        "ApplyServerSideEncryptionByDefault": {
                            "SSEAlgorithm": self._settings.s3_sse_mode,
                        },
                        "BucketKeyEnabled": self._settings.s3_sse_mode == "aws:kms",
                    }
                    if self._settings.s3_sse_mode == "aws:kms" and self._settings.s3_kms_key_id:
                        sse_rule["ApplyServerSideEncryptionByDefault"][
                            "KMSMasterKeyID"
                        ] = self._settings.s3_kms_key_id
                    try:
                        await client.put_bucket_encryption(
                            Bucket=self._bucket,
                            ServerSideEncryptionConfiguration={"Rules": [sse_rule]},
                        )
                    except ClientError as exc:
                        logger.warning(
                            "s3_bucket_encryption_skipped",
                            error_code=self._client_error_code(exc),
                        )

                try:
                    cors_origins = list(dict.fromkeys(self._settings.cors_origins)) or [
                        "http://localhost:5173",
                        "http://127.0.0.1:5173",
                    ]
                    await client.put_bucket_cors(
                        Bucket=self._bucket,
                        CORSConfiguration={
                            "CORSRules": [
                                {
                                    "AllowedHeaders": ["*"],
                                    "AllowedMethods": ["GET", "PUT", "HEAD"],
                                    "AllowedOrigins": cors_origins[:100],
                                    "ExposeHeaders": ["ETag", "x-amz-checksum-sha256"],
                                    "MaxAgeSeconds": 3600,
                                }
                            ]
                        },
                    )
                except ClientError as exc:
                    logger.warning(
                        "s3_cors_rule_skipped",
                        error_code=self._client_error_code(exc),
                    )
        except (ClientError, BotoCoreError, OSError) as exc:
            logger.error("s3_ensure_bucket_failed", error_type=type(exc).__name__)
            raise ObjectStorageError(
                code="STORAGE_UNAVAILABLE",
                message="Object storage initialization failed.",
                retryable=True,
            ) from exc

    async def create_presigned_put(
        self,
        object_key: str,
        *,
        owner_user_id: UUID,
        content_type: str,
        content_length: int,
        sha256_base64: str | None = None,
        expires_seconds: int = 300,
    ) -> PresignedUrlResult:
        """Issue short-lived private pre-signed PUT URL bound to key, MIME, and byte size."""
        assert_user_owns_key(object_key, owner_user_id)
        ttl = self._validate_ttl(expires_seconds)
        if content_length <= 0:
            raise ObjectStorageError(
                code="INVALID_OBJECT_SIZE",
                message="content_length must be positive.",
                retryable=False,
            )

        params: dict[str, Any] = {
            "Bucket": self._bucket,
            "Key": object_key,
            "ContentType": content_type,
            "ContentLength": content_length,
            **self._encryption_kwargs(),
        }
        required_headers: dict[str, str] = {
            "Content-Type": content_type,
            "Content-Length": str(content_length),
        }
        if self._settings.s3_sse_mode != "none":
            required_headers["x-amz-server-side-encryption"] = self._settings.s3_sse_mode
            if self._settings.s3_sse_mode == "aws:kms" and self._settings.s3_kms_key_id:
                required_headers["x-amz-server-side-encryption-aws-kms-key-id"] = (
                    self._settings.s3_kms_key_id
                )
        if sha256_base64:
            params["ChecksumSHA256"] = sha256_base64
            required_headers["x-amz-checksum-sha256"] = sha256_base64

        try:
            async with self._client() as client:
                url = await client.generate_presigned_url(
                    "put_object",
                    Params=params,
                    ExpiresIn=ttl,
                    HttpMethod="PUT",
                )
        except (ClientError, BotoCoreError, OSError) as exc:
            logger.error("s3_presign_put_failed", error_type=type(exc).__name__)
            raise ObjectStorageError(
                code="STORAGE_UNAVAILABLE",
                message="Could not generate upload URL.",
                retryable=True,
            ) from exc

        return PresignedUrlResult(
            url=url,
            method="PUT",
            object_key=object_key,
            expires_at=datetime.now(UTC) + timedelta(seconds=ttl),
            required_headers=required_headers,
        )

    async def create_presigned_get(
        self,
        object_key: str,
        *,
        owner_user_id: UUID,
        expires_seconds: int = 300,
        response_cache_control: str = "private, no-store, max-age=0",
        response_content_disposition: str | None = None,
    ) -> PresignedUrlResult:
        """Issue short-lived private pre-signed GET URL with private no-store cache headers."""
        assert_user_owns_key(object_key, owner_user_id)
        ttl = self._validate_ttl(expires_seconds)
        params: dict[str, Any] = {
            "Bucket": self._bucket,
            "Key": object_key,
            "ResponseCacheControl": response_cache_control,
        }
        if response_content_disposition:
            params["ResponseContentDisposition"] = response_content_disposition
        try:
            async with self._client() as client:
                url = await client.generate_presigned_url(
                    "get_object",
                    Params=params,
                    ExpiresIn=ttl,
                    HttpMethod="GET",
                )
        except (ClientError, BotoCoreError, OSError) as exc:
            logger.error("s3_presign_get_failed", error_type=type(exc).__name__)
            raise ObjectStorageError(
                code="STORAGE_UNAVAILABLE",
                message="Could not generate download URL.",
                retryable=True,
            ) from exc

        return PresignedUrlResult(
            url=url,
            method="GET",
            object_key=object_key,
            expires_at=datetime.now(UTC) + timedelta(seconds=ttl),
            required_headers={},
        )

    async def head_object(
        self,
        object_key: str,
        *,
        owner_user_id: UUID | None = None,
    ) -> ObjectMetadata:
        """Fetch authoritative byte size, content type, and checksum via S3 HeadObject."""
        clean_key = _normalize_object_key(object_key)
        if owner_user_id is not None:
            assert_user_owns_key(clean_key, owner_user_id)

        try:
            async with self._client() as client:
                resp = await client.head_object(
                    Bucket=self._bucket,
                    Key=clean_key,
                    ChecksumMode="ENABLED",
                )
        except ClientError as exc:
            if self._client_error_code(exc) in ("404", "NoSuchKey", "NotFound"):
                raise ObjectStorageError(
                    code="OBJECT_NOT_FOUND",
                    message="Object does not exist in storage.",
                    retryable=False,
                ) from exc
            logger.error("s3_head_object_failed", error_type=type(exc).__name__)
            raise ObjectStorageError(
                code="STORAGE_UNAVAILABLE",
                message="Object metadata lookup failed.",
                retryable=True,
            ) from exc
        except (BotoCoreError, OSError) as exc:
            logger.error("s3_head_object_failed", error_type=type(exc).__name__)
            raise ObjectStorageError(
                code="STORAGE_UNAVAILABLE",
                message="Object metadata lookup failed.",
                retryable=True,
            ) from exc

        etag_raw = resp.get("ETag")
        return ObjectMetadata(
            object_key=clean_key,
            content_length=int(resp.get("ContentLength", 0)),
            content_type=str(resp.get("ContentType", "application/octet-stream")),
            etag=etag_raw.strip('"') if isinstance(etag_raw, str) else None,
            sha256_base64=resp.get("ChecksumSHA256"),
        )

    async def copy_object(
        self,
        source_key: str,
        destination_key: str,
        *,
        owner_user_id: UUID,
    ) -> ObjectMetadata:
        """Promote user-owned object (e.g., previews/unsaved/ -> saved/) via S3 CopyObject."""
        assert_user_owns_key(source_key, owner_user_id)
        assert_user_owns_key(destination_key, owner_user_id)

        try:
            async with self._client() as client:
                await client.copy_object(
                    Bucket=self._bucket,
                    Key=destination_key,
                    CopySource={"Bucket": self._bucket, "Key": source_key},
                    MetadataDirective="COPY",
                    **self._encryption_kwargs(),
                )
        except ClientError as exc:
            if self._client_error_code(exc) in ("404", "NoSuchKey", "NoSuchBucket"):
                raise ObjectStorageError(
                    code="OBJECT_NOT_FOUND",
                    message="Source object not found for copy.",
                    retryable=False,
                ) from exc
            logger.error("s3_copy_object_failed", error_type=type(exc).__name__)
            raise ObjectStorageError(
                code="STORAGE_UNAVAILABLE",
                message="Object copy failed.",
                retryable=True,
            ) from exc
        except (BotoCoreError, OSError) as exc:
            logger.error("s3_copy_object_failed", error_type=type(exc).__name__)
            raise ObjectStorageError(
                code="STORAGE_UNAVAILABLE",
                message="Object copy failed.",
                retryable=True,
            ) from exc

        return await self.head_object(destination_key, owner_user_id=owner_user_id)

    async def put_object_bytes(
        self,
        object_key: str,
        data: bytes,
        *,
        content_type: str,
        owner_user_id: UUID | None = None,
    ) -> ObjectMetadata:
        """Upload sanitized object bytes directly from trusted backend services/workers."""
        clean_key = _normalize_object_key(object_key)
        if owner_user_id is not None:
            assert_user_owns_key(clean_key, owner_user_id)

        try:
            async with self._client() as client:
                resp = await client.put_object(
                    Bucket=self._bucket,
                    Key=clean_key,
                    Body=data,
                    ContentType=content_type,
                    CacheControl="private, no-store, max-age=0",
                    **self._encryption_kwargs(),
                )
        except (ClientError, BotoCoreError, OSError) as exc:
            logger.error("s3_put_object_failed", error_type=type(exc).__name__)
            raise ObjectStorageError(
                code="STORAGE_UNAVAILABLE",
                message="Failed to write object to storage.",
                retryable=True,
            ) from exc

        etag_raw = resp.get("ETag")
        return ObjectMetadata(
            object_key=clean_key,
            content_length=len(data),
            content_type=content_type,
            etag=etag_raw.strip('"') if isinstance(etag_raw, str) else None,
            sha256_base64=resp.get("ChecksumSHA256"),
        )

    async def get_object_bytes(
        self,
        object_key: str,
        *,
        owner_user_id: UUID | None = None,
    ) -> bytes:
        """Download object bytes directly for trusted server/worker processing."""
        clean_key = _normalize_object_key(object_key)
        if owner_user_id is not None:
            assert_user_owns_key(clean_key, owner_user_id)

        try:
            async with self._client() as client:
                resp = await client.get_object(Bucket=self._bucket, Key=clean_key)
                async with resp["Body"] as stream:
                    return bytes(await stream.read())
        except ClientError as exc:
            if self._client_error_code(exc) in ("404", "NoSuchKey"):
                raise ObjectStorageError(
                    code="OBJECT_NOT_FOUND",
                    message="Object does not exist in storage.",
                    retryable=False,
                ) from exc
            logger.error("s3_get_object_failed", error_type=type(exc).__name__)
            raise ObjectStorageError(
                code="STORAGE_UNAVAILABLE",
                message="Object download failed.",
                retryable=True,
            ) from exc
        except (BotoCoreError, OSError) as exc:
            logger.error("s3_get_object_failed", error_type=type(exc).__name__)
            raise ObjectStorageError(
                code="STORAGE_UNAVAILABLE",
                message="Object download failed.",
                retryable=True,
            ) from exc

    async def delete_objects(self, object_keys: list[str]) -> BatchDeleteResult:
        """Batch-delete objects (chunks of 1000), returning partial errors explicitly."""
        unique_keys = list(dict.fromkeys(_normalize_object_key(k) for k in object_keys if k))
        if not unique_keys:
            return BatchDeleteResult(deleted_keys=[], failed_items=[])

        deleted_keys: list[str] = []
        failed_items: list[DeleteFailureItem] = []

        try:
            async with self._client() as client:
                for start in range(0, len(unique_keys), S3_DELETE_BATCH_LIMIT):
                    chunk = unique_keys[start : start + S3_DELETE_BATCH_LIMIT]
                    try:
                        resp = await client.delete_objects(
                            Bucket=self._bucket,
                            Delete={"Objects": [{"Key": k} for k in chunk], "Quiet": False},
                        )
                        chunk_errors = resp.get("Errors", []) or []
                        error_by_key = {str(item.get("Key")): item for item in chunk_errors}

                        for item in chunk_errors:
                            failed_items.append(
                                DeleteFailureItem(
                                    object_key=str(item.get("Key", "")),
                                    error_code=str(item.get("Code", "DeleteError")),
                                    message=str(item.get("Message", "Delete failed")),
                                )
                            )
                        for k in chunk:
                            if k not in error_by_key:
                                deleted_keys.append(k)
                    except (ClientError, BotoCoreError, OSError) as exc:
                        logger.error(
                            "s3_batch_delete_chunk_failed",
                            error_type=type(exc).__name__,
                            chunk_size=len(chunk),
                        )
                        for k in chunk:
                            failed_items.append(
                                DeleteFailureItem(
                                    object_key=k,
                                    error_code=type(exc).__name__,
                                    message="Batch delete transport/client error.",
                                )
                            )
        except (ClientError, BotoCoreError, OSError) as exc:
            logger.error("s3_client_unavailable_for_delete", error_type=type(exc).__name__)
            for k in unique_keys:
                if k not in deleted_keys and all(f.object_key != k for f in failed_items):
                    failed_items.append(
                        DeleteFailureItem(
                            object_key=k,
                            error_code=type(exc).__name__,
                            message="Storage client unavailable.",
                        )
                    )

        return BatchDeleteResult(deleted_keys=deleted_keys, failed_items=failed_items)
