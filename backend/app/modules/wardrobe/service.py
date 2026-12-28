"""Domain services for /api/v1/wardrobe listing, idempotent pinning, and unpinning."""

from __future__ import annotations

import base64
import binascii
import json
from datetime import UTC, datetime
from uuid import UUID

import structlog
from sqlalchemy import and_, delete, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ErrorDetail, FitMirrorAPIError
from app.core.security import SecurityManager
from app.models.garments import Garment, GarmentAsset, WardrobeItem
from app.models.privacy import AuditLog
from app.modules.garments.schemas import GarmentCategory
from app.modules.garments.service import serialize_garment
from app.modules.profiles.schemas import PageMetaOut
from app.modules.wardrobe.schemas import WardrobeItemOut, WardrobeListResponse
from app.ports.object_storage import ObjectStoragePort

logger = structlog.get_logger(__name__)

_ASSET_ROLE_PRIORITY = {
    "isolated_clean": 0,
    "sanitized_original": 1,
    "thumbnail": 2,
    "segmentation_mask": 3,
}


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _encode_wardrobe_cursor(added_at: datetime, garment_id: UUID) -> str:
    payload = json.dumps({"a": added_at.isoformat(), "g": str(garment_id)}).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii")


def _decode_wardrobe_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        return datetime.fromisoformat(str(data["a"])), UUID(str(data["g"]))
    except (binascii.Error, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise FitMirrorAPIError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Invalid pagination cursor.",
            details=[ErrorDetail(field="cursor", issue="Malformed pagination cursor token.")],
        ) from exc


def _tryon_status_label(garment: Garment) -> str:
    if garment.is_tryon_supported:
        return "Available for virtual try-on"
    return "Unavailable for virtual try-on"


async def _load_garment_assets(
    db: AsyncSession,
    garment_ids: list[UUID],
) -> dict[UUID, list[GarmentAsset]]:
    if not garment_ids:
        return {}
    rows = (
        (await db.execute(select(GarmentAsset).where(GarmentAsset.garment_id.in_(garment_ids))))
        .scalars()
        .all()
    )
    grouped: dict[UUID, list[GarmentAsset]] = {}
    for asset in rows:
        db.expunge(asset)
        grouped.setdefault(asset.garment_id, []).append(asset)
    for asset_list in grouped.values():
        asset_list.sort(key=lambda item: _ASSET_ROLE_PRIORITY.get(item.asset_role, 99))
    return grouped


async def list_wardrobe_items(
    *,
    user_id: UUID,
    q: str | None,
    category: GarmentCategory | None,
    color: str | None,
    tryon_supported: bool | None,
    cursor: str | None,
    limit: int,
    db: AsyncSession,
    storage: ObjectStoragePort,
    settings: Settings,
) -> WardrobeListResponse:
    """List user's pinned wardrobe garments with filters and keyset pagination."""
    stmt = (
        select(WardrobeItem, Garment)
        .join(Garment, WardrobeItem.garment_id == Garment.id)
        .where(
            WardrobeItem.user_id == user_id,
            Garment.deleted_at.is_(None),
            or_(Garment.is_system_catalog.is_(True), Garment.owner_user_id == user_id),
        )
    )

    if q:
        pattern = f"%{_escape_like(q.strip())}%"
        stmt = stmt.where(
            or_(
                Garment.name.ilike(pattern, escape="\\"),
                Garment.brand.ilike(pattern, escape="\\"),
                Garment.subcategory.ilike(pattern, escape="\\"),
                Garment.color.ilike(pattern, escape="\\"),
            )
        )
    if category is not None:
        stmt = stmt.where(Garment.category == category)
    if color is not None:
        stmt = stmt.where(Garment.color.ilike(f"%{_escape_like(color.strip())}%", escape="\\"))
    if tryon_supported is not None:
        stmt = stmt.where(Garment.is_tryon_supported.is_(tryon_supported))

    if cursor is not None:
        cursor_added_at, cursor_garment_id = _decode_wardrobe_cursor(cursor)
        stmt = stmt.where(
            or_(
                WardrobeItem.added_at < cursor_added_at,
                and_(
                    WardrobeItem.added_at == cursor_added_at,
                    WardrobeItem.garment_id < cursor_garment_id,
                ),
            )
        )

    stmt = stmt.order_by(WardrobeItem.added_at.desc(), WardrobeItem.garment_id.desc()).limit(
        limit + 1
    )

    try:
        rows = list((await db.execute(stmt)).all())
        has_more = len(rows) > limit
        page_rows = rows[:limit]
        garment_ids = [garment.id for _, garment in page_rows]
        assets_map = await _load_garment_assets(db, garment_ids)
        for wardrobe_row, garment in page_rows:
            db.expunge(wardrobe_row)
            db.expunge(garment)
        await db.rollback()
    except FitMirrorAPIError:
        await db.rollback()
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("wardrobe_list_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Wardrobe database unavailable.",
            retryable=True,
        ) from exc

    items: list[WardrobeItemOut] = []
    for wardrobe_row, garment in page_rows:
        serialized_garment = await serialize_garment(
            garment,
            assets=assets_map.get(garment.id, []),
            in_wardrobe=True,
            storage=storage,
            settings=settings,
        )
        items.append(
            WardrobeItemOut(
                garment_id=garment.id,
                added_at=wardrobe_row.added_at,
                tryon_status_label=_tryon_status_label(garment),
                garment=serialized_garment,
            )
        )

    next_cursor: str | None = None
    if has_more and page_rows:
        last_wardrobe, last_garment = page_rows[-1]
        next_cursor = _encode_wardrobe_cursor(last_wardrobe.added_at, last_garment.id)

    return WardrobeListResponse(
        items=items,
        page=PageMetaOut(next_cursor=next_cursor, has_more=has_more, limit=limit),
    )


async def add_to_wardrobe(
    *,
    user_id: UUID,
    garment_id: UUID,
    db: AsyncSession,
    security: SecurityManager,
    storage: ObjectStoragePort,
    settings: Settings,
) -> tuple[WardrobeItemOut, bool]:
    """Idempotently pin a catalog or user-owned garment into My Wardrobe."""
    now = datetime.now(UTC)

    try:
        garment = (
            await db.execute(
                select(Garment).where(
                    Garment.id == garment_id,
                    Garment.deleted_at.is_(None),
                    or_(Garment.is_system_catalog.is_(True), Garment.owner_user_id == user_id),
                )
            )
        ).scalar_one_or_none()

        if garment is None:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="NOT_FOUND",
                message="Garment was not found.",
            )
        if garment.extraction_status == "rejected":
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=409,
                code="GARMENT_REJECTED",
                message="Rejected garments cannot be added to your wardrobe.",
            )
        if not garment.is_system_catalog and garment.extraction_status in (
            "pending_upload",
            "processing",
        ):
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=409,
                code="GARMENT_NOT_READY",
                message="Garment upload and sanitization must finish before adding to wardrobe.",
            )

        stmt = (
            pg_insert(WardrobeItem)
            .values(user_id=user_id, garment_id=garment_id, added_at=now)
            .on_conflict_do_nothing(index_elements=["user_id", "garment_id"])
            .returning(WardrobeItem.added_at)
        )
        inserted_added_at = (await db.execute(stmt)).scalar_one_or_none()
        created = inserted_added_at is not None

        if created:
            db.add(
                AuditLog(
                    actor_user_hash=security.hash_actor_id(user_id),
                    event_type="wardrobe.item.added",
                    resource_type="garment",
                    resource_id=garment_id,
                    outcome="success",
                    metadata_json={"is_tryon_supported": garment.is_tryon_supported},
                )
            )

        await db.commit()

        wardrobe_row = (
            await db.execute(
                select(WardrobeItem).where(
                    WardrobeItem.user_id == user_id,
                    WardrobeItem.garment_id == garment_id,
                )
            )
        ).scalar_one()
        assets_map = await _load_garment_assets(db, [garment.id])
        db.expunge(garment)
        db.expunge(wardrobe_row)
        await db.rollback()
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("wardrobe_put_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Wardrobe database unavailable.",
            retryable=True,
        ) from exc

    serialized_garment = await serialize_garment(
        garment,
        assets=assets_map.get(garment.id, []),
        in_wardrobe=True,
        storage=storage,
        settings=settings,
    )
    return (
        WardrobeItemOut(
            garment_id=garment.id,
            added_at=wardrobe_row.added_at,
            tryon_status_label=_tryon_status_label(garment),
            garment=serialized_garment,
        ),
        created,
    )


async def remove_from_wardrobe(
    *,
    user_id: UUID,
    garment_id: UUID,
    db: AsyncSession,
    security: SecurityManager,
) -> None:
    """Idempotently unpin a garment from the user's wardrobe."""
    try:
        deleted_row = (
            await db.execute(
                delete(WardrobeItem)
                .where(
                    WardrobeItem.user_id == user_id,
                    WardrobeItem.garment_id == garment_id,
                )
                .returning(WardrobeItem.garment_id)
            )
        ).scalar_one_or_none()
        if deleted_row is not None:
            db.add(
                AuditLog(
                    actor_user_hash=security.hash_actor_id(user_id),
                    event_type="wardrobe.item.removed",
                    resource_type="garment",
                    resource_id=garment_id,
                    outcome="success",
                )
            )
        await db.commit()
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("wardrobe_delete_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Wardrobe database unavailable.",
            retryable=True,
        ) from exc
