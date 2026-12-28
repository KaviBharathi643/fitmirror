"""Service logic for user profile, preferences, and T=0 account deletion."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

import structlog
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import FitMirrorAPIError
from app.core.security import SecurityManager
from app.models.auth import RefreshToken, User, UserIdentity, UserPreference
from app.models.garments import Garment, GarmentAsset, WardrobeItem
from app.models.outfits import Outfit
from app.models.privacy import AuditLog, DeletionRequest
from app.models.profiles import PersonProfile, PersonRepresentation
from app.models.tryon import TryOnResult
from app.modules.auth.service import run_with_deadlock_retry
from app.modules.users.schemas import (
    DeletionReceiptResponse,
    DeletionStatusResponse,
    UpdateUserMeRequest,
    UserCountsOut,
    UserMeResponse,
    UserPreferencesOut,
)
from app.ports.job_dispatcher import JobDispatcher, JobDispatchError

logger = structlog.get_logger(__name__)

BACKUP_DISCLOSURE_TEXT = (
    "Primary storage and database records purge within 72 hours; immutable encrypted "
    "database backups expire automatically on their rolling retention schedule."
)


async def _build_user_me_response(*, user_id: UUID, db: AsyncSession) -> UserMeResponse:
    user = (
        await db.execute(
            select(User).where(User.id == user_id, User.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if user is None:
        raise FitMirrorAPIError(
            status_code=401,
            code="AUTH_ACCOUNT_DELETED",
            message="Account no longer exists.",
        )

    email = (
        await db.execute(
            select(UserIdentity.identifier).where(
                UserIdentity.user_id == user_id,
                UserIdentity.provider == "password",
            )
        )
    ).scalar_one_or_none()

    pref = (
        await db.execute(select(UserPreference).where(UserPreference.user_id == user_id))
    ).scalar_one_or_none()
    if pref is None:
        pref = UserPreference(user_id=user_id)
        db.add(pref)
        await db.commit()
        await db.refresh(pref)

    saved_outfits_count = int(
        (
            await db.scalar(
                select(func.count())
                .select_from(Outfit)
                .where(Outfit.user_id == user_id, Outfit.deleted_at.is_(None))
            )
        )
        or 0
    )
    wardrobe_count = int(
        (
            await db.scalar(
                select(func.count())
                .select_from(WardrobeItem)
                .where(WardrobeItem.user_id == user_id)
            )
        )
        or 0
    )
    profiles_count = int(
        (
            await db.scalar(
                select(func.count())
                .select_from(PersonProfile)
                .where(
                    PersonProfile.user_id == user_id,
                    PersonProfile.is_sample_model.is_(False),
                    PersonProfile.deleted_at.is_(None),
                )
            )
        )
        or 0
    )
    response = UserMeResponse(
        id=user.id,
        display_name=user.display_name,
        email=str(email) if email is not None else None,
        role=user.role,
        is_adult_confirmed=user.is_adult_confirmed,
        account_status=user.account_status,
        created_at=user.created_at,
        preferences=UserPreferencesOut(
            location=pref.location,
            preferred_categories=list(pref.preferred_categories),
            preferred_styles=list(pref.preferred_styles),
            theme=pref.theme,
            image_privacy_mode=pref.image_privacy_mode,
            show_ai_badges=pref.show_ai_badges,
            updated_at=pref.updated_at,
        ),
        counts=UserCountsOut(
            saved_outfits_count=saved_outfits_count,
            wardrobe_count=wardrobe_count,
            profiles_count=profiles_count,
        ),
    )
    await db.rollback()
    return response


async def get_user_me(*, user_id: UUID, db: AsyncSession) -> UserMeResponse:
    """Return authenticated user details, preferences, and active resource counts."""
    try:
        return await _build_user_me_response(user_id=user_id, db=db)
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("users_me_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="User service database unavailable.",
            retryable=True,
        ) from exc


async def update_user_me(
    *,
    user_id: UUID,
    payload: UpdateUserMeRequest,
    db: AsyncSession,
    security: SecurityManager,
) -> UserMeResponse:
    """Update authenticated user's display_name and/or user_preferences."""
    now = datetime.now(UTC)
    try:
        user = (
            await db.execute(
                select(User)
                .where(User.id == user_id, User.deleted_at.is_(None))
                .with_for_update()
            )
        ).scalar_one_or_none()
        if user is None:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=401,
                code="AUTH_ACCOUNT_DELETED",
                message="Account no longer exists.",
            )

        if "display_name" in payload.model_fields_set and payload.display_name is not None:
            user.display_name = payload.display_name
            user.updated_at = now

        if payload.preferences is not None:
            pref = (
                await db.execute(
                    select(UserPreference)
                    .where(UserPreference.user_id == user_id)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if pref is None:
                pref = UserPreference(user_id=user_id)
                db.add(pref)

            pref_patch = payload.preferences
            fields = pref_patch.model_fields_set
            if "location" in fields:
                pref.location = pref_patch.location
            if "preferred_categories" in fields and pref_patch.preferred_categories is not None:
                pref.preferred_categories = pref_patch.preferred_categories
            if "preferred_styles" in fields and pref_patch.preferred_styles is not None:
                pref.preferred_styles = pref_patch.preferred_styles
            if "theme" in fields and pref_patch.theme is not None:
                pref.theme = pref_patch.theme
            if "image_privacy_mode" in fields and pref_patch.image_privacy_mode is not None:
                pref.image_privacy_mode = pref_patch.image_privacy_mode
            if "show_ai_badges" in fields and pref_patch.show_ai_badges is not None:
                pref.show_ai_badges = pref_patch.show_ai_badges
            pref.updated_at = now

        db.add(
            AuditLog(
                actor_user_hash=security.hash_actor_id(user_id),
                event_type="user.profile.updated",
                resource_type="user",
                resource_id=user_id,
                outcome="success",
            )
        )
        await db.commit()
        return await _build_user_me_response(user_id=user_id, db=db)
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("users_me_update_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="User service database unavailable.",
            retryable=True,
        ) from exc


async def request_account_deletion(
    *,
    user_id: UUID,
    db: AsyncSession,
    security: SecurityManager,
    dispatcher: JobDispatcher | None = None,
) -> DeletionReceiptResponse:
    """Execute T=0 permanent deletion: immediate token revocation + 72h SLA receipt."""

    async def _t0_delete_txn(_: int) -> DeletionReceiptResponse:
        now = datetime.now(UTC)
        sla_deadline = now + timedelta(hours=72)

        # Canonical lock order FIRST: exclusive lock on users
        user = (
            await db.execute(
                select(User)
                .where(User.id == user_id, User.deleted_at.is_(None))
                .with_for_update()
            )
        ).scalar_one_or_none()
        if user is None or user.account_status == "pending_deletion":
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=401,
                code="AUTH_ACCOUNT_DELETED",
                message="Account deletion is already in progress or complete.",
            )

        # Immediate global revocation & pending_deletion marker
        await db.execute(
            update(User)
            .where(User.id == user_id)
            .values(
                account_status="pending_deletion",
                deleted_at=now,
                token_version=User.token_version + 1,
                tokens_valid_after=text("clock_timestamp()"),
                updated_at=now,
            )
        )
        await db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )

        # Soft-delete user-owned entities immediately so APIs stop serving them
        await db.execute(
            update(PersonProfile)
            .where(PersonProfile.user_id == user_id, PersonProfile.deleted_at.is_(None))
            .values(deleted_at=now, updated_at=now)
        )
        await db.execute(
            update(Garment)
            .where(Garment.owner_user_id == user_id, Garment.deleted_at.is_(None))
            .values(deleted_at=now, updated_at=now)
        )
        await db.execute(
            update(TryOnResult)
            .where(TryOnResult.user_id == user_id, TryOnResult.deleted_at.is_(None))
            .values(deleted_at=now)
        )
        await db.execute(
            update(Outfit)
            .where(Outfit.user_id == user_id, Outfit.deleted_at.is_(None))
            .values(deleted_at=now, updated_at=now)
        )

        # Inventory owned S3 keys for the 72h purge queue
        s3_keys: list[str] = []

        profile_keys = (
            await db.execute(
                select(PersonProfile.original_s3_key).where(
                    PersonProfile.user_id == user_id,
                    PersonProfile.original_s3_key.is_not(None),
                )
            )
        ).scalars().all()
        s3_keys.extend(str(k) for k in profile_keys if k)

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
            s3_keys.extend(str(col) for col in row if col)

        garment_asset_keys = (
            await db.execute(
                select(GarmentAsset.s3_key)
                .join(Garment, GarmentAsset.garment_id == Garment.id)
                .where(Garment.owner_user_id == user_id)
            )
        ).scalars().all()
        s3_keys.extend(str(k) for k in garment_asset_keys if k)

        preview_keys = (
            await db.execute(
                select(TryOnResult.preview_s3_key).where(TryOnResult.user_id == user_id)
            )
        ).scalars().all()
        s3_keys.extend(str(k) for k in preview_keys if k)

        outfit_keys = (
            await db.execute(select(Outfit.saved_image_s3_key).where(Outfit.user_id == user_id))
        ).scalars().all()
        s3_keys.extend(str(k) for k in outfit_keys if k)

        unique_s3_keys = sorted(set(s3_keys))
        actor_hash = security.hash_actor_id(user_id)

        deletion_req = DeletionRequest(
            user_id=user_id,
            actor_user_hash=actor_hash,
            target_type="account",
            target_id=user_id,
            s3_keys_to_purge=unique_s3_keys,
            status="pending",
            requested_at=now,
            sla_deadline_at=sla_deadline,
        )
        db.add(deletion_req)
        await db.flush()

        db.add(
            AuditLog(
                actor_user_hash=actor_hash,
                event_type="account.deletion.requested",
                resource_type="deletion_request",
                resource_id=deletion_req.id,
                outcome="success",
                metadata_json={"s3_key_count": len(unique_s3_keys)},
            )
        )
        await db.commit()

        return DeletionReceiptResponse(
            deletion_request_id=deletion_req.id,
            target_type=deletion_req.target_type,
            status=deletion_req.status,
            sla_deadline_at=deletion_req.sla_deadline_at,
            backup_disclosure=BACKUP_DISCLOSURE_TEXT,
        )

    try:
        receipt = await run_with_deadlock_retry(db, _t0_delete_txn)
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("account_deletion_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Deletion service database unavailable.",
            retryable=True,
        ) from exc

    # Enqueue ONLY after ACID commit so workers never read uncommitted deletion requests.
    # If queue dispatch fails temporarily, return 202 and rely on hourly recovery sweep.
    if dispatcher is not None:
        try:
            await dispatcher.enqueue_deletion_purge(receipt.deletion_request_id)
        except (JobDispatchError, Exception) as exc:
            logger.warning(
                "deletion_dispatch_deferred_to_sweep",
                deletion_request_id=str(receipt.deletion_request_id),
                error_type=type(exc).__name__,
            )

    return receipt


async def get_deletion_status(
    *,
    deletion_id: UUID,
    user_id: UUID,
    db: AsyncSession,
) -> DeletionStatusResponse:
    """Return deletion SLA status strictly scoped to the owning user."""
    try:
        req = (
            await db.execute(
                select(DeletionRequest).where(
                    DeletionRequest.id == deletion_id,
                    DeletionRequest.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        response = (
            DeletionStatusResponse(
                deletion_request_id=req.id,
                target_type=req.target_type,
                target_id=req.target_id,
                status=req.status,
                requested_at=req.requested_at,
                sla_deadline_at=req.sla_deadline_at,
                s3_purged_at=req.s3_purged_at,
                kms_shredded_at=req.kms_shredded_at,
                completed_at=req.completed_at,
            )
            if req is not None
            else None
        )
        await db.rollback()
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("deletion_status_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Deletion service database unavailable.",
            retryable=True,
        ) from exc

    if response is None:
        raise FitMirrorAPIError(
            status_code=404,
            code="NOT_FOUND",
            message="Deletion request was not found.",
        )

    return response
