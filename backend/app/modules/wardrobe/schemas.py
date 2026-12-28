"""Pydantic schemas for /api/v1/wardrobe endpoints."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from app.modules.garments.schemas import GarmentSummaryOut
from app.modules.profiles.schemas import PageMetaOut


class WardrobeItemOut(BaseModel):
    """Single pinned garment entry inside the user's wardrobe."""

    garment_id: UUID
    added_at: datetime
    tryon_status_label: str
    garment: GarmentSummaryOut


class WardrobeListResponse(BaseModel):
    """Cursor-paginated list of pinned wardrobe items."""

    items: list[WardrobeItemOut]
    page: PageMetaOut
