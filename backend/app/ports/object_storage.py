"""Private object storage port, DTOs, and tenant-isolated key helpers."""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable
from uuid import UUID

_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_ALLOWED_SINGLE_OWNER_PREFIXES = frozenset({"staging", "profiles", "garments", "saved"})


class ObjectStorageError(Exception):
    """Explicit domain error raised when object storage operations fail."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


@dataclass(frozen=True, slots=True)
class PresignedUrlResult:
    """Short-lived pre-signed PUT or GET URL plus client-required headers."""

    url: str
    method: Literal["PUT", "GET"]
    object_key: str
    expires_at: datetime
    required_headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ObjectMetadata:
    """Authoritative HeadObject / PutObject metadata returned by object storage."""

    object_key: str
    content_length: int
    content_type: str
    etag: str | None = None
    sha256_base64: str | None = None


@dataclass(frozen=True, slots=True)
class DeleteFailureItem:
    """Single key deletion error reported by S3 DeleteObjects."""

    object_key: str
    error_code: str
    message: str


@dataclass(frozen=True, slots=True)
class BatchDeleteResult:
    """Explicit batch deletion accounting (partial failures never hidden)."""

    deleted_keys: list[str]
    failed_items: list[DeleteFailureItem]

    @property
    def all_succeeded(self) -> bool:
        return len(self.failed_items) == 0


def _validate_segment(segment: str, *, field_name: str = "segment") -> str:
    if not segment or segment in (".", "..") or not _SAFE_SEGMENT_RE.fullmatch(segment):
        raise ObjectStorageError(
            code="INVALID_OBJECT_KEY",
            message=f"Unsafe {field_name} for storage object key.",
            retryable=False,
        )
    return segment


def _normalize_object_key(object_key: str) -> str:
    if not object_key or "\\" in object_key or object_key.startswith("/") or "\x00" in object_key:
        raise ObjectStorageError(
            code="INVALID_OBJECT_KEY",
            message="Invalid object key format.",
            retryable=False,
        )
    normalized = posixpath.normpath(object_key)
    if normalized != object_key or ".." in normalized.split("/"):
        raise ObjectStorageError(
            code="INVALID_OBJECT_KEY",
            message="Path traversal or unnormalized key rejected.",
            retryable=False,
        )
    return object_key


def staging_upload_key(user_id: UUID, upload_id: UUID) -> str:
    return f"staging/{user_id}/{upload_id}"


def profile_original_key(user_id: UUID, profile_id: UUID, ext: str = "webp") -> str:
    safe_ext = _validate_segment(ext.lstrip("."), field_name="ext")
    return f"profiles/{user_id}/{profile_id}/original.{safe_ext}"


def profile_repr_key(
    user_id: UUID, profile_id: UUID, repr_version: int, asset_name: str
) -> str:
    if repr_version < 1:
        raise ObjectStorageError(
            code="INVALID_OBJECT_KEY",
            message="repr_version must be >= 1.",
            retryable=False,
        )
    safe_name = _validate_segment(asset_name, field_name="asset_name")
    return f"profiles/{user_id}/{profile_id}/repr/{repr_version}/{safe_name}"


def garment_asset_key(user_id: UUID, garment_id: UUID, asset_name: str) -> str:
    safe_name = _validate_segment(asset_name, field_name="asset_name")
    return f"garments/{user_id}/{garment_id}/{safe_name}"


def unsaved_preview_key(user_id: UUID, job_id: UUID, ext: str = "webp") -> str:
    safe_ext = _validate_segment(ext.lstrip("."), field_name="ext")
    return f"previews/unsaved/{user_id}/{job_id}.{safe_ext}"


def saved_outfit_key(
    user_id: UUID, outfit_id: UUID, asset_id: UUID, ext: str = "webp"
) -> str:
    safe_ext = _validate_segment(ext.lstrip("."), field_name="ext")
    return f"saved/{user_id}/{outfit_id}/{asset_id}.{safe_ext}"


def assert_user_owns_key(object_key: str, owner_user_id: UUID) -> None:
    """Enforce strict per-user prefix ownership across all FitMirror object key topologies."""
    clean_key = _normalize_object_key(object_key)
    parts = clean_key.split("/")
    owner_str = str(owner_user_id)

    if len(parts) >= 3 and parts[0] in _ALLOWED_SINGLE_OWNER_PREFIXES:
        if parts[1] == owner_str:
            return
    elif len(parts) >= 4 and parts[0] == "previews" and parts[1] == "unsaved":
        if parts[2] == owner_str:
            return

    raise ObjectStorageError(
        code="OWNERSHIP_VIOLATION",
        message="Access to object key outside user ownership prefix denied.",
        retryable=False,
    )


@runtime_checkable
class ObjectStoragePort(Protocol):
    """Port isolating FitMirror application services from S3 SDK implementations."""

    async def ensure_bucket_exists(self) -> None: ...

    async def create_presigned_put(
        self,
        object_key: str,
        *,
        owner_user_id: UUID,
        content_type: str,
        content_length: int,
        sha256_base64: str | None = None,
        expires_seconds: int = 300,
    ) -> PresignedUrlResult: ...

    async def create_presigned_get(
        self,
        object_key: str,
        *,
        owner_user_id: UUID,
        expires_seconds: int = 300,
        response_cache_control: str = "private, no-store, max-age=0",
        response_content_disposition: str | None = None,
    ) -> PresignedUrlResult: ...

    async def head_object(
        self,
        object_key: str,
        *,
        owner_user_id: UUID | None = None,
    ) -> ObjectMetadata: ...

    async def copy_object(
        self,
        source_key: str,
        destination_key: str,
        *,
        owner_user_id: UUID,
    ) -> ObjectMetadata: ...

    async def put_object_bytes(
        self,
        object_key: str,
        data: bytes,
        *,
        content_type: str,
        owner_user_id: UUID | None = None,
    ) -> ObjectMetadata: ...

    async def get_object_bytes(
        self,
        object_key: str,
        *,
        owner_user_id: UUID | None = None,
    ) -> bytes: ...

    async def delete_objects(self, object_keys: list[str]) -> BatchDeleteResult: ...
