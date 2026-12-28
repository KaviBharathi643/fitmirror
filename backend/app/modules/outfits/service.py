"""Domain services for /api/v1/outfits save/promote, CRUD, comparison & T=0 deletion."""

from __future__ import annotations

import base64
import binascii
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import structlog
from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ErrorDetail, FitMirrorAPIError
from app.core.security import SecurityManager
from app.models.garments import Garment
from app.models.outfits import Outfit, OutfitItem
from app.models.privacy import AuditLog, DeletionRequest
from app.models.profiles import PersonProfile
from app.models.tryon import TryOnJob, TryOnResult
from app.modules.auth.service import run_with_deadlock_retry
from app.modules.outfits.schemas import (
    CreateOutfitRequest,
    OutfitCompareResponse,
    OutfitDeletionReceiptResponse,
    OutfitListResponse,
    OutfitOut,
    OutfitPersonMetaOut,
    OutfitSlotItemOut,
    UpdateOutfitRequest,
)
from app.modules.profiles.schemas import PageMetaOut
from app.modules.tryon.schemas import AI_DISCLOSURE_BADGE_TEXT, SignedResultUrlOut
from app.ports.job_dispatcher import JobDispatcher, JobDispatchError
from app.ports.object_storage import ObjectStorageError, ObjectStoragePort

logger = structlog.get_logger(__name__)

_VALID_SLOTS = frozenset({"upper_body", "lower_body", "outerwear"})


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _encode_outfit_cursor(created_at: datetime, outfit_id: UUID) -> str:
    payload = json.dumps({"c": created_at.isoformat(), "i": str(outfit_id)}).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii")


def _decode_outfit_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        return datetime.fromisoformat(str(data["c"])), UUID(str(data["i"]))
    except (binascii.Error, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise FitMirrorAPIError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Invalid pagination cursor.",
            details=[ErrorDetail(field="cursor", issue="Malformed pagination cursor token.")],
        ) from exc


def _saved_outfit_render_key(user_id: UUID, outfit_id: UUID) -> str:
    return f"saved/{user_id}/{outfit_id}/render.webp"


def _build_garment_snapshot(garment: Garment) -> dict[str, Any]:
    return {
        "garment_id": str(garment.id),
        "name": garment.name,
        "category": garment.category,
        "subcategory": garment.subcategory,
        "color": garment.color,
        "color_hex": garment.color_hex,
        "pattern": garment.pattern,
        "sleeve_type": garment.sleeve_type,
        "style_type": garment.style_type,
        "fit_type": garment.fit_type,
        "brand": garment.brand,
        "price_inr": str(garment.price_inr) if garment.price_inr is not None else None,
        "import_source": garment.import_source,
    }


async def _load_outfit_hydrations(
    db: AsyncSession,
    outfits: list[Outfit],
) -> tuple[dict[UUID, list[OutfitItem]], dict[UUID, PersonProfile]]:
    if not outfits:
        return {}, {}
    outfit_ids = [o.id for o in outfits]
    profile_ids = list({o.person_profile_id for o in outfits})

    item_rows = (
        await db.execute(select(OutfitItem).where(OutfitItem.outfit_id.in_(outfit_ids)))
    ).scalars().all()
    items_map: dict[UUID, list[OutfitItem]] = {}
    for row in item_rows:
        db.expunge(row)
        items_map.setdefault(row.outfit_id, []).append(row)

    profile_rows = (
        await db.execute(select(PersonProfile).where(PersonProfile.id.in_(profile_ids)))
    ).scalars().all()
    profile_map: dict[UUID, PersonProfile] = {}
    for prof in profile_rows:
        db.expunge(prof)
        profile_map[prof.id] = prof

    return items_map, profile_map


async def _serialize_outfit(
    outfit: Outfit,
    *,
    items: list[OutfitItem],
    person: PersonProfile | None,
    storage: ObjectStoragePort,
    settings: Settings,
) -> OutfitOut:
    try:
        signed = await storage.create_presigned_get(
            outfit.saved_image_s3_key,
            owner_user_id=outfit.user_id,
            expires_seconds=settings.s3_presign_preview_get_ttl_seconds,
        )
    except ObjectStorageError as exc:
        raise FitMirrorAPIError(
            status_code=503 if exc.retryable else 404,
            code="SERVICE_UNAVAILABLE" if exc.retryable else "NOT_FOUND",
            message="Saved outfit image could not be signed.",
            retryable=exc.retryable,
        ) from exc

    person_meta = (
        OutfitPersonMetaOut(
            person_profile_id=person.id,
            name=person.name,
            framing_type=person.framing_type,
            is_sample_model=person.is_sample_model,
        )
        if person is not None
        else None
    )

    slots = [
        OutfitSlotItemOut(
            slot=item.slot,
            garment_id=item.garment_id,
            snapshot=dict(item.item_snapshot_json or {}),
        )
        for item in items
    ]
    custom_clean = {
        k: v for k, v in dict(outfit.customization_json or {}).items() if k != "idempotency_key"
    }

    return OutfitOut(
        id=outfit.id,
        name=outfit.name,
        notes=outfit.notes,
        person_profile_id=outfit.person_profile_id,
        person=person_meta,
        source_result_id=outfit.source_result_id,
        saved_image_url=SignedResultUrlOut(url=signed.url, expires_at=signed.expires_at),
        ai_disclosure_badge=AI_DISCLOSURE_BADGE_TEXT,
        garment_slots=slots,
        customization=custom_clean,
        created_at=outfit.created_at,
        updated_at=outfit.updated_at,
    )


async def list_outfits(
    *,
    user_id: UUID,
    person_profile_id: UUID | None,
    q: str | None,
    cursor: str | None,
    limit: int,
    db: AsyncSession,
    storage: ObjectStoragePort,
    settings: Settings,
) -> OutfitListResponse:
    """List user's non-deleted saved outfits with keyset cursor pagination."""
    stmt = select(Outfit).where(Outfit.user_id == user_id, Outfit.deleted_at.is_(None))
    if person_profile_id is not None:
        stmt = stmt.where(Outfit.person_profile_id == person_profile_id)
    if q:
        pattern = f"%{_escape_like(q.strip())}%"
        stmt = stmt.where(
            or_(
                Outfit.name.ilike(pattern, escape="\\"),
                Outfit.notes.ilike(pattern, escape="\\"),
            )
        )

    if cursor is not None:
        cursor_dt, cursor_id = _decode_outfit_cursor(cursor)
        stmt = stmt.where(
            or_(
                Outfit.created_at < cursor_dt,
                and_(Outfit.created_at == cursor_dt, Outfit.id < cursor_id),
            )
        )

    stmt = stmt.order_by(Outfit.created_at.desc(), Outfit.id.desc()).limit(limit + 1)

    try:
        rows = list((await db.execute(stmt)).scalars().all())
        has_more = len(rows) > limit
        page_rows = rows[:limit]
        items_map, profile_map = await _load_outfit_hydrations(db, page_rows)
        for outfit in page_rows:
            db.expunge(outfit)
        await db.rollback()
    except FitMirrorAPIError:
        await db.rollback()
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("outfit_list_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Saved outfits database unavailable.",
            retryable=True,
        ) from exc

    serialized = [
        await _serialize_outfit(
            outfit,
            items=items_map.get(outfit.id, []),
            person=profile_map.get(outfit.person_profile_id),
            storage=storage,
            settings=settings,
        )
        for outfit in page_rows
    ]

    next_cursor: str | None = None
    if has_more and page_rows:
        last = page_rows[-1]
        next_cursor = _encode_outfit_cursor(last.created_at, last.id)

    return OutfitListResponse(
        items=serialized,
        page=PageMetaOut(next_cursor=next_cursor, has_more=has_more, limit=limit),
    )


async def create_outfit(
    *,
    user_id: UUID,
    payload: CreateOutfitRequest,
    idempotency_key: str | None,
    db: AsyncSession,
    security: SecurityManager,
    storage: ObjectStoragePort,
    settings: Settings,
) -> tuple[OutfitOut, bool, bool]:
    """Save a try-on result permanently by copying S3 unsaved/ -> saved/ and persisting rows.

    Returns `(outfit_out, created, idempotency_replayed)`.
    Cleans up copied S3 object cleanly if PostgreSQL persistence fails afterward.
    """
    clean_idem = idempotency_key.strip() if idempotency_key else None
    if clean_idem and len(clean_idem) > 128:
        raise FitMirrorAPIError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Idempotency-Key header cannot exceed 128 characters.",
        )

    now = datetime.now(UTC)

    try:
        # 1. Check Idempotency-Key replay/conflict first
        if clean_idem:
            existing_idem = (
                await db.execute(
                    select(Outfit).where(
                        Outfit.user_id == user_id,
                        Outfit.deleted_at.is_(None),
                        Outfit.customization_json["idempotency_key"].astext == clean_idem,
                    )
                )
            ).scalar_one_or_none()
            if existing_idem is not None:
                if (
                    existing_idem.source_result_id != payload.tryon_result_id
                    or existing_idem.name != payload.name
                    or existing_idem.notes != payload.notes
                ):
                    await db.rollback()
                    raise FitMirrorAPIError(
                        status_code=409,
                        code="IDEMPOTENCY_KEY_CONFLICT",
                        message="Idempotency-Key was already used with different outfit fields.",
                    )
                items_map, profile_map = await _load_outfit_hydrations(db, [existing_idem])
                db.expunge(existing_idem)
                await db.rollback()
                return (
                    await _serialize_outfit(
                        existing_idem,
                        items=items_map.get(existing_idem.id, []),
                        person=profile_map.get(existing_idem.person_profile_id),
                        storage=storage,
                        settings=settings,
                    ),
                    False,
                    True,
                )

        # 2. Check idempotent duplicate save of identical (user, source_result_id, name)
        dup_existing = (
            await db.execute(
                select(Outfit).where(
                    Outfit.user_id == user_id,
                    Outfit.deleted_at.is_(None),
                    Outfit.source_result_id == payload.tryon_result_id,
                    Outfit.name == payload.name,
                )
            )
        ).scalar_one_or_none()
        if dup_existing is not None:
            items_map, profile_map = await _load_outfit_hydrations(db, [dup_existing])
            db.expunge(dup_existing)
            await db.rollback()
            return (
                await _serialize_outfit(
                    dup_existing,
                    items=items_map.get(dup_existing.id, []),
                    person=profile_map.get(dup_existing.person_profile_id),
                    storage=storage,
                    settings=settings,
                ),
                False,
                False,
            )

        # 3. Validate source TryOnResult ownership, moderation & 7d non-expiry
        result_row = (
            await db.execute(
                select(TryOnResult).where(
                    TryOnResult.id == payload.tryon_result_id,
                    TryOnResult.user_id == user_id,
                    TryOnResult.deleted_at.is_(None),
                    TryOnResult.expires_at > now,
                    TryOnResult.moderation_status == "passed",
                )
            )
        ).scalar_one_or_none()
        if result_row is None:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="RESULT_NOT_FOUND_OR_EXPIRED",
                message="Try-on result was not found or has expired.",
            )

        garment = (
            await db.execute(select(Garment).where(Garment.id == result_row.garment_id))
        ).scalar_one_or_none()
        source_job = (
            await db.execute(select(TryOnJob).where(TryOnJob.id == result_row.job_id))
        ).scalar_one_or_none()

        source_key = result_row.preview_s3_key
        person_profile_id = result_row.person_profile_id
        garment_id = result_row.garment_id
        snapshot = (
            _build_garment_snapshot(garment)
            if garment is not None
            else {"garment_id": str(garment_id)}
        )
        slot_name = (
            garment.category
            if garment is not None and garment.category in _VALID_SLOTS
            else "upper_body"
        )
        custom_json = dict(source_job.customization_json or {}) if source_job is not None else {}
        if clean_idem:
            custom_json["idempotency_key"] = clean_idem
        await db.rollback()
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("outfit_create_lookup_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Saved outfits database unavailable.",
            retryable=True,
        ) from exc

    # 4. Pre-allocate outfit UUID and promote S3 unsaved/ -> saved/
    outfit_id = uuid4()
    saved_key = _saved_outfit_render_key(user_id, outfit_id)
    try:
        await storage.copy_object(source_key, saved_key, owner_user_id=user_id)
    except ObjectStorageError as exc:
        raise FitMirrorAPIError(
            status_code=503 if exc.retryable else 404,
            code="SERVICE_UNAVAILABLE" if exc.retryable else "RESULT_NOT_FOUND_OR_EXPIRED",
            message="Could not promote preview image to permanent storage.",
            retryable=exc.retryable,
        ) from exc

    # 5. Persist Outfit + OutfitItem + AuditLog; roll back S3 copy cleanly on ANY DB failure
    try:
        outfit = Outfit(
            id=outfit_id,
            user_id=user_id,
            name=payload.name,
            person_profile_id=person_profile_id,
            source_result_id=payload.tryon_result_id,
            saved_image_s3_key=saved_key,
            customization_json=custom_json,
            notes=payload.notes,
        )
        db.add(outfit)
        await db.flush()

        outfit_item = OutfitItem(
            outfit_id=outfit.id,
            user_id=user_id,
            slot=slot_name,
            garment_id=garment_id,
            item_snapshot_json=snapshot,
        )
        db.add(outfit_item)

        db.add(
            AuditLog(
                actor_user_hash=security.hash_actor_id(user_id),
                event_type="outfit.created",
                resource_type="outfit",
                resource_id=outfit.id,
                outcome="success",
                metadata_json={"source_result_id": str(payload.tryon_result_id)},
            )
        )
        await db.commit()
        await db.refresh(outfit)
        items_map, profile_map = await _load_outfit_hydrations(db, [outfit])
        db.expunge(outfit)
        await db.rollback()
    except Exception as exc:
        await db.rollback()
        try:
            await storage.delete_objects([saved_key])
        except Exception as cleanup_exc:
            logger.warning(
                "outfit_s3_rollback_cleanup_failed",
                outfit_id=str(outfit_id),
                error_type=type(cleanup_exc).__name__,
            )
        logger.error("outfit_create_persist_failed", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Failed to persist saved outfit; promoted storage copy rolled back.",
            retryable=True,
        ) from exc

    return (
        await _serialize_outfit(
            outfit,
            items=items_map.get(outfit.id, []),
            person=profile_map.get(outfit.person_profile_id),
            storage=storage,
            settings=settings,
        ),
        True,
        False,
    )


async def get_outfit(
    *,
    outfit_id: UUID,
    user_id: UUID,
    db: AsyncSession,
    storage: ObjectStoragePort,
    settings: Settings,
) -> OutfitOut:
    """Retrieve one non-deleted owned saved outfit."""
    try:
        outfit = (
            await db.execute(
                select(Outfit).where(
                    Outfit.id == outfit_id,
                    Outfit.user_id == user_id,
                    Outfit.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if outfit is None:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="NOT_FOUND",
                message="Saved outfit was not found.",
            )
        items_map, profile_map = await _load_outfit_hydrations(db, [outfit])
        db.expunge(outfit)
        await db.rollback()
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("outfit_get_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Saved outfits database unavailable.",
            retryable=True,
        ) from exc

    return await _serialize_outfit(
        outfit,
        items=items_map.get(outfit.id, []),
        person=profile_map.get(outfit.person_profile_id),
        storage=storage,
        settings=settings,
    )


async def update_outfit(
    *,
    outfit_id: UUID,
    user_id: UUID,
    payload: UpdateOutfitRequest,
    db: AsyncSession,
    security: SecurityManager,
    storage: ObjectStoragePort,
    settings: Settings,
) -> OutfitOut:
    """Update editable name and/or notes on an owned saved outfit."""
    now = datetime.now(UTC)
    provided = payload.model_fields_set

    try:
        outfit = (
            await db.execute(
                select(Outfit)
                .where(
                    Outfit.id == outfit_id,
                    Outfit.user_id == user_id,
                    Outfit.deleted_at.is_(None),
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if outfit is None:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="NOT_FOUND",
                message="Saved outfit was not found.",
            )

        if "name" in provided and payload.name is not None:
            outfit.name = payload.name
        if "notes" in provided:
            outfit.notes = payload.notes
        outfit.updated_at = now

        db.add(
            AuditLog(
                actor_user_hash=security.hash_actor_id(user_id),
                event_type="outfit.updated",
                resource_type="outfit",
                resource_id=outfit.id,
                outcome="success",
            )
        )
        await db.commit()
        await db.refresh(outfit)
        items_map, profile_map = await _load_outfit_hydrations(db, [outfit])
        db.expunge(outfit)
        await db.rollback()
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("outfit_update_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Saved outfits database unavailable.",
            retryable=True,
        ) from exc

    return await _serialize_outfit(
        outfit,
        items=items_map.get(outfit.id, []),
        person=profile_map.get(outfit.person_profile_id),
        storage=storage,
        settings=settings,
    )


async def compare_outfits(
    *,
    raw_ids: str,
    user_id: UUID,
    db: AsyncSession,
    storage: ObjectStoragePort,
    settings: Settings,
) -> OutfitCompareResponse:
    """Hydrate 1-3 owned saved outfits side by side in requested order."""
    tokens = [part.strip() for part in raw_ids.split(",") if part.strip()]
    ordered_ids: list[UUID] = []
    seen: set[UUID] = set()
    for token in tokens:
        try:
            uid = UUID(token)
        except ValueError as exc:
            raise FitMirrorAPIError(
                status_code=422,
                code="INVALID_COMPARE_COUNT",
                message="Each comparison id must be a valid UUID.",
            ) from exc
        if uid not in seen:
            seen.add(uid)
            ordered_ids.append(uid)

    if len(ordered_ids) < 1 or len(ordered_ids) > 3:
        raise FitMirrorAPIError(
            status_code=422,
            code="INVALID_COMPARE_COUNT",
            message="Outfit comparison requires between 1 and 3 unique outfit IDs.",
        )

    try:
        rows = list(
            (
                await db.execute(
                    select(Outfit).where(
                        Outfit.user_id == user_id,
                        Outfit.deleted_at.is_(None),
                        Outfit.id.in_(ordered_ids),
                    )
                )
            )
            .scalars()
            .all()
        )
        if len(rows) != len(ordered_ids):
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="ONE_OR_MORE_OUTFITS_NOT_FOUND",
                message="One or more requested outfits were not found.",
            )
        items_map, profile_map = await _load_outfit_hydrations(db, rows)
        by_id: dict[UUID, Outfit] = {}
        for row in rows:
            db.expunge(row)
            by_id[row.id] = row
        await db.rollback()
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("outfit_compare_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Saved outfits database unavailable.",
            retryable=True,
        ) from exc

    hydrated = [
        await _serialize_outfit(
            by_id[oid],
            items=items_map.get(oid, []),
            person=profile_map.get(by_id[oid].person_profile_id),
            storage=storage,
            settings=settings,
        )
        for oid in ordered_ids
    ]
    return OutfitCompareResponse(items=hydrated, count=len(hydrated))


async def request_outfit_deletion(
    *,
    outfit_id: UUID,
    user_id: UUID,
    db: AsyncSession,
    security: SecurityManager,
    settings: Settings,
    dispatcher: JobDispatcher | None = None,
) -> OutfitDeletionReceiptResponse:
    """T=0 saved outfit access revocation + 72h background deletion purge enqueue."""
    now = datetime.now(UTC)
    sla_deadline = now + timedelta(hours=settings.deletion_sla_hours)

    async def _t0_outfit_del(_attempt: int = 1) -> OutfitDeletionReceiptResponse:
        outfit = (
            await db.execute(
                select(Outfit)
                .where(
                    Outfit.id == outfit_id,
                    Outfit.user_id == user_id,
                    Outfit.deleted_at.is_(None),
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if outfit is None:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="NOT_FOUND",
                message="Saved outfit was not found.",
            )

        keys = [outfit.saved_image_s3_key] if outfit.saved_image_s3_key else []
        await db.execute(
            update(Outfit)
            .where(Outfit.id == outfit_id)
            .values(deleted_at=now, updated_at=now)
        )

        actor_hash = security.hash_actor_id(user_id)
        del_req = DeletionRequest(
            user_id=user_id,
            actor_user_hash=actor_hash,
            target_type="outfit",
            target_id=outfit_id,
            s3_keys_to_purge=keys,
            status="pending",
            requested_at=now,
            sla_deadline_at=sla_deadline,
        )
        db.add(del_req)
        await db.flush()

        db.add(
            AuditLog(
                actor_user_hash=actor_hash,
                event_type="outfit.deletion.requested",
                resource_type="deletion_request",
                resource_id=del_req.id,
                outcome="success",
                metadata_json={"outfit_id": str(outfit_id), "s3_key_count": len(keys)},
            )
        )
        await db.commit()
        return OutfitDeletionReceiptResponse(
            deletion_request_id=del_req.id,
            target_type=del_req.target_type,
            status=del_req.status,
            sla_deadline_at=del_req.sla_deadline_at,
        )

    try:
        receipt = await run_with_deadlock_retry(db, _t0_outfit_del)
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("outfit_deletion_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Saved outfit deletion database unavailable.",
            retryable=True,
        ) from exc

    if dispatcher is not None:
        try:
            await dispatcher.enqueue_deletion_purge(receipt.deletion_request_id)
        except (JobDispatchError, Exception) as exc:
            logger.warning(
                "outfit_deletion_dispatch_deferred_to_sweep",
                deletion_request_id=str(receipt.deletion_request_id),
                error_type=type(exc).__name__,
            )

    return receipt
