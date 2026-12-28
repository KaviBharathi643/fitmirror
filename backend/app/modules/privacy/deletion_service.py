"""72-hour permanent deletion purge state machine, 7-day preview sweep, and SLA monitor.

Implements SECURITY_AND_PRIVACY.md §6.2 & DATABASE_SCHEMA.md §4.5:
- SLA deadline starts from synchronous T=0 requested_at (+72 hours).
- Stage 1 (S3): Batch DeleteObjects across chunks of <= 1000 keys.
  Any partial S3 failure marks status='failed_retry' with ONLY failed keys retained
  in deletion_requests.s3_keys_to_purge (never marks 's3_purged' or 'completed').
- Stage 2 (Checkpoint): On 0 S3 failures, sets status='s3_purged', s3_purged_at=NOW(),
  and clears s3_keys_to_purge=[] (zero path leakage), making worker crashes safe.
- Stage 3 (PostgreSQL): Hard-deletes owned PII rows in leaf-to-root order, sets
  status='completed', completed_at=NOW(), and keeps kms_shredded_at=NULL (pending
  TQ-013 KMS spike). Preserves non-PII deletion_requests & audit_logs tombstones.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

import structlog
from sqlalchemy import delete, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import SecurityManager
from app.models.auth import (
    RefreshToken,
    RevokedAccessToken,
    User,
    UserIdentity,
    UserPreference,
)
from app.models.garments import Garment, GarmentAsset, WardrobeItem
from app.models.outfits import Outfit, OutfitItem
from app.models.privacy import AuditLog, ConsentRecord, DeletionRequest
from app.models.profiles import PersonProfile, PersonRepresentation
from app.models.tryon import GenerationCache, TryOnJob, TryOnResult
from app.ports.object_storage import ObjectStoragePort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class DeletionExecutionSummary:
    """Outcome of a single idempotent deletion purge attempt."""

    deletion_request_id: UUID
    status: str
    already_completed: bool = False
    deleted_s3_count: int = 0
    failed_s3_count: int = 0


@dataclass(frozen=True, slots=True)
class SlaAlertReport:
    """Monitoring summary of pending deletions approaching or breaching 72h SLA."""

    breached_ids: list[UUID] = field(default_factory=list)
    approaching_ids: list[UUID] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class SweepSummary:
    """Outcome of the hourly deletion recovery sweep."""

    processed_count: int
    completed_count: int
    retry_count: int
    sla_alerts: SlaAlertReport


@dataclass(frozen=True, slots=True)
class PreviewSweepSummary:
    """Outcome of the 7-day unsaved preview expiry sweep."""

    scanned_count: int
    purged_count: int
    failed_s3_count: int


async def _collect_account_s3_keys(db: AsyncSession, user_id: UUID) -> list[str]:
    """Re-inventory any remaining S3 object keys owned by a target user."""
    keys: list[str] = []

    profile_keys = (
        await db.execute(
            select(PersonProfile.original_s3_key).where(
                PersonProfile.user_id == user_id,
                PersonProfile.original_s3_key.is_not(None),
            )
        )
    ).scalars().all()
    keys.extend(str(k) for k in profile_keys if k)

    repr_rows = (
        await db.execute(
            select(
                PersonRepresentation.canonical_s3_key,
                PersonRepresentation.canonical_alt_s3_key,
                PersonRepresentation.pose_keypoints_s3_key,
                PersonRepresentation.silhouette_mask_s3_key,
                PersonRepresentation.face_mask_s3_key,
            )
            .join(PersonProfile, PersonRepresentation.person_profile_id == PersonProfile.id)
            .where(PersonProfile.user_id == user_id)
        )
    ).all()
    for row in repr_rows:
        keys.extend(str(col) for col in row if col)

    asset_keys = (
        await db.execute(
            select(GarmentAsset.s3_key)
            .join(Garment, GarmentAsset.garment_id == Garment.id)
            .where(Garment.owner_user_id == user_id)
        )
    ).scalars().all()
    keys.extend(str(k) for k in asset_keys if k)

    preview_keys = (
        await db.execute(select(TryOnResult.preview_s3_key).where(TryOnResult.user_id == user_id))
    ).scalars().all()
    keys.extend(str(k) for k in preview_keys if k)

    outfit_keys = (
        await db.execute(select(Outfit.saved_image_s3_key).where(Outfit.user_id == user_id))
    ).scalars().all()
    keys.extend(str(k) for k in outfit_keys if k)

    return keys


async def _collect_target_s3_keys(
    db: AsyncSession, *, target_type: str, target_id: UUID, user_id: UUID | None
) -> list[str]:
    if target_type == "account":
        uid = user_id or target_id
        return await _collect_account_s3_keys(db, uid)
    if target_type == "person_profile":
        keys: list[str] = []
        orig = (
            await db.execute(
                select(PersonProfile.original_s3_key).where(PersonProfile.id == target_id)
            )
        ).scalar_one_or_none()
        if orig:
            keys.append(str(orig))
        repr_rows = (
            await db.execute(
                select(
                    PersonRepresentation.canonical_s3_key,
                    PersonRepresentation.canonical_alt_s3_key,
                    PersonRepresentation.pose_keypoints_s3_key,
                    PersonRepresentation.silhouette_mask_s3_key,
                    PersonRepresentation.face_mask_s3_key,
                ).where(PersonRepresentation.person_profile_id == target_id)
            )
        ).all()
        for row in repr_rows:
            keys.extend(str(col) for col in row if col)
        return keys
    if target_type == "garment":
        rows = (
            await db.execute(
                select(GarmentAsset.s3_key).where(GarmentAsset.garment_id == target_id)
            )
        ).scalars().all()
        return [str(k) for k in rows if k]
    if target_type == "outfit":
        key = (
            await db.execute(select(Outfit.saved_image_s3_key).where(Outfit.id == target_id))
        ).scalar_one_or_none()
        return [str(key)] if key else []
    if target_type == "tryon_result":
        key = (
            await db.execute(
                select(TryOnResult.preview_s3_key).where(TryOnResult.id == target_id)
            )
        ).scalar_one_or_none()
        return [str(key)] if key else []
    return []


async def _hard_delete_account_pii(db: AsyncSession, target_uid: UUID) -> None:
    """Hard-delete owned PII & session tables in strict leaf-to-root dependency order."""
    await db.execute(delete(GenerationCache).where(GenerationCache.user_id == target_uid))
    await db.execute(delete(OutfitItem).where(OutfitItem.user_id == target_uid))
    await db.execute(delete(Outfit).where(Outfit.user_id == target_uid))
    await db.execute(delete(TryOnResult).where(TryOnResult.user_id == target_uid))
    await db.execute(delete(TryOnJob).where(TryOnJob.user_id == target_uid))
    await db.execute(delete(WardrobeItem).where(WardrobeItem.user_id == target_uid))

    owned_garment_ids = select(Garment.id).where(
        Garment.owner_user_id == target_uid,
        Garment.is_system_catalog.is_(False),
    )
    await db.execute(delete(GarmentAsset).where(GarmentAsset.garment_id.in_(owned_garment_ids)))
    await db.execute(
        delete(Garment).where(
            Garment.owner_user_id == target_uid,
            Garment.is_system_catalog.is_(False),
        )
    )

    owned_profile_ids = select(PersonProfile.id).where(
        PersonProfile.user_id == target_uid,
        PersonProfile.is_sample_model.is_(False),
    )
    await db.execute(
        delete(PersonRepresentation).where(
            PersonRepresentation.person_profile_id.in_(owned_profile_ids)
        )
    )
    await db.execute(
        delete(PersonProfile).where(
            PersonProfile.user_id == target_uid,
            PersonProfile.is_sample_model.is_(False),
        )
    )

    await db.execute(delete(ConsentRecord).where(ConsentRecord.user_id == target_uid))
    await db.execute(delete(RevokedAccessToken).where(RevokedAccessToken.user_id == target_uid))
    await db.execute(delete(RefreshToken).where(RefreshToken.user_id == target_uid))
    await db.execute(delete(UserIdentity).where(UserIdentity.user_id == target_uid))
    await db.execute(delete(UserPreference).where(UserPreference.user_id == target_uid))
    await db.execute(delete(User).where(User.id == target_uid))


async def execute_deletion_purge(
    *,
    deletion_request_id: UUID,
    db: AsyncSession,
    storage: ObjectStoragePort,
) -> DeletionExecutionSummary:
    """Idempotently execute Layer 1 S3 purge and Layer 3 PostgreSQL PII deletion."""
    row = (
        await db.execute(
            select(DeletionRequest)
            .where(DeletionRequest.id == deletion_request_id)
            .with_for_update()
        )
    ).scalar_one_or_none()

    if row is None:
        await db.rollback()
        return DeletionExecutionSummary(
            deletion_request_id=deletion_request_id,
            status="not_found",
        )

    if row.status == "completed":
        await db.rollback()
        return DeletionExecutionSummary(
            deletion_request_id=deletion_request_id,
            status="completed",
            already_completed=True,
        )

    target_type = row.target_type
    target_id = row.target_id
    user_id = row.user_id
    actor_hash = row.actor_user_hash
    current_status = row.status
    stored_keys = [str(k) for k in (row.s3_keys_to_purge or []) if k]

    deleted_s3_count = 0

    # Stage 1: S3 object purge (skipped on resume if already checkpointed as 's3_purged')
    if current_status in ("pending", "failed_retry"):
        live_keys = await _collect_target_s3_keys(
            db, target_type=target_type, target_id=target_id, user_id=user_id
        )
        all_keys = list(dict.fromkeys([*stored_keys, *live_keys]))

        batch_res = await storage.delete_objects(all_keys)
        deleted_s3_count = len(batch_res.deleted_keys)

        if not batch_res.all_succeeded:
            remaining_keys = [item.object_key for item in batch_res.failed_items]
            await db.execute(
                update(DeletionRequest)
                .where(DeletionRequest.id == deletion_request_id)
                .values(
                    status="failed_retry",
                    s3_keys_to_purge=remaining_keys,
                    s3_purged_at=None,
                )
            )
            db.add(
                AuditLog(
                    actor_user_hash=actor_hash,
                    event_type="deletion.s3_partial_failure",
                    resource_type="deletion_request",
                    resource_id=deletion_request_id,
                    outcome="error",
                    metadata_json={
                        "deleted_count": deleted_s3_count,
                        "failed_count": len(remaining_keys),
                    },
                )
            )
            await db.commit()
            logger.warning(
                "deletion_s3_partial_failure",
                deletion_request_id=str(deletion_request_id),
                deleted_count=deleted_s3_count,
                failed_count=len(remaining_keys),
            )
            return DeletionExecutionSummary(
                deletion_request_id=deletion_request_id,
                status="failed_retry",
                deleted_s3_count=deleted_s3_count,
                failed_s3_count=len(remaining_keys),
            )

        # Checkpoint Layer 1 complete: scrub s3_keys_to_purge immediately
        now = datetime.now(UTC)
        await db.execute(
            update(DeletionRequest)
            .where(DeletionRequest.id == deletion_request_id)
            .values(
                status="s3_purged",
                s3_purged_at=now,
                s3_keys_to_purge=[],
            )
        )
        await db.commit()

        # Re-acquire lock cleanly for Stage 2 DB purge
        locked_after = (
            await db.execute(
                select(DeletionRequest)
                .where(DeletionRequest.id == deletion_request_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if locked_after is None or locked_after.status == "completed":
            await db.rollback()
            return DeletionExecutionSummary(
                deletion_request_id=deletion_request_id,
                status="completed",
                already_completed=True,
                deleted_s3_count=deleted_s3_count,
            )

    # Stage 2: PostgreSQL primary PII purge (runs only after S3 purge checkpointed)
    try:
        if target_type == "account":
            target_uid = user_id or target_id
            await _hard_delete_account_pii(db, target_uid)
        elif target_type == "person_profile":
            await db.execute(
                delete(PersonProfile).where(
                    PersonProfile.id == target_id,
                    PersonProfile.is_sample_model.is_(False),
                )
            )
        elif target_type == "garment":
            await db.execute(
                delete(Garment).where(
                    Garment.id == target_id,
                    Garment.is_system_catalog.is_(False),
                )
            )
        elif target_type == "outfit":
            await db.execute(delete(Outfit).where(Outfit.id == target_id))
        elif target_type == "tryon_result":
            await db.execute(delete(TryOnResult).where(TryOnResult.id == target_id))

        completed_now = datetime.now(UTC)
        await db.execute(
            update(DeletionRequest)
            .where(DeletionRequest.id == deletion_request_id)
            .values(
                status="completed",
                completed_at=completed_now,
                s3_keys_to_purge=[],
            )
        )
        db.add(
            AuditLog(
                actor_user_hash=actor_hash,
                event_type="deletion.completed",
                resource_type="deletion_request",
                resource_id=deletion_request_id,
                outcome="success",
                metadata_json={
                    "target_type": target_type,
                    "deleted_s3_count": deleted_s3_count,
                },
            )
        )
        await db.commit()
        logger.info(
            "deletion_purge_completed",
            deletion_request_id=str(deletion_request_id),
            target_type=target_type,
            deleted_s3_count=deleted_s3_count,
        )
        return DeletionExecutionSummary(
            deletion_request_id=deletion_request_id,
            status="completed",
            deleted_s3_count=deleted_s3_count,
        )
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.error(
            "deletion_db_purge_failed",
            deletion_request_id=str(deletion_request_id),
            error_type=type(exc).__name__,
        )
        raise


async def check_deletion_sla_breaches(
    *,
    db: AsyncSession,
    settings: Settings,
    now: datetime | None = None,
) -> SlaAlertReport:
    """Detect pending deletions within 12h of SLA deadline or past 72h limit."""
    current = now or datetime.now(UTC)
    alert_cutoff = current + timedelta(hours=settings.deletion_sla_alert_threshold_hours)

    rows = (
        await db.execute(
            select(DeletionRequest.id, DeletionRequest.sla_deadline_at).where(
                DeletionRequest.status.in_(("pending", "s3_purged", "failed_retry")),
                DeletionRequest.sla_deadline_at <= alert_cutoff,
            )
        )
    ).all()
    await db.rollback()

    breached: list[UUID] = []
    approaching: list[UUID] = []
    for req_id, deadline in rows:
        if deadline <= current:
            breached.append(req_id)
        else:
            approaching.append(req_id)

    if breached:
        logger.error(
            "deletion_sla_breached",
            breached_count=len(breached),
            deletion_request_ids=[str(i) for i in breached],
        )
    if approaching:
        logger.warning(
            "deletion_sla_approaching",
            approaching_count=len(approaching),
            deletion_request_ids=[str(i) for i in approaching],
        )

    return SlaAlertReport(breached_ids=breached, approaching_ids=approaching)


async def run_hourly_deletion_recovery_sweep(
    *,
    db: AsyncSession,
    storage: ObjectStoragePort,
    settings: Settings,
    batch_limit: int = 100,
) -> SweepSummary:
    """Recover deferred/failed/crashed deletion requests and evaluate SLA alerts."""
    pending_ids = (
        await db.execute(
            select(DeletionRequest.id)
            .where(DeletionRequest.status.in_(("pending", "s3_purged", "failed_retry")))
            .order_by(DeletionRequest.requested_at.asc())
            .limit(batch_limit)
        )
    ).scalars().all()
    await db.rollback()

    completed = 0
    retries = 0
    for req_id in pending_ids:
        try:
            outcome = await execute_deletion_purge(
                deletion_request_id=req_id,
                db=db,
                storage=storage,
            )
            if outcome.status == "completed":
                completed += 1
            else:
                retries += 1
        except Exception as exc:
            await db.rollback()
            retries += 1
            logger.error(
                "hourly_sweep_item_error",
                deletion_request_id=str(req_id),
                error_type=type(exc).__name__,
            )

    alerts = await check_deletion_sla_breaches(db=db, settings=settings)
    return SweepSummary(
        processed_count=len(pending_ids),
        completed_count=completed,
        retry_count=retries,
        sla_alerts=alerts,
    )


async def run_unsaved_preview_expiry_sweep(
    *,
    db: AsyncSession,
    storage: ObjectStoragePort,
    security: SecurityManager,
    batch_limit: int = 100,
) -> PreviewSweepSummary:
    """Delete expired unsaved try-on previews (>7d) from S3 then PostgreSQL."""
    now = datetime.now(UTC)
    expired_rows = (
        await db.execute(
            select(TryOnResult.id, TryOnResult.preview_s3_key)
            .where(TryOnResult.expires_at <= now, TryOnResult.deleted_at.is_(None))
            .order_by(TryOnResult.expires_at.asc())
            .limit(batch_limit)
            .with_for_update(skip_locked=True)
        )
    ).all()

    if not expired_rows:
        await db.rollback()
        return PreviewSweepSummary(scanned_count=0, purged_count=0, failed_s3_count=0)

    keys = [str(key) for _, key in expired_rows if key]
    batch_res = await storage.delete_objects(keys)
    failed_key_set = {item.object_key for item in batch_res.failed_items}

    purged_ids = [
        res_id for res_id, key in expired_rows if not key or str(key) not in failed_key_set
    ]

    if purged_ids:
        await db.execute(delete(TryOnResult).where(TryOnResult.id.in_(purged_ids)))

    db.add(
        AuditLog(
            actor_user_hash=security.hash_actor_id(UUID(int=0)),
            event_type="preview.expired_purged",
            resource_type="tryon_result",
            outcome="success" if not failed_key_set else "error",
            metadata_json={
                "scanned_count": len(expired_rows),
                "purged_count": len(purged_ids),
                "failed_s3_count": len(failed_key_set),
            },
        )
    )
    await db.commit()

    return PreviewSweepSummary(
        scanned_count=len(expired_rows),
        purged_count=len(purged_ids),
        failed_s3_count=len(failed_key_set),
    )
