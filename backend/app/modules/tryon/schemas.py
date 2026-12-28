"""Pydantic request and response schemas for /api/v1/tryon endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.ports.tryon_provider import ProvenanceStatus

AI_DISCLOSURE_BADGE_TEXT = "AI-Generated Preview"


class GenerationSettingsIn(BaseModel):
    """V1 generation preferences mapped onto provider requests and cache keys."""

    model_config = ConfigDict(extra="forbid")

    target_resolution: Literal["768x1024", "576x864"] = "768x1024"
    provider_preference: Literal["default", "vertex_ai", "fashn_vton_1_5"] = "default"


class CreateTryOnJobRequest(BaseModel):
    """POST /api/v1/tryon/jobs request payload."""

    model_config = ConfigDict(extra="forbid")

    person_profile_id: UUID
    garment_id: UUID
    force_regenerate: bool = False
    generation_settings: GenerationSettingsIn = Field(default_factory=GenerationSettingsIn)
    customization: dict[str, Any] = Field(default_factory=dict)


class SignedResultUrlOut(BaseModel):
    """Short-lived signed GET URL for private S3 generated try-on previews."""

    url: str
    expires_at: datetime


class TryOnErrorOut(BaseModel):
    """Safe error detail returned for failed/timed-out try-on jobs."""

    code: str
    message: str


class TryOnResultOut(BaseModel):
    """Generated try-on preview payload with provenance and 7-day expiry."""

    id: UUID
    job_id: UUID
    person_profile_id: UUID
    garment_id: UUID
    width_px: int
    height_px: int
    preview_url: SignedResultUrlOut
    ai_disclosure_badge: str = AI_DISCLOSURE_BADGE_TEXT
    provenance_status: ProvenanceStatus | Literal["pending"]
    moderation_status: str
    expires_at: datetime
    created_at: datetime


class TryOnJobOut(BaseModel):
    """Complete job state response for create/poll/regenerate/cancel."""

    job_id: UUID
    status: str
    cache_hit: bool
    force_regenerate: bool
    person_profile_id: UUID
    person_repr_id: UUID
    garment_id: UUID
    attempt_count: int
    provider: str
    model_version: str
    duration_ms: int | None = None
    error: TryOnErrorOut | None = None
    result: TryOnResultOut | None = None
    queued_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None


class TryOnExportUrlOut(BaseModel):
    """Downloadable signed URL with Content-Disposition attachment & disclosure label."""

    result_id: UUID
    url: str
    expires_at: datetime
    ai_disclosure_badge: str = AI_DISCLOSURE_BADGE_TEXT
    provenance_status: ProvenanceStatus | Literal["pending"]
