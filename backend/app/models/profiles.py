from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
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


class PersonProfile(Base):
    """Built-in sample studio models (user_id IS NULL) and user personal profiles."""

    __tablename__ = "person_profiles"
    __table_args__ = (
        CheckConstraint("framing_type IN ('upper_body', 'full_body')", name="framing_valid"),
        CheckConstraint(
            "validation_status IN ('pending_upload', 'validating', 'ready', 'rejected', 'failed')",
            name="validation_status_valid",
        ),
        CheckConstraint(
            "(is_sample_model = TRUE AND user_id IS NULL) OR "
            "(is_sample_model = FALSE AND user_id IS NOT NULL)",
            name=conv("ck_profile_sample_owner"),
        ),
        Index(
            "idx_profiles_user_active",
            "user_id",
            text("created_at DESC"),
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
    )
    is_sample_model: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    framing_type: Mapped[str] = mapped_column(String(20), nullable=False)
    is_self_portrait_attested: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("TRUE")
    )
    original_s3_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    width_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    validation_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'pending_upload'")
    )
    pending_upload_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    pending_upload_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pending_upload_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    rejection_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rejection_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    kms_key_context_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PersonRepresentation(Base):
    """Reusable preprocessed pose/mask representation per person profile."""

    __tablename__ = "person_representations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('computing', 'ready', 'failed', 'superseded')",
            name="status_valid",
        ),
        UniqueConstraint("person_profile_id", "repr_version", name="uq_person_repr_version"),
        UniqueConstraint("id", "person_profile_id", name="uq_person_repr_id_profile"),
        Index(
            "uq_active_person_repr",
            "person_profile_id",
            unique=True,
            postgresql_where=text("is_active = TRUE"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    person_profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("person_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    repr_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'computing'")
    )
    canonical_s3_key: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_alt_s3_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    pose_keypoints_s3_key: Mapped[str] = mapped_column(Text, nullable=False)
    silhouette_mask_s3_key: Mapped[str] = mapped_column(Text, nullable=False)
    face_mask_s3_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    torso_bbox_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
