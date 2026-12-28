"""CPU garment sanitization & extraction pipeline (`cpu.extract_garment`).

Preserves strict invariants:
- Reuses shared sanitize_uploaded_image (magic bytes, decompression bomb guard,
  EXIF/GPS strip, clean WebP re-encode).
- Always cleans `staging/{user_id}/{upload_id}` inside `finally:` block.
- Never fabricates Grounded-SAM-2 masks or Florence-2/SigLIP2 predictions when
  external model weights are absent (TQ-004/TQ-007); marks status `needs_confirmation`
  with honest `EXTRACTION_MODEL_UNAVAILABLE` metadata while keeping the clean
  `sanitized_original` asset usable for manual classification.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import SecurityManager
from app.models.garments import Garment, GarmentAsset
from app.models.privacy import AuditLog
from app.modules.profiles.sanitizer import SanitizationError, sanitize_uploaded_image
from app.ports.garment_preprocessing import (
    ExtractedGarmentArtifacts,
    ExtractionModelUnavailableError,
    GarmentExtractionPort,
)
from app.ports.object_storage import (
    ObjectStorageError,
    ObjectStoragePort,
    garment_asset_key,
    staging_upload_key,
)
from app.seeds.catalog_seed import V1_ELIGIBLE_SUBCATEGORIES

logger = structlog.get_logger(__name__)


def compute_is_tryon_supported(*, category: str, subcategory: str) -> bool:
    """Authoritative V1 eligibility computation matching ADR-008 & catalog seed."""
    return category == "upper_body" and subcategory in V1_ELIGIBLE_SUBCATEGORIES


@dataclass(frozen=True, slots=True)
class GarmentExtractionOutcome:
    """Typed outcome of processing a confirmed garment staging upload."""

    garment_id: UUID
    extraction_status: str
    is_tryon_supported: bool
    mask_generated: bool = False
    model_unavailable: bool = False
    rejection_reason: str | None = None
    idempotent_skip: bool = False


class DefaultGarmentExtractionBackend:
    """Honest GarmentExtractionPort validating Grounded-SAM-2/BiRefNet/Florence-2 availability."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def extract(
        self,
        *,
        rgb_image: Any,
        sanitized_original_bytes: bytes,
        crop_bbox: list[float] | None,
    ) -> ExtractedGarmentArtifacts:
        has_sam2 = bool(
            self._settings.grounded_sam2_model_path
            and os.path.isfile(self._settings.grounded_sam2_model_path)
        )
        has_birefnet = bool(
            self._settings.birefnet_onnx_path and os.path.isfile(self._settings.birefnet_onnx_path)
        )
        has_florence = bool(
            self._settings.florence2_model_path
            and os.path.isfile(self._settings.florence2_model_path)
        )
        if not (has_sam2 and has_birefnet and has_florence):
            raise ExtractionModelUnavailableError(
                "Grounded-SAM-2 / BiRefNet / Florence-2 garment extraction weights are not "
                "configured or validated yet (pending TQ-004 / TQ-007)."
            )
        raise ExtractionModelUnavailableError(
            "ONNX/PyTorch garment model execution pending M1.4-complete model packaging."
        )


async def process_confirmed_garment_upload(
    *,
    garment_id: UUID,
    upload_id: str,
    crop_bbox: list[float] | None,
    db: AsyncSession,
    storage: ObjectStoragePort,
    security: SecurityManager,
    settings: Settings,
    extraction_backend: GarmentExtractionPort | None = None,
) -> GarmentExtractionOutcome:
    """Sanitize uploaded garment, run pluggable extraction, and clean staging."""
    extractor = extraction_backend or DefaultGarmentExtractionBackend(settings)

    garment = (
        await db.execute(
            select(Garment).where(Garment.id == garment_id, Garment.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if garment is None or garment.owner_user_id is None or garment.is_system_catalog:
        await db.rollback()
        return GarmentExtractionOutcome(
            garment_id=garment_id,
            extraction_status="not_found",
            is_tryon_supported=False,
        )

    user_id = garment.owner_user_id
    attrs = dict(garment.predicted_attrs_json or {})
    if attrs.get("processed_upload_id") == upload_id and garment.extraction_status in (
        "needs_confirmation",
        "ready",
    ):
        outcome = GarmentExtractionOutcome(
            garment_id=garment_id,
            extraction_status=garment.extraction_status,
            is_tryon_supported=garment.is_tryon_supported,
            mask_generated=bool(attrs.get("mask_generated", False)),
            model_unavailable=attrs.get("extraction_status_detail")
            == "EXTRACTION_MODEL_UNAVAILABLE",
            idempotent_skip=True,
        )
        await db.rollback()
        return outcome

    actor_hash = security.hash_actor_id(user_id)
    staging_key = staging_upload_key(user_id, UUID(upload_id))
    await db.rollback()

    try:
        try:
            raw_bytes = await storage.get_object_bytes(staging_key, owner_user_id=user_id)
        except ObjectStorageError as exc:
            if exc.code == "OBJECT_NOT_FOUND":
                await db.execute(
                    update(Garment)
                    .where(Garment.id == garment_id)
                    .values(
                        extraction_status="rejected",
                        is_tryon_supported=False,
                        rejection_reason="STAGING_OBJECT_NOT_FOUND",
                        updated_at=datetime.now(UTC),
                    )
                )
                await db.commit()
                return GarmentExtractionOutcome(
                    garment_id=garment_id,
                    extraction_status="rejected",
                    is_tryon_supported=False,
                    rejection_reason="STAGING_OBJECT_NOT_FOUND",
                )
            raise

        # Binary sanitization (reuses core sanitizer cleanly)
        try:
            sanitized = sanitize_uploaded_image(
                raw_bytes,
                settings=settings,
                min_short_edge_px=settings.garment_image_min_short_edge_px,
            )
        except SanitizationError as exc:
            await db.execute(
                update(Garment)
                .where(Garment.id == garment_id)
                .values(
                    extraction_status="rejected",
                    is_tryon_supported=False,
                    rejection_reason=f"{exc.code}: {exc.message}",
                    updated_at=datetime.now(UTC),
                )
            )
            db.add(
                AuditLog(
                    actor_user_hash=actor_hash,
                    event_type="garment.sanitization.rejected",
                    resource_type="garment",
                    resource_id=garment_id,
                    outcome="denied",
                    metadata_json={"code": exc.code},
                )
            )
            await db.commit()
            return GarmentExtractionOutcome(
                garment_id=garment_id,
                extraction_status="rejected",
                is_tryon_supported=False,
                rejection_reason=exc.code,
            )

        orig_key = garment_asset_key(user_id, garment_id, "sanitized_original.webp")
        await storage.put_object_bytes(
            orig_key,
            sanitized.sanitized_original_bytes,
            content_type="image/webp",
            owner_user_id=user_id,
        )

        # Pluggable segmentation/attribute extraction
        artifacts: ExtractedGarmentArtifacts | None = None
        model_unavailable = False
        try:
            artifacts = await extractor.extract(
                rgb_image=sanitized.rgb_array,
                sanitized_original_bytes=sanitized.sanitized_original_bytes,
                crop_bbox=crop_bbox,
            )
        except ExtractionModelUnavailableError:
            model_unavailable = True

        now = datetime.now(UTC)
        locked = (
            await db.execute(
                select(Garment)
                .where(Garment.id == garment_id, Garment.deleted_at.is_(None))
                .with_for_update()
            )
        ).scalar_one_or_none()
        if locked is None:
            await db.rollback()
            return GarmentExtractionOutcome(
                garment_id=garment_id,
                extraction_status="not_found",
                is_tryon_supported=False,
            )

        locked_attrs = dict(locked.predicted_attrs_json or {})
        if locked_attrs.get("processed_upload_id") == upload_id and locked.extraction_status in (
            "needs_confirmation",
            "ready",
        ):
            out = GarmentExtractionOutcome(
                garment_id=garment_id,
                extraction_status=locked.extraction_status,
                is_tryon_supported=locked.is_tryon_supported,
                mask_generated=bool(locked_attrs.get("mask_generated", False)),
                model_unavailable=(
                    locked_attrs.get("extraction_status_detail") == "EXTRACTION_MODEL_UNAVAILABLE"
                ),
                idempotent_skip=True,
            )
            await db.rollback()
            return out

        # Persist sanitized_original asset unconditionally once binary check passes
        db.add(
            GarmentAsset(
                garment_id=garment_id,
                asset_role="sanitized_original",
                s3_key=orig_key,
                mime_type="image/webp",
                width_px=sanitized.width_px,
                height_px=sanitized.height_px,
            )
        )

        if model_unavailable or artifacts is None:
            locked.extraction_status = "needs_confirmation"
            locked.is_tryon_supported = False
            locked.predicted_attrs_json = {
                **locked_attrs,
                "processed_upload_id": upload_id,
                "crop_bbox": crop_bbox,
                "extraction_status_detail": "EXTRACTION_MODEL_UNAVAILABLE",
                "mask_generated": False,
                "classification_predicted": False,
            }
            locked.updated_at = now
            db.add(
                AuditLog(
                    actor_user_hash=actor_hash,
                    event_type="garment.extraction.model_unavailable",
                    resource_type="garment",
                    resource_id=garment_id,
                    outcome="error",
                    metadata_json={"code": "EXTRACTION_MODEL_UNAVAILABLE"},
                )
            )
            await db.commit()
            logger.warning(
                "garment_extraction_model_unavailable",
                garment_id=str(garment_id),
                code="EXTRACTION_MODEL_UNAVAILABLE",
            )
            return GarmentExtractionOutcome(
                garment_id=garment_id,
                extraction_status="needs_confirmation",
                is_tryon_supported=False,
                mask_generated=False,
                model_unavailable=True,
            )

        clean_key = garment_asset_key(user_id, garment_id, "clean.webp")
        mask_key = garment_asset_key(user_id, garment_id, "mask.png")
        thumb_key = garment_asset_key(user_id, garment_id, "thumb.webp")

        await storage.put_object_bytes(
            clean_key,
            artifacts.isolated_clean_webp_bytes,
            content_type="image/webp",
            owner_user_id=user_id,
        )
        await storage.put_object_bytes(
            mask_key,
            artifacts.segmentation_mask_png_bytes,
            content_type="image/png",
            owner_user_id=user_id,
        )
        await storage.put_object_bytes(
            thumb_key,
            artifacts.thumbnail_webp_bytes,
            content_type="image/webp",
            owner_user_id=user_id,
        )

        db.add_all(
            [
                GarmentAsset(
                    garment_id=garment_id,
                    asset_role="isolated_clean",
                    s3_key=clean_key,
                    mime_type="image/webp",
                    width_px=sanitized.width_px,
                    height_px=sanitized.height_px,
                    mask_iou_or_conf=artifacts.mask_iou_or_conf,
                ),
                GarmentAsset(
                    garment_id=garment_id,
                    asset_role="segmentation_mask",
                    s3_key=mask_key,
                    mime_type="image/png",
                    width_px=sanitized.width_px,
                    height_px=sanitized.height_px,
                    mask_iou_or_conf=artifacts.mask_iou_or_conf,
                ),
                GarmentAsset(
                    garment_id=garment_id,
                    asset_role="thumbnail",
                    s3_key=thumb_key,
                    mime_type="image/webp",
                    width_px=sanitized.width_px,
                    height_px=sanitized.height_px,
                ),
            ]
        )

        eligible = compute_is_tryon_supported(
            category=artifacts.predicted_category,
            subcategory=artifacts.predicted_subcategory,
        )
        locked.category = artifacts.predicted_category
        locked.subcategory = artifacts.predicted_subcategory
        locked.is_tryon_supported = eligible
        locked.extraction_status = "needs_confirmation" if artifacts.needs_confirmation else "ready"
        locked.predicted_attrs_json = {
            **locked_attrs,
            **artifacts.predicted_attrs,
            "processed_upload_id": upload_id,
            "crop_bbox": crop_bbox,
            "extraction_status_detail": "extracted",
            "mask_generated": True,
            "classification_predicted": True,
            "mask_confidence": artifacts.mask_iou_or_conf,
        }
        locked.updated_at = now

        db.add(
            AuditLog(
                actor_user_hash=actor_hash,
                event_type="garment.extraction.completed",
                resource_type="garment",
                resource_id=garment_id,
                outcome="success",
                metadata_json={"is_tryon_supported": eligible},
            )
        )
        await db.commit()

        return GarmentExtractionOutcome(
            garment_id=garment_id,
            extraction_status=locked.extraction_status,
            is_tryon_supported=eligible,
            mask_generated=True,
            model_unavailable=False,
        )
    finally:
        try:
            await storage.delete_objects([staging_key])
        except Exception as cleanup_exc:
            logger.warning(
                "garment_staging_cleanup_failed",
                garment_id=str(garment_id),
                error_type=type(cleanup_exc).__name__,
            )
