"""Pydantic schemas for /api/v1/profiles endpoints (API_SPECIFICATION.md §4)."""

from __future__ import annotations

import base64
import binascii
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class ConsentItemIn(BaseModel):
    """Single consent grant submitted during profile creation."""

    consent_type: str = Field(min_length=2, max_length=40)
    policy_version: str = Field(min_length=1, max_length=24)
    granted: bool


class CreateProfileRequest(BaseModel):
    """Create a named self-portrait profile gated on 18+ self-attestation and consents."""

    name: str = Field(min_length=2, max_length=80)
    framing_type: Literal["upper_body", "full_body"]
    is_self_portrait_attested: bool
    consents: list[ConsentItemIn] = Field(min_length=1, max_length=10)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Profile name must contain at least 2 non-whitespace characters.")
        return cleaned


class UpdateProfileRequest(BaseModel):
    """Rename a user-owned personal profile."""

    name: str = Field(min_length=2, max_length=80)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Profile name must contain at least 2 non-whitespace characters.")
        return cleaned


class SignedPreviewOut(BaseModel):
    """Short-lived pre-signed GET URL wrapper."""

    url: str
    expires_at: datetime


class ProfileSummaryOut(BaseModel):
    """Serialized personal or built-in sample model profile."""

    id: UUID
    is_sample_model: bool
    name: str
    framing_type: str
    validation_status: str
    active_repr_id: UUID | None = None
    preview_url: SignedPreviewOut | None = None
    rejection_code: str | None = None
    rejection_message: str | None = None
    created_at: datetime


class PageMetaOut(BaseModel):
    """Cursor pagination metadata."""

    next_cursor: str | None = None
    has_more: bool
    limit: int


class ProfileListResponse(BaseModel):
    """Cursor-paginated profile listing response."""

    items: list[ProfileSummaryOut]
    page: PageMetaOut


class UploadUrlRequest(BaseModel):
    """Request a 5-minute quarantine pre-signed S3 PUT ticket."""

    content_type: Literal["image/jpeg", "image/png", "image/webp"]
    byte_size: int = Field(ge=1024, le=15_728_640)
    sha256_base64: str | None = None

    @field_validator("sha256_base64")
    @classmethod
    def validate_sha256_base64(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if len(stripped) > 64:
            raise ValueError("Invalid sha256_base64 length.")
        try:
            decoded = base64.b64decode(stripped, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("sha256_base64 must be valid base64.") from exc
        if len(decoded) != 32:
            raise ValueError("sha256_base64 must decode to exactly 32 bytes.")
        return stripped


class UploadUrlResponse(BaseModel):
    """Quarantine staging upload ticket + SigV4 pre-signed PUT URL."""

    upload_id: UUID
    upload_url: str
    required_headers: dict[str, str]
    expires_at: datetime


class ConfirmUploadRequest(BaseModel):
    """Confirm upload completion for synchronous S3 HeadObject verification."""

    upload_id: UUID


class ConfirmUploadResponse(BaseModel):
    """Confirmation response (202 Accepted) dispatching async validation worker."""

    profile_id: UUID
    validation_status: str
    poll_url: str


class ValidationStatusResponse(BaseModel):
    """Validation gate status & active representation polling response."""

    profile_id: UUID
    validation_status: str
    active_repr_id: UUID | None = None
    rejection_code: str | None = None
    rejection_message: str | None = None


class ProfileDeletionReceiptResponse(BaseModel):
    """T=0 deletion receipt (202 Accepted) for DELETE /api/v1/profiles/{profile_id}."""

    deletion_request_id: UUID
    target_type: str
    status: str
    sla_deadline_at: datetime
