"""CPU preprocessing worker pipeline for profile sanitization & person_representations.

Preserves strict invariants:
- Anti-drift: Never processes generated try-on outputs (`previews/` or `saved/`).
- Honest ML boundaries: Without validated DWPose ONNX & BiRefNet weights (`TQ-004`),
  DefaultRepresentationExtractor raises RepresentationModelUnavailableError and marks
  the profile 'failed' (`REPR_MODEL_UNAVAILABLE`) rather than fabricating representations.
- Cleanup: Always deletes `staging/{user_id}/{upload_id}` in `finally:` on every path.
- Versioning: Atomically supersedes prior `is_active=True` row before inserting next
  `repr_version` so `uq_active_person_repr` never collides, and executes idempotently.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import SecurityManager
from app.models.privacy import AuditLog
from app.models.profiles import PersonProfile, PersonRepresentation
from app.modules.profiles.sanitizer import SanitizationError, sanitize_uploaded_image
from app.modules.profiles.validation import DefaultOpenCVValidationBackend
from app.ports.object_storage import (
    ObjectStorageError,
    ObjectStoragePort,
    profile_original_key,
    profile_repr_key,
    staging_upload_key,
)
from app.ports.person_preprocessing import (
    ExtractedRepresentationArtifacts,
    PersonValidationBackend,
    RepresentationExtractorPort,
    RepresentationModelUnavailableError,
)

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ProfileProcessingOutcome:
    """Typed result of processing a confirmed staging profile upload."""

    profile_id: UUID
    validation_status: str
    active_repr_id: UUID | None = None
    repr_version: int | None = None
    rejection_code: str | None = None
    idempotent_skip: bool = False


class DefaultRepresentationExtractor:
    """Honest RepresentationExtractorPort enforcing availability of approved ML weights."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def extract(
        self,
        *,
        rgb_image: Any,
        canonical_webp_bytes: bytes,
        framing_type: str,
    ) -> ExtractedRepresentationArtifacts:
        dwpose_ok = bool(
            self._settings.dwpose_onnx_path and os.path.isfile(self._settings.dwpose_onnx_path)
        )
        birefnet_ok = bool(
            self._settings.birefnet_onnx_path
            and os.path.isfile(self._settings.birefnet_onnx_path)
        )
        if not (dwpose_ok and birefnet_ok):
            raise RepresentationModelUnavailableError(
                "Approved DWPose ONNX / BiRefNet segmentation weights are not configured "
                "or licensed in this environment (pending TQ-004 / TQ-006)."
            )
        raise RepresentationModelUnavailableError(
            "ONNX runtime inference integration pending M1.3-complete model packaging (TQ-004)."
        )


def _assert_not_generated_tryon_source(profile: PersonProfile, staging_key: str) -> None:
    """Enforce anti-drift invariant: never condition a profile on a generated try-on output."""
    source_kind = (profile.metadata_json or {}).get("source_kind")
    if source_kind == "generated_tryon" or staging_key.startswith(("previews/", "saved/")):
        raise SanitizationError(
            code="ANTI_DRIFT_SOURCE_VIOLATION",
            message="Generated try-on outputs cannot be used as original identity sources.",
        )


async def process_confirmed_profile_upload(
    *,
    profile_id: UUID,
    upload_id: str,
    db: AsyncSession,
    storage: ObjectStoragePort,
    security: SecurityManager,
    settings: Settings,
    validation_backend: PersonValidationBackend | None = None,
    repr_extractor: RepresentationExtractorPort | None = None,
) -> ProfileProcessingOutcome:
    """Execute staging download, sanitization, validation gate, and repr versioning."""
    validator = validation_backend or DefaultOpenCVValidationBackend(settings)
    extractor = repr_extractor or DefaultRepresentationExtractor(settings)

    profile = (
        await db.execute(
            select(PersonProfile).where(
                PersonProfile.id == profile_id,
                PersonProfile.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()

    if profile is None or profile.user_id is None or profile.is_sample_model:
        await db.rollback()
        return ProfileProcessingOutcome(
            profile_id=profile_id,
            validation_status="not_found",
        )

    user_id = profile.user_id
    metadata = dict(profile.metadata_json or {})
    if metadata.get("processed_upload_id") == upload_id and profile.validation_status == "ready":
        active = (
            await db.execute(
                select(PersonRepresentation).where(
                    PersonRepresentation.person_profile_id == profile_id,
                    PersonRepresentation.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        outcome = ProfileProcessingOutcome(
            profile_id=profile_id,
            validation_status="ready",
            active_repr_id=active.id if active is not None else None,
            repr_version=active.repr_version if active is not None else None,
            idempotent_skip=True,
        )
        await db.rollback()
        return outcome

    framing = profile.framing_type
    actor_hash = security.hash_actor_id(user_id)
    staging_key = staging_upload_key(user_id, UUID(upload_id))

    try:
        _assert_not_generated_tryon_source(profile, staging_key)
    except SanitizationError as exc:
        await db.execute(
            update(PersonProfile)
            .where(PersonProfile.id == profile_id)
            .values(
                validation_status="rejected",
                rejection_code=exc.code,
                rejection_message=exc.message,
                updated_at=datetime.now(UTC),
            )
        )
        await db.commit()
        return ProfileProcessingOutcome(
            profile_id=profile_id,
            validation_status="rejected",
            rejection_code=exc.code,
        )

    await db.rollback()

    try:
        # 1. Fetch staging object bytes (bounded by S3 HeadObject verification in /confirm)
        try:
            raw_bytes = await storage.get_object_bytes(staging_key, owner_user_id=user_id)
        except ObjectStorageError as exc:
            if exc.code == "OBJECT_NOT_FOUND":
                await db.execute(
                    update(PersonProfile)
                    .where(PersonProfile.id == profile_id)
                    .values(
                        validation_status="failed",
                        rejection_code="STAGING_OBJECT_NOT_FOUND",
                        rejection_message="Uploaded photo could not be located for processing.",
                        updated_at=datetime.now(UTC),
                    )
                )
                await db.commit()
                return ProfileProcessingOutcome(
                    profile_id=profile_id,
                    validation_status="failed",
                    rejection_code="STAGING_OBJECT_NOT_FOUND",
                )
            raise

        # 2. Binary magic bytes + bomb guard + EXIF/GPS strip + re-encode WebP
        try:
            sanitized = sanitize_uploaded_image(raw_bytes, settings=settings)
        except SanitizationError as exc:
            await db.execute(
                update(PersonProfile)
                .where(PersonProfile.id == profile_id)
                .values(
                    validation_status="rejected",
                    rejection_code=exc.code,
                    rejection_message=exc.message,
                    updated_at=datetime.now(UTC),
                )
            )
            db.add(
                AuditLog(
                    actor_user_hash=actor_hash,
                    event_type="profile.sanitization.rejected",
                    resource_type="person_profile",
                    resource_id=profile_id,
                    outcome="denied",
                    metadata_json={"code": exc.code},
                )
            )
            await db.commit()
            return ProfileProcessingOutcome(
                profile_id=profile_id,
                validation_status="rejected",
                rejection_code=exc.code,
            )

        # 3. Deterministic baseline validation checks (blur, lighting, face, pose/framing)
        val_result = await validator.evaluate(
            rgb_image=sanitized.rgb_array,
            framing_type="upper_body" if framing == "upper_body" else "full_body",
        )
        if not val_result.passed:
            code = val_result.rejection_code or "VALIDATION_REJECTED"
            msg = val_result.rejection_message or "Photo did not pass quality validation."
            await db.execute(
                update(PersonProfile)
                .where(PersonProfile.id == profile_id)
                .values(
                    validation_status="rejected",
                    rejection_code=code,
                    rejection_message=msg,
                    updated_at=datetime.now(UTC),
                )
            )
            db.add(
                AuditLog(
                    actor_user_hash=actor_hash,
                    event_type="profile.validation.rejected",
                    resource_type="person_profile",
                    resource_id=profile_id,
                    outcome="denied",
                    metadata_json={"code": code},
                )
            )
            await db.commit()
            return ProfileProcessingOutcome(
                profile_id=profile_id,
                validation_status="rejected",
                rejection_code=code,
            )

        # Persist sanitized original before running representation extractor
        orig_key = profile_original_key(user_id, profile_id, ext="webp")
        await storage.put_object_bytes(
            orig_key,
            sanitized.sanitized_original_bytes,
            content_type="image/webp",
            owner_user_id=user_id,
        )

        # 4. Versioned person_representation extraction
        try:
            artifacts = await extractor.extract(
                rgb_image=sanitized.rgb_array,
                canonical_webp_bytes=sanitized.canonical_768x1024_bytes,
                framing_type="upper_body" if framing == "upper_body" else "full_body",
            )
        except RepresentationModelUnavailableError as exc:
            await db.execute(
                update(PersonProfile)
                .where(PersonProfile.id == profile_id)
                .values(
                    original_s3_key=orig_key,
                    original_sha256=sanitized.original_sha256,
                    width_px=sanitized.width_px,
                    height_px=sanitized.height_px,
                    validation_status="failed",
                    rejection_code=exc.code,
                    rejection_message=exc.message,
                    updated_at=datetime.now(UTC),
                )
            )
            db.add(
                AuditLog(
                    actor_user_hash=actor_hash,
                    event_type="profile.repr.model_unavailable",
                    resource_type="person_profile",
                    resource_id=profile_id,
                    outcome="error",
                    metadata_json={"code": exc.code},
                )
            )
            await db.commit()
            logger.warning(
                "profile_representation_model_unavailable",
                profile_id=str(profile_id),
                code=exc.code,
            )
            return ProfileProcessingOutcome(
                profile_id=profile_id,
                validation_status="failed",
                rejection_code=exc.code,
            )

        # 5. Atomic DB versioning (lock profile -> supersede active repr -> insert new version)
        now = datetime.now(UTC)
        locked_profile = (
            await db.execute(
                select(PersonProfile)
                .where(PersonProfile.id == profile_id, PersonProfile.deleted_at.is_(None))
                .with_for_update()
            )
        ).scalar_one_or_none()
        if locked_profile is None:
            await db.rollback()
            return ProfileProcessingOutcome(profile_id=profile_id, validation_status="not_found")

        # Duplicate worker check inside lock
        locked_meta = dict(locked_profile.metadata_json or {})
        if (
            locked_meta.get("processed_upload_id") == upload_id
            and locked_profile.validation_status == "ready"
        ):
            existing_active = (
                await db.execute(
                    select(PersonRepresentation).where(
                        PersonRepresentation.person_profile_id == profile_id,
                        PersonRepresentation.is_active.is_(True),
                    )
                )
            ).scalar_one_or_none()
            outcome = ProfileProcessingOutcome(
                profile_id=profile_id,
                validation_status="ready",
                active_repr_id=existing_active.id if existing_active is not None else None,
                repr_version=(
                    existing_active.repr_version if existing_active is not None else None
                ),
                idempotent_skip=True,
            )
            await db.rollback()
            return outcome

        max_ver = await db.scalar(
            select(func.coalesce(func.max(PersonRepresentation.repr_version), 0)).where(
                PersonRepresentation.person_profile_id == profile_id
            )
        )
        next_version = int(max_ver or 0) + 1

        canon_key = profile_repr_key(user_id, profile_id, next_version, "canonical.webp")
        pose_key = profile_repr_key(user_id, profile_id, next_version, "pose.json")
        mask_key = profile_repr_key(user_id, profile_id, next_version, "mask.png")
        face_mask_key = (
            profile_repr_key(user_id, profile_id, next_version, "face_mask.png")
            if artifacts.face_mask_png_bytes is not None
            else None
        )

        await storage.put_object_bytes(
            canon_key,
            artifacts.canonical_webp_bytes,
            content_type="image/webp",
            owner_user_id=user_id,
        )
        await storage.put_object_bytes(
            pose_key,
            json.dumps(artifacts.pose_keypoints_json, sort_keys=True).encode("utf-8"),
            content_type="application/json",
            owner_user_id=user_id,
        )
        await storage.put_object_bytes(
            mask_key,
            artifacts.silhouette_mask_png_bytes,
            content_type="image/png",
            owner_user_id=user_id,
        )
        if face_mask_key is not None and artifacts.face_mask_png_bytes is not None:
            await storage.put_object_bytes(
                face_mask_key,
                artifacts.face_mask_png_bytes,
                content_type="image/png",
                owner_user_id=user_id,
            )

        # Supersede prior active row BEFORE inserting next version (satisfies uq_active_person_repr)
        await db.execute(
            update(PersonRepresentation)
            .where(
                PersonRepresentation.person_profile_id == profile_id,
                PersonRepresentation.is_active.is_(True),
            )
            .values(is_active=False, status="superseded")
        )
        await db.flush()

        new_repr = PersonRepresentation(
            person_profile_id=profile_id,
            repr_version=next_version,
            status="ready",
            canonical_s3_key=canon_key,
            pose_keypoints_s3_key=pose_key,
            silhouette_mask_s3_key=mask_key,
            face_mask_s3_key=face_mask_key,
            torso_bbox_json=artifacts.torso_bbox_json,
            is_active=True,
        )
        db.add(new_repr)
        await db.flush()

        locked_profile.original_s3_key = orig_key
        locked_profile.original_sha256 = sanitized.original_sha256
        locked_profile.width_px = sanitized.width_px
        locked_profile.height_px = sanitized.height_px
        locked_profile.validation_status = "ready"
        locked_profile.rejection_code = None
        locked_profile.rejection_message = None
        locked_profile.metadata_json = {
            **locked_meta,
            "source_kind": "user_original_upload",
            "processed_upload_id": upload_id,
            "active_repr_version": next_version,
            "validation_details": val_result.details,
        }
        locked_profile.updated_at = now

        db.add(
            AuditLog(
                actor_user_hash=actor_hash,
                event_type="profile.validation.ready",
                resource_type="person_profile",
                resource_id=profile_id,
                outcome="success",
                metadata_json={"repr_version": next_version},
            )
        )
        await db.commit()

        return ProfileProcessingOutcome(
            profile_id=profile_id,
            validation_status="ready",
            active_repr_id=new_repr.id,
            repr_version=next_version,
        )
    finally:
        # Always purge staging quarantine object (SECURITY_AND_PRIVACY.md §3.2 / §6.1)
        try:
            await storage.delete_objects([staging_key])
        except Exception as cleanup_exc:
            logger.warning(
                "staging_object_cleanup_failed",
                profile_id=str(profile_id),
                error_type=type(cleanup_exc).__name__,
            )


async def recover_pending_profile_validations(
    *,
    db: AsyncSession,
    storage: ObjectStoragePort,
    security: SecurityManager,
    settings: Settings,
    min_age_seconds: int = 300,
    batch_limit: int = 50,
    validation_backend: PersonValidationBackend | None = None,
    repr_extractor: RepresentationExtractorPort | None = None,
) -> int:
    """Recover profiles stuck in 'validating' after transient queue dispatch failures."""
    from datetime import timedelta

    cutoff = datetime.now(UTC) - timedelta(seconds=min_age_seconds)
    rows = (
        await db.execute(
            select(PersonProfile.id, PersonProfile.metadata_json)
            .where(
                PersonProfile.validation_status == "validating",
                PersonProfile.deleted_at.is_(None),
                PersonProfile.updated_at <= cutoff,
            )
            .order_by(PersonProfile.updated_at.asc())
            .limit(batch_limit)
        )
    ).all()
    await db.rollback()

    recovered = 0
    for pid, meta in rows:
        upload_id = (meta or {}).get("last_confirmed_upload_id")
        if not upload_id:
            continue
        await process_confirmed_profile_upload(
            profile_id=pid,
            upload_id=str(upload_id),
            db=db,
            storage=storage,
            security=security,
            settings=settings,
            validation_backend=validation_backend,
            repr_extractor=repr_extractor,
        )
        recovered += 1
    return recovered
