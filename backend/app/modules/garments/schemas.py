"""Pydantic request and response schemas for /api/v1/garments endpoints."""

from __future__ import annotations

import base64
import binascii
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.profiles.schemas import PageMetaOut

GarmentCategory = Literal["upper_body", "lower_body", "outerwear", "other"]
GarmentScope = Literal["all", "catalog", "mine"]
GarmentSort = Literal["newest", "name_asc", "price_asc", "price_desc"]
GarmentUploadMimeType = Literal["image/jpeg", "image/png", "image/webp"]


def _validate_sha256_base64(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    try:
        decoded = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("sha256_base64 must be a valid base64-encoded SHA-256 digest.") from exc
    if len(decoded) != 32:
        raise ValueError("sha256_base64 must decode to exactly 32 bytes.")
    return cleaned


class SignedGarmentAssetOut(BaseModel):
    """Short-lived signed GET URL for a user-owned garment storage asset."""

    role: str
    url: str
    expires_at: datetime


class GarmentSummaryOut(BaseModel):
    """Serialized catalog or user-owned garment returned across list/detail APIs."""

    id: UUID
    is_system_catalog: bool
    owner_user_id: UUID | None = None
    name: str
    category: GarmentCategory
    subcategory: str
    is_tryon_supported: bool
    extraction_status: str
    color: str | None = None
    color_hex: str | None = None
    pattern: str | None = None
    sleeve_type: str | None = None
    style_type: str | None = None
    fit_type: str | None = None
    brand: str | None = None
    price_inr: Decimal | None = None
    import_source: str
    source_url: str | None = None
    garment_version: int
    predicted_attrs: dict[str, Any] = Field(default_factory=dict)
    rejection_reason: str | None = None
    user_confirmed_at: datetime | None = None
    image_url: SignedGarmentAssetOut | None = None
    assets: list[SignedGarmentAssetOut] = Field(default_factory=list)
    in_wardrobe: bool = False
    created_at: datetime
    updated_at: datetime


class GarmentListResponse(BaseModel):
    """Cursor-paginated list of garments."""

    items: list[GarmentSummaryOut]
    page: PageMetaOut


class GarmentUploadUrlRequest(BaseModel):
    """Request body for minting a 5-minute garment staging upload ticket."""

    draft_garment_id: UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=160)
    category: GarmentCategory = "upper_body"
    subcategory: str = Field(default="T-Shirts", min_length=1, max_length=48)
    content_type: GarmentUploadMimeType
    byte_size: int = Field(ge=1)
    sha256_base64: str | None = Field(default=None, min_length=43, max_length=64)

    @field_validator("name", "subcategory")
    @classmethod
    def _strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field cannot be blank.")
        return stripped

    @field_validator("sha256_base64")
    @classmethod
    def _check_sha256(cls, value: str | None) -> str | None:
        return _validate_sha256_base64(value)


class GarmentUploadUrlResponse(BaseModel):
    """Presigned PUT ticket response for garment image upload."""

    garment_id: UUID
    upload_id: UUID
    upload_url: str
    required_headers: dict[str, str]
    expires_at: datetime
    max_bytes: int


class ConfirmGarmentUploadRequest(BaseModel):
    """Request body for confirming an uploaded garment object and starting extraction."""

    upload_id: UUID
    crop_bbox: list[float] | None = Field(default=None, min_length=4, max_length=4)

    @field_validator("crop_bbox")
    @classmethod
    def _validate_crop_bbox(cls, value: list[float] | None) -> list[float] | None:
        if value is None:
            return None
        if len(value) != 4:
            raise ValueError("crop_bbox must contain exactly [x1, y1, x2, y2].")
        x1, y1, x2, y2 = value
        if not all(0.0 <= coord <= 1.0 for coord in (x1, y1, x2, y2)):
            raise ValueError("crop_bbox coordinates must be normalized between 0.0 and 1.0.")
        if x1 >= x2 or y1 >= y2:
            raise ValueError("crop_bbox must satisfy x1 < x2 and y1 < y2.")
        return [float(x1), float(y1), float(x2), float(y2)]


class ConfirmGarmentUploadResponse(BaseModel):
    """Acknowledgement returned when garment extraction begins in Taskiq."""

    garment_id: UUID
    extraction_status: str
    poll_url: str


class ImportGarmentUrlRequest(BaseModel):
    """Request body for SSRF-safe product URL metadata inspection."""

    url: str = Field(min_length=8, max_length=2048)
    name: str | None = Field(default=None, min_length=1, max_length=160)

    @field_validator("url", "name")
    @classmethod
    def _strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class ImportGarmentUrlResponse(BaseModel):
    """Result of SSRF-safe URL import inspection with graceful manual fallback."""

    status: Literal["extracted", "manual_upload_required"]
    platform: Literal["Amazon", "Flipkart", "Myntra", "Other"]
    garment_id: UUID
    suggested_name: str | None = None
    source_url: str | None = None
    message: str


class ConfirmClassificationRequest(BaseModel):
    """User-confirmed garment taxonomy & attributes. Server ignores client is_tryon_supported."""

    model_config = ConfigDict(extra="ignore")

    name: str | None = Field(default=None, min_length=1, max_length=160)
    category: GarmentCategory
    subcategory: str = Field(min_length=1, max_length=48)
    color: str | None = Field(default=None, max_length=64)
    color_hex: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    pattern: str | None = Field(default=None, max_length=32)
    sleeve_type: str | None = Field(default=None, max_length=24)
    style_type: str | None = Field(default=None, max_length=32)
    fit_type: str | None = Field(default=None, max_length=24)
    brand: str | None = Field(default=None, max_length=80)
    price_inr: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("9999999.99"))
    add_to_wardrobe: bool = False

    @field_validator(
        "name", "subcategory", "color", "pattern", "sleeve_type", "style_type", "fit_type", "brand"
    )
    @classmethod
    def _strip_strings(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class UpdateGarmentRequest(BaseModel):
    """User metadata edits for an existing user-owned garment."""

    model_config = ConfigDict(extra="ignore")

    name: str | None = Field(default=None, min_length=1, max_length=160)
    category: GarmentCategory | None = None
    subcategory: str | None = Field(default=None, min_length=1, max_length=48)
    color: str | None = Field(default=None, max_length=64)
    color_hex: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    pattern: str | None = Field(default=None, max_length=32)
    sleeve_type: str | None = Field(default=None, max_length=24)
    style_type: str | None = Field(default=None, max_length=32)
    fit_type: str | None = Field(default=None, max_length=24)
    brand: str | None = Field(default=None, max_length=80)
    price_inr: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("9999999.99"))

    @field_validator(
        "name", "subcategory", "color", "pattern", "sleeve_type", "style_type", "fit_type", "brand"
    )
    @classmethod
    def _strip_strings(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class GarmentDeletionReceiptResponse(BaseModel):
    """T=0 deletion receipt returned immediately upon garment deletion."""

    deletion_request_id: UUID
    target_type: str
    status: str
    sla_deadline_at: datetime
