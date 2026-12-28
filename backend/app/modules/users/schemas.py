"""Pydantic schemas for /api/v1/users/me and /api/v1/deletions/*."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class UserPreferencesOut(BaseModel):
    """Persisted user profile/UI preferences replacing Phase 1 LocalStorage."""

    location: str | None = None
    preferred_categories: list[str]
    preferred_styles: list[str]
    theme: str
    image_privacy_mode: str
    show_ai_badges: bool
    updated_at: datetime


class UserCountsOut(BaseModel):
    """Non-PII entity counts for the user's dashboard and profile summary."""

    saved_outfits_count: int
    wardrobe_count: int
    profiles_count: int


class UserMeResponse(BaseModel):
    """Response payload for GET and PATCH /api/v1/users/me."""

    id: UUID
    display_name: str
    email: str | None
    role: str
    is_adult_confirmed: bool
    account_status: str
    created_at: datetime
    preferences: UserPreferencesOut
    counts: UserCountsOut


class UserPreferencesPatch(BaseModel):
    """Partial update payload for user preferences."""

    location: str | None = Field(default=None, max_length=120)
    preferred_categories: list[str] | None = Field(default=None, max_length=20)
    preferred_styles: list[str] | None = Field(default=None, max_length=20)
    theme: Literal["light", "dark"] | None = None
    image_privacy_mode: Literal["private_signed"] | None = None
    show_ai_badges: bool | None = None


class UpdateUserMeRequest(BaseModel):
    """Partial update payload for PATCH /api/v1/users/me."""

    display_name: str | None = Field(default=None, min_length=2, max_length=100)
    preferences: UserPreferencesPatch | None = None

    @field_validator("display_name")
    @classmethod
    def validate_display_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if len(stripped) < 2:
            raise ValueError("display_name must contain at least 2 non-whitespace characters.")
        return stripped


class DeletionReceiptResponse(BaseModel):
    """Response payload (202 Accepted) for DELETE /api/v1/users/me."""

    deletion_request_id: UUID
    target_type: str
    status: str
    sla_deadline_at: datetime
    backup_disclosure: str


class DeletionStatusResponse(BaseModel):
    """Response payload for GET /api/v1/deletions/{deletion_id}."""

    deletion_request_id: UUID
    target_type: str
    target_id: UUID
    status: str
    requested_at: datetime
    sla_deadline_at: datetime
    s3_purged_at: datetime | None = None
    kms_shredded_at: datetime | None = None
    completed_at: datetime | None = None
