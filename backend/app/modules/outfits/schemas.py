"""Pydantic schemas for /api/v1/outfits save, CRUD, comparison & T=0 deletion."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.profiles.schemas import PageMetaOut
from app.modules.tryon.schemas import AI_DISCLOSURE_BADGE_TEXT, SignedResultUrlOut


class CreateOutfitRequest(BaseModel):
    """POST /api/v1/outfits request body promoting an unsaved result to saved/."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    tryon_result_id: UUID
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Outfit name cannot be blank.")
        return stripped

    @field_validator("notes")
    @classmethod
    def _strip_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class UpdateOutfitRequest(BaseModel):
    """PATCH /api/v1/outfits/{outfit_id} request body."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("Outfit name cannot be blank.")
        return stripped

    @field_validator("notes")
    @classmethod
    def _strip_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class OutfitSlotItemOut(BaseModel):
    """Serialized garment slot attached to a saved outfit."""

    slot: str
    garment_id: UUID | None = None
    snapshot: dict[str, Any] = Field(default_factory=dict)


class OutfitPersonMetaOut(BaseModel):
    """Person profile summary hydrated for saved outfit display & comparison."""

    person_profile_id: UUID
    name: str
    framing_type: str
    is_sample_model: bool


class OutfitOut(BaseModel):
    """Complete serialized saved outfit record."""

    id: UUID
    name: str
    notes: str | None = None
    person_profile_id: UUID
    person: OutfitPersonMetaOut | None = None
    source_result_id: UUID | None = None
    saved_image_url: SignedResultUrlOut
    ai_disclosure_badge: str = AI_DISCLOSURE_BADGE_TEXT
    garment_slots: list[OutfitSlotItemOut] = Field(default_factory=list)
    customization: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class OutfitListResponse(BaseModel):
    """Cursor-paginated list of saved outfits."""

    items: list[OutfitOut]
    page: PageMetaOut


class OutfitCompareResponse(BaseModel):
    """Side-by-side comparison payload for 1-3 owned saved outfits."""

    items: list[OutfitOut]
    count: int


class OutfitDeletionReceiptResponse(BaseModel):
    """T=0 deletion receipt returned immediately upon outfit deletion."""

    deletion_request_id: UUID
    target_type: str
    status: str
    sla_deadline_at: datetime
