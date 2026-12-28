from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql.elements import conv

from app.core.database import Base


class TryOnJob(Base):
    """Auditable try-on job lifecycle across both cache misses and cache hits."""

    __tablename__ = "tryon_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'processing', 'moderating', 'retrying', "
            "'succeeded', 'failed', 'timed_out', 'cancelled')",
            name="status_valid",
        ),
        CheckConstraint(
            "cache_hit = TRUE OR cached_result_id IS NULL",
            name=conv("ck_tryon_jobs_cache_result"),
        ),
        UniqueConstraint(
            "id",
            "user_id",
            "person_profile_id",
            "garment_id",
            name="uq_jobs_owner_inputs",
        ),
        ForeignKeyConstraint(
            ["person_repr_id", "person_profile_id"],
            ["person_representations.id", "person_representations.person_profile_id"],
            ondelete="CASCADE",
            name="fk_jobs_repr_profile",
        ),
        ForeignKeyConstraint(
            ["cached_result_id", "user_id"],
            ["tryon_results.id", "tryon_results.user_id"],
            ondelete="SET NULL (cached_result_id)",
            use_alter=True,
            name="fk_tryon_jobs_cached_result_owner",
        ),
        Index(
            "idx_jobs_user_status",
            "user_id",
            text("queued_at DESC"),
            postgresql_include=["status", "garment_id"],
        ),
        Index(
            "uq_jobs_idempotency",
            "user_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    person_profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("person_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    person_repr_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    garment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("garments.id", ondelete="CASCADE"),
        nullable=False,
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    force_regenerate: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'queued'")
    )
    cache_hit: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    cached_result_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    cache_key: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    customization_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    attempt_count: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("0")
    )
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    queued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estimated_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 5), nullable=True)


class TryOnResult(Base):
    """Generated try-on preview outputs stored in private S3 unsaved/ (7-day TTL)."""

    __tablename__ = "tryon_results"
    __table_args__ = (
        CheckConstraint(
            "provenance_status IN ('pending', 'c2pa_signed', 'iptc_only', 'unsigned')",
            name="provenance_status_valid",
        ),
        CheckConstraint(
            "moderation_status IN ('passed', 'blocked')",
            name="moderation_status_valid",
        ),
        UniqueConstraint("id", "user_id", name="uq_results_id_user"),
        ForeignKeyConstraint(
            ["job_id", "user_id", "person_profile_id", "garment_id"],
            [
                "tryon_jobs.id",
                "tryon_jobs.user_id",
                "tryon_jobs.person_profile_id",
                "tryon_jobs.garment_id",
            ],
            ondelete="CASCADE",
            name="fk_results_job_owner_inputs",
        ),
        Index(
            "idx_results_unsaved_expiry",
            "expires_at",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    job_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False, unique=True)
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    person_profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("person_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    garment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("garments.id", ondelete="CASCADE"),
        nullable=False,
    )
    preview_s3_key: Mapped[str] = mapped_column(Text, nullable=False)
    width_px: Mapped[int] = mapped_column(Integer, nullable=False)
    height_px: Mapped[int] = mapped_column(Integer, nullable=False)
    provenance_status: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'pending'")
    )
    moderation_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'passed'")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class GenerationCache(Base):
    """Per-user deterministic cache index pointing cleanly to owned TryOnResult rows."""

    __tablename__ = "generation_cache"
    __table_args__ = (
        ForeignKeyConstraint(
            ["result_id", "user_id"],
            ["tryon_results.id", "tryon_results.user_id"],
            ondelete="CASCADE",
            name="fk_cache_result_owner",
        ),
    )

    cache_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    result_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    hit_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
