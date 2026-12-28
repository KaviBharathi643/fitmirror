from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Outfit(Base):
    """Saved outfit records promoted permanently to private S3 saved/."""

    __tablename__ = "outfits"
    __table_args__ = (
        UniqueConstraint("id", "user_id", name="uq_outfits_id_user"),
        ForeignKeyConstraint(
            ["source_result_id", "user_id"],
            ["tryon_results.id", "tryon_results.user_id"],
            ondelete="SET NULL (source_result_id)",
            name="fk_outfits_source_result_owner",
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
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    person_profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("person_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_result_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    saved_image_s3_key: Mapped[str] = mapped_column(Text, nullable=False)
    customization_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OutfitItem(Base):
    """Normalized outfit garment slot mapping enforcing parent user ownership."""

    __tablename__ = "outfit_items"
    __table_args__ = (
        CheckConstraint(
            "slot IN ('upper_body', 'lower_body', 'outerwear')",
            name="slot_valid",
        ),
        ForeignKeyConstraint(
            ["outfit_id", "user_id"],
            ["outfits.id", "outfits.user_id"],
            ondelete="CASCADE",
            name="fk_outfit_items_outfit_owner",
        ),
    )

    outfit_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    slot: Mapped[str] = mapped_column(String(20), primary_key=True)
    garment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("garments.id", ondelete="SET NULL"),
        nullable=True,
    )
    item_snapshot_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
