from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, REAL
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql.elements import conv

from app.core.database import Base


class Garment(Base):
    """Built-in system catalog garments and user-uploaded/imported garments."""

    __tablename__ = "garments"
    __table_args__ = (
        CheckConstraint(
            "category IN ('upper_body', 'lower_body', 'outerwear', 'other')",
            name="category_valid",
        ),
        CheckConstraint(
            "extraction_status IN "
            "('pending_upload', 'processing', 'needs_confirmation', 'ready', 'rejected')",
            name="extraction_status_valid",
        ),
        CheckConstraint(
            "(is_system_catalog = TRUE AND owner_user_id IS NULL) OR "
            "(is_system_catalog = FALSE AND owner_user_id IS NOT NULL)",
            name=conv("ck_garment_catalog_owner"),
        ),
        Index(
            "idx_garments_owner_active",
            "owner_user_id",
            "category",
            "is_tryon_supported",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    owner_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
    )
    is_system_catalog: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(24), nullable=False)
    subcategory: Mapped[str] = mapped_column(String(48), nullable=False)
    is_tryon_supported: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    extraction_status: Mapped[str] = mapped_column(
        String(28), nullable=False, server_default=text("'pending_upload'")
    )
    pending_upload_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    pending_upload_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pending_upload_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    user_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    color: Mapped[str | None] = mapped_column(String(64), nullable=True)
    color_hex: Mapped[str | None] = mapped_column(String(7), nullable=True)
    pattern: Mapped[str | None] = mapped_column(String(32), nullable=True)
    sleeve_type: Mapped[str | None] = mapped_column(String(24), nullable=True)
    style_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    fit_type: Mapped[str | None] = mapped_column(String(24), nullable=True)
    brand: Mapped[str | None] = mapped_column(String(80), nullable=True)
    price_inr: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    import_source: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'Upload'")
    )
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    garment_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    predicted_attrs_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class GarmentAsset(Base):
    """Processed garment extraction & mask artifacts in private S3."""

    __tablename__ = "garment_assets"
    __table_args__ = (
        CheckConstraint(
            "asset_role IN ('sanitized_original', 'isolated_clean', "
            "'segmentation_mask', 'thumbnail')",
            name="asset_role_valid",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    garment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("garments.id", ondelete="CASCADE"),
        nullable=False,
    )
    asset_role: Mapped[str] = mapped_column(String(28), nullable=False)
    s3_key: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(32), nullable=False)
    width_px: Mapped[int] = mapped_column(Integer, nullable=False)
    height_px: Mapped[int] = mapped_column(Integer, nullable=False)
    mask_iou_or_conf: Mapped[float | None] = mapped_column(REAL(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class WardrobeItem(Base):
    """Many-to-many saved user wardrobe pins across catalog and custom garments."""

    __tablename__ = "wardrobe_items"

    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    garment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("garments.id", ondelete="CASCADE"),
        primary_key=True,
    )
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
