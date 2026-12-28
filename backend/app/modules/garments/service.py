"""Domain services for catalog/user garments, upload tickets, SSRF URL import, and T=0 deletion."""

from __future__ import annotations

import base64
import binascii
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import structlog
from redis.asyncio import Redis
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ErrorDetail, FitMirrorAPIError
from app.core.rate_limit import enforce_url_import_rate_limit
from app.core.security import SecurityManager
from app.models.garments import Garment, GarmentAsset, WardrobeItem
from app.models.privacy import AuditLog, DeletionRequest
from app.modules.auth.service import run_with_deadlock_retry
from app.modules.garments.extraction_pipeline import (
    compute_is_tryon_supported,
    process_confirmed_garment_upload,
)
from app.modules.garments.schemas import (
    ConfirmClassificationRequest,
    ConfirmGarmentUploadRequest,
    ConfirmGarmentUploadResponse,
    GarmentCategory,
    GarmentDeletionReceiptResponse,
    GarmentListResponse,
    GarmentScope,
    GarmentSort,
    GarmentSummaryOut,
    GarmentUploadUrlRequest,
    GarmentUploadUrlResponse,
    ImportGarmentUrlRequest,
    ImportGarmentUrlResponse,
    SignedGarmentAssetOut,
    UpdateGarmentRequest,
)
from app.modules.garments.ssrf import (
    DisallowedUrlError,
    DnsResolver,
    SafeHttpClientFactory,
    inspect_product_url_ssrf_safe,
)
from app.modules.profiles.schemas import PageMetaOut
from app.ports.job_dispatcher import JobDispatcher, JobDispatchError
from app.ports.object_storage import (
    ObjectStorageError,
    ObjectStoragePort,
    staging_upload_key,
)

logger = structlog.get_logger(__name__)

_ASSET_ROLE_PRIORITY = {
    "isolated_clean": 0,
    "sanitized_original": 1,
    "thumbnail": 2,
    "segmentation_mask": 3,
}
_DEFAULT_HIGH_PRICE = Decimal("99999999.99")
_DEFAULT_LOW_PRICE = Decimal("-1.00")


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _encode_garment_cursor(sort: GarmentSort, key_value: str, garment_id: UUID) -> str:
    payload = json.dumps({"s": sort, "k": key_value, "i": str(garment_id)}).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii")


def _decode_garment_cursor(cursor: str, expected_sort: GarmentSort) -> tuple[str, UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        if str(data["s"]) != expected_sort:
            raise ValueError("Sort mismatch")
        return str(data["k"]), UUID(str(data["i"]))
    except (binascii.Error, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise FitMirrorAPIError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Invalid pagination cursor.",
            details=[
                ErrorDetail(
                    field="cursor",
                    issue="Malformed or mismatched pagination cursor.",
                )
            ],
        ) from exc


async def _fetch_garment_assets_map(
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


async def _fetch_wardrobe_ids(
    db: AsyncSession,
    *,
    user_id: UUID,
    garment_ids: list[UUID],
) -> set[UUID]:
    if not garment_ids:
        return set()
    rows = (
        (
            await db.execute(
                select(WardrobeItem.garment_id).where(
                    WardrobeItem.user_id == user_id,
                    WardrobeItem.garment_id.in_(garment_ids),
                )
            )
        )
        .scalars()
        .all()
    )
    return set(rows)


async def serialize_garment(
    garment: Garment,
    *,
    assets: list[GarmentAsset],
    in_wardrobe: bool,
    storage: ObjectStoragePort,
    settings: Settings,
) -> GarmentSummaryOut:
    """Serialize a garment record and mint short-lived signed GET URLs for owned assets."""
    signed_assets: list[SignedGarmentAssetOut] = []
    if garment.owner_user_id is not None and garment.deleted_at is None:
        for asset in assets:
            if not asset.s3_key:
                continue
            try:
                signed = await storage.create_presigned_get(
                    asset.s3_key,
                    owner_user_id=garment.owner_user_id,
                    expires_seconds=settings.s3_presign_preview_get_ttl_seconds,
                )
            except ObjectStorageError as exc:
                if exc.retryable:
                    raise FitMirrorAPIError(
                        status_code=503,
                        code="SERVICE_UNAVAILABLE",
                        message="Garment storage unavailable while signing URLs.",
                        retryable=True,
                    ) from exc
                continue
            signed_assets.append(
                SignedGarmentAssetOut(
                    role=asset.asset_role,
                    url=signed.url,
                    expires_at=signed.expires_at,
                )
            )

    primary_image = next(
        (item for item in signed_assets if item.role != "segmentation_mask"),
        None,
    )
    return GarmentSummaryOut(
        id=garment.id,
        is_system_catalog=garment.is_system_catalog,
        owner_user_id=garment.owner_user_id,
        name=garment.name,
        category=garment.category,  # type: ignore[arg-type]
        subcategory=garment.subcategory,
        is_tryon_supported=garment.is_tryon_supported,
        extraction_status=garment.extraction_status,
        color=garment.color,
        color_hex=garment.color_hex,
        pattern=garment.pattern,
        sleeve_type=garment.sleeve_type,
        style_type=garment.style_type,
        fit_type=garment.fit_type,
        brand=garment.brand,
        price_inr=garment.price_inr,
        import_source=garment.import_source,
        source_url=garment.source_url,
        garment_version=garment.garment_version,
        predicted_attrs=dict(garment.predicted_attrs_json or {}),
        rejection_reason=garment.rejection_reason,
        user_confirmed_at=garment.user_confirmed_at,
        image_url=primary_image,
        assets=signed_assets,
        in_wardrobe=in_wardrobe,
        created_at=garment.created_at,
        updated_at=garment.updated_at,
    )


def _apply_garment_filters(
    stmt,
    *,
    user_id: UUID,
    scope: GarmentScope,
    q: str | None,
    category: GarmentCategory | None,
    subcategory: str | None,
    tryon_supported: bool | None,
    color: str | None,
    source: str | None,
):
    stmt = stmt.where(Garment.deleted_at.is_(None))
    if scope == "catalog":
        stmt = stmt.where(Garment.is_system_catalog.is_(True))
    elif scope == "mine":
        stmt = stmt.where(
            Garment.owner_user_id == user_id,
            Garment.is_system_catalog.is_(False),
        )
    else:
        stmt = stmt.where(
            or_(Garment.is_system_catalog.is_(True), Garment.owner_user_id == user_id)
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
    if subcategory is not None:
        stmt = stmt.where(func.lower(Garment.subcategory) == subcategory.strip().lower())
    if tryon_supported is not None:
        stmt = stmt.where(Garment.is_tryon_supported.is_(tryon_supported))
    if color is not None:
        stmt = stmt.where(Garment.color.ilike(f"%{_escape_like(color.strip())}%", escape="\\"))
    if source is not None:
        stmt = stmt.where(func.lower(Garment.import_source) == source.strip().lower())
    return stmt


async def list_garments(
    *,
    user_id: UUID,
    scope: GarmentScope,
    q: str | None,
    category: GarmentCategory | None,
    subcategory: str | None,
    tryon_supported: bool | None,
    color: str | None,
    source: str | None,
    sort: GarmentSort,
    cursor: str | None,
    limit: int,
    db: AsyncSession,
    storage: ObjectStoragePort,
    settings: Settings,
) -> GarmentListResponse:
    """List catalog and user-owned garments with filters, sorting, and keyset pagination."""
    stmt = _apply_garment_filters(
        select(Garment),
        user_id=user_id,
        scope=scope,
        q=q,
        category=category,
        subcategory=subcategory,
        tryon_supported=tryon_supported,
        color=color,
        source=source,
    )

    name_key = func.lower(Garment.name)
    price_asc_key = func.coalesce(Garment.price_inr, _DEFAULT_HIGH_PRICE)
    price_desc_key = func.coalesce(Garment.price_inr, _DEFAULT_LOW_PRICE)

    if cursor is not None:
        cursor_val, cursor_id = _decode_garment_cursor(cursor, sort)
        if sort == "newest":
            try:
                cursor_dt = datetime.fromisoformat(cursor_val)
            except ValueError as exc:
                raise FitMirrorAPIError(
                    status_code=422,
                    code="VALIDATION_ERROR",
                    message="Invalid pagination cursor.",
                ) from exc
            stmt = stmt.where(
                or_(
                    Garment.created_at < cursor_dt,
                    and_(Garment.created_at == cursor_dt, Garment.id < cursor_id),
                )
            )
        elif sort == "name_asc":
            stmt = stmt.where(
                or_(
                    name_key > cursor_val,
                    and_(name_key == cursor_val, Garment.id > cursor_id),
                )
            )
        elif sort == "price_asc":
            cursor_price = Decimal(cursor_val)
            stmt = stmt.where(
                or_(
                    price_asc_key > cursor_price,
                    and_(price_asc_key == cursor_price, Garment.id > cursor_id),
                )
            )
        elif sort == "price_desc":
            cursor_price = Decimal(cursor_val)
            stmt = stmt.where(
                or_(
                    price_desc_key < cursor_price,
                    and_(price_desc_key == cursor_price, Garment.id < cursor_id),
                )
            )

    if sort == "newest":
        stmt = stmt.order_by(Garment.created_at.desc(), Garment.id.desc())
    elif sort == "name_asc":
        stmt = stmt.order_by(name_key.asc(), Garment.id.asc())
    elif sort == "price_asc":
        stmt = stmt.order_by(price_asc_key.asc(), Garment.id.asc())
    elif sort == "price_desc":
        stmt = stmt.order_by(price_desc_key.desc(), Garment.id.desc())

    stmt = stmt.limit(limit + 1)

    try:
        rows = list((await db.execute(stmt)).scalars().all())
        has_more = len(rows) > limit
        page_rows = rows[:limit]
        garment_ids = [item.id for item in page_rows]
        assets_map = await _fetch_garment_assets_map(db, garment_ids)
        wardrobe_ids = await _fetch_wardrobe_ids(db, user_id=user_id, garment_ids=garment_ids)
        for item in page_rows:
            db.expunge(item)
        await db.rollback()
    except FitMirrorAPIError:
        await db.rollback()
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("garment_list_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Garment catalog database unavailable.",
            retryable=True,
        ) from exc

    serialized = [
        await serialize_garment(
            item,
            assets=assets_map.get(item.id, []),
            in_wardrobe=(item.id in wardrobe_ids),
            storage=storage,
            settings=settings,
        )
        for item in page_rows
    ]

    next_cursor: str | None = None
    if has_more and page_rows:
        last = page_rows[-1]
        if sort == "newest":
            last_key = last.created_at.isoformat()
        elif sort == "name_asc":
            last_key = last.name.lower()
        elif sort == "price_asc":
            last_key = str(last.price_inr if last.price_inr is not None else _DEFAULT_HIGH_PRICE)
        else:
            last_key = str(last.price_inr if last.price_inr is not None else _DEFAULT_LOW_PRICE)
        next_cursor = _encode_garment_cursor(sort, last_key, last.id)

    return GarmentListResponse(
        items=serialized,
        page=PageMetaOut(next_cursor=next_cursor, has_more=has_more, limit=limit),
    )


async def get_garment(
    *,
    garment_id: UUID,
    user_id: UUID,
    db: AsyncSession,
    storage: ObjectStoragePort,
    settings: Settings,
) -> GarmentSummaryOut:
    """Return a single system-catalog or user-owned non-deleted garment."""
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
        assets_map = await _fetch_garment_assets_map(db, [garment.id])
        wardrobe_ids = await _fetch_wardrobe_ids(db, user_id=user_id, garment_ids=[garment.id])
        db.expunge(garment)
        await db.rollback()
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("garment_get_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Garment database unavailable.",
            retryable=True,
        ) from exc

    return await serialize_garment(
        garment,
        assets=assets_map.get(garment.id, []),
        in_wardrobe=(garment.id in wardrobe_ids),
        storage=storage,
        settings=settings,
    )


async def create_garment_upload_ticket(
    *,
    user_id: UUID,
    payload: GarmentUploadUrlRequest,
    db: AsyncSession,
    security: SecurityManager,
    storage: ObjectStoragePort,
    settings: Settings,
) -> GarmentUploadUrlResponse:
    """Create/reuse draft user garment and issue a 5-min staging upload ticket."""
    if (
        payload.byte_size < settings.profile_upload_min_bytes
        or payload.byte_size > settings.profile_upload_max_bytes
    ):
        raise FitMirrorAPIError(
            status_code=422,
            code="INVALID_UPLOAD_PARAMS",
            message="Upload byte_size must be between 1 KB and 15 MB.",
        )

    upload_id = uuid4()
    staging_key = staging_upload_key(user_id, upload_id)
    now = datetime.now(UTC)

    try:
        if payload.draft_garment_id is not None:
            garment = (
                await db.execute(
                    select(Garment)
                    .where(Garment.id == payload.draft_garment_id, Garment.deleted_at.is_(None))
                    .with_for_update()
                )
            ).scalar_one_or_none()

            if garment is None or (
                not garment.is_system_catalog and garment.owner_user_id != user_id
            ):
                await db.rollback()
                raise FitMirrorAPIError(
                    status_code=404,
                    code="NOT_FOUND",
                    message="Draft garment was not found.",
                )
            if garment.is_system_catalog:
                await db.rollback()
                raise FitMirrorAPIError(
                    status_code=403,
                    code="SYSTEM_CATALOG_READ_ONLY",
                    message="System catalog garments cannot be modified.",
                )
        else:
            garment_name = payload.name or f"Custom {payload.subcategory}"
            garment = Garment(
                owner_user_id=user_id,
                is_system_catalog=False,
                name=garment_name[:160],
                category=payload.category,
                subcategory=payload.subcategory,
                is_tryon_supported=compute_is_tryon_supported(
                    category=payload.category,
                    subcategory=payload.subcategory,
                ),
                extraction_status="pending_upload",
                import_source="Upload",
            )
            db.add(garment)
            await db.flush()

        presign = await storage.create_presigned_put(
            staging_key,
            owner_user_id=user_id,
            content_type=payload.content_type,
            content_length=payload.byte_size,
            sha256_base64=payload.sha256_base64,
            expires_seconds=settings.profile_upload_ticket_ttl_seconds,
        )

        garment.pending_upload_id = upload_id
        garment.pending_upload_sha256 = payload.sha256_base64
        garment.pending_upload_expires_at = presign.expires_at
        garment.updated_at = now
        if payload.name:
            garment.name = payload.name[:160]

        db.add(
            AuditLog(
                actor_user_hash=security.hash_actor_id(user_id),
                event_type="garment.upload_ticket.issued",
                resource_type="garment",
                resource_id=garment.id,
                outcome="success",
                metadata_json={"byte_size": payload.byte_size, "mime_type": payload.content_type},
            )
        )
        await db.commit()

        return GarmentUploadUrlResponse(
            garment_id=garment.id,
            upload_id=upload_id,
            upload_url=presign.url,
            required_headers=presign.required_headers,
            expires_at=presign.expires_at,
            max_bytes=settings.profile_upload_max_bytes,
        )
    except FitMirrorAPIError:
        await db.rollback()
        raise
    except ObjectStorageError as exc:
        await db.rollback()
        raise FitMirrorAPIError(
            status_code=503 if exc.retryable else 422,
            code="SERVICE_UNAVAILABLE" if exc.retryable else exc.code,
            message=exc.message,
            retryable=exc.retryable,
        ) from exc
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("garment_upload_ticket_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Garment upload database unavailable.",
            retryable=True,
        ) from exc


async def confirm_garment_upload(
    *,
    garment_id: UUID,
    user_id: UUID,
    payload: ConfirmGarmentUploadRequest,
    db: AsyncSession,
    security: SecurityManager,
    storage: ObjectStoragePort,
    dispatcher: JobDispatcher,
    settings: Settings,
) -> ConfirmGarmentUploadResponse:
    """Validate upload ticket and HeadObject, consume ticket, and enqueue CPU extraction."""
    now = datetime.now(UTC)
    staging_key = staging_upload_key(user_id, payload.upload_id)

    try:
        garment = (
            await db.execute(
                select(Garment)
                .where(Garment.id == garment_id, Garment.deleted_at.is_(None))
                .with_for_update()
            )
        ).scalar_one_or_none()

        if garment is None or (not garment.is_system_catalog and garment.owner_user_id != user_id):
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="NOT_FOUND",
                message="Garment was not found.",
            )
        if garment.is_system_catalog:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=403,
                code="SYSTEM_CATALOG_READ_ONLY",
                message="System catalog garments cannot accept user uploads.",
            )

        if (
            garment.pending_upload_id is None
            or garment.pending_upload_id != payload.upload_id
            or garment.pending_upload_expires_at is None
            or garment.pending_upload_expires_at <= now
        ):
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=409,
                code="UPLOAD_TICKET_MISMATCH_OR_EXPIRED",
                message="Upload ticket is invalid, expired, or already consumed.",
            )

        expected_sha256 = garment.pending_upload_sha256

        try:
            head = await storage.head_object(staging_key, owner_user_id=user_id)
        except ObjectStorageError as exc:
            await db.rollback()
            if exc.code == "OBJECT_NOT_FOUND":
                raise FitMirrorAPIError(
                    status_code=409,
                    code="STAGING_OBJECT_NOT_FOUND",
                    message="Uploaded garment image was not found in staging storage.",
                ) from exc
            raise FitMirrorAPIError(
                status_code=503 if exc.retryable else 409,
                code="SERVICE_UNAVAILABLE" if exc.retryable else exc.code,
                message=exc.message,
                retryable=exc.retryable,
            ) from exc

        if (
            head.content_length < settings.profile_upload_min_bytes
            or head.content_length > settings.profile_upload_max_bytes
        ):
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=413,
                code="PAYLOAD_TOO_LARGE",
                message="Uploaded file size falls outside allowed 1 KB - 15 MB bounds.",
            )

        if expected_sha256 is not None and head.sha256_base64 != expected_sha256:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=409,
                code="UPLOAD_CHECKSUM_MISMATCH",
                message="Uploaded object SHA-256 checksum does not match registered digest.",
            )

        garment.pending_upload_id = None
        garment.pending_upload_sha256 = None
        garment.pending_upload_expires_at = None
        garment.extraction_status = "processing"
        garment.rejection_reason = None
        attrs = dict(garment.predicted_attrs_json or {})
        attrs["last_confirmed_upload_id"] = str(payload.upload_id)
        attrs["last_confirmed_at"] = now.isoformat()
        if payload.crop_bbox is not None:
            attrs["crop_bbox"] = payload.crop_bbox
        else:
            attrs.pop("crop_bbox", None)
        garment.predicted_attrs_json = attrs
        garment.updated_at = now

        db.add(
            AuditLog(
                actor_user_hash=security.hash_actor_id(user_id),
                event_type="garment.upload.confirmed",
                resource_type="garment",
                resource_id=garment.id,
                outcome="success",
                metadata_json={"byte_size": head.content_length},
            )
        )
        await db.commit()
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("garment_confirm_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Garment confirmation service unavailable.",
            retryable=True,
        ) from exc

    try:
        await dispatcher.enqueue_garment_extraction(
            garment_id,
            str(payload.upload_id),
            payload.crop_bbox,
        )
    except (JobDispatchError, Exception) as exc:
        logger.warning(
            "garment_extraction_dispatch_deferred",
            garment_id=str(garment_id),
            error_type=type(exc).__name__,
        )

    return ConfirmGarmentUploadResponse(
        garment_id=garment_id,
        extraction_status="processing",
        poll_url=f"{settings.api_v1_prefix}/garments/{garment_id}",
    )


async def import_garment_url(
    *,
    user_id: UUID,
    client_ip: str,
    payload: ImportGarmentUrlRequest,
    db: AsyncSession,
    redis_client: Redis,
    security: SecurityManager,
    settings: Settings,
    dns_resolver: DnsResolver | None = None,
    client_factory: SafeHttpClientFactory | None = None,
) -> ImportGarmentUrlResponse:
    """SSRF-safe product URL import returning draft garment with graceful manual upload fallback."""
    await enforce_url_import_rate_limit(
        redis_client=redis_client,
        client_ip=client_ip,
        settings=settings,
    )

    try:
        inspect_result = await inspect_product_url_ssrf_safe(
            raw_url=payload.url,
            settings=settings,
            dns_resolver=dns_resolver,
            client_factory=client_factory,
        )
    except DisallowedUrlError as exc:
        raise FitMirrorAPIError(
            status_code=422,
            code=exc.code,
            message=exc.message,
            retryable=False,
        ) from exc

    suggested_name = inspect_result.prefilled_metadata.get("name")
    resolved_source_url = inspect_result.prefilled_metadata.get("source_url") or payload.url
    draft_name = (
        payload.name or suggested_name or f"{inspect_result.detected_source} Imported Item"
    )

    try:
        draft = Garment(
            owner_user_id=user_id,
            is_system_catalog=False,
            name=draft_name[:160],
            category="upper_body",
            subcategory="T-Shirts",
            is_tryon_supported=False,
            extraction_status="pending_upload",
            import_source=inspect_result.detected_source,
            source_url=resolved_source_url,
            predicted_attrs_json={
                "url_import_status": inspect_result.extraction_outcome,
                "prefilled_metadata": dict(inspect_result.prefilled_metadata),
            },
        )
        db.add(draft)
        await db.flush()

        db.add(
            AuditLog(
                actor_user_hash=security.hash_actor_id(user_id),
                event_type="garment.url_import",
                resource_type="garment",
                resource_id=draft.id,
                outcome="success",
                metadata_json={
                    "platform": inspect_result.detected_source,
                    "status": inspect_result.extraction_outcome,
                },
            )
        )
        await db.commit()
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("garment_url_import_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Garment import database unavailable.",
            retryable=True,
        ) from exc

    return ImportGarmentUrlResponse(
        status=inspect_result.extraction_outcome,  # type: ignore[arg-type]
        platform=inspect_result.detected_source,  # type: ignore[arg-type]
        garment_id=draft.id,
        suggested_name=suggested_name,
        source_url=resolved_source_url,
        message=inspect_result.message,
    )


async def confirm_garment_classification(
    *,
    garment_id: UUID,
    user_id: UUID,
    payload: ConfirmClassificationRequest,
    db: AsyncSession,
    security: SecurityManager,
    storage: ObjectStoragePort,
    settings: Settings,
) -> GarmentSummaryOut:
    """Apply user taxonomy review while authoritatively computing V1 try-on eligibility."""
    now = datetime.now(UTC)
    authoritative_supported = compute_is_tryon_supported(
        category=payload.category,
        subcategory=payload.subcategory,
    )

    try:
        garment = (
            await db.execute(
                select(Garment)
                .where(Garment.id == garment_id, Garment.deleted_at.is_(None))
                .with_for_update()
            )
        ).scalar_one_or_none()

        if garment is None or (not garment.is_system_catalog and garment.owner_user_id != user_id):
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="NOT_FOUND",
                message="Garment was not found.",
            )
        if garment.is_system_catalog:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=403,
                code="SYSTEM_CATALOG_READ_ONLY",
                message="System catalog garments cannot be re-classified.",
            )
        if garment.extraction_status == "rejected":
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=409,
                code="GARMENT_REJECTED",
                message=(
                    "Rejected garments cannot be confirmed. Please upload a valid garment image."
                ),
            )
        if garment.extraction_status in ("pending_upload", "processing"):
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=409,
                code="GARMENT_NOT_READY",
                message=(
                    "Garment upload and sanitization must finish before "
                    "classification confirmation."
                ),
            )

        if payload.name is not None:
            garment.name = payload.name
        garment.category = payload.category
        garment.subcategory = payload.subcategory
        garment.is_tryon_supported = authoritative_supported
        garment.color = payload.color
        garment.color_hex = payload.color_hex
        garment.pattern = payload.pattern
        garment.sleeve_type = payload.sleeve_type
        garment.style_type = payload.style_type
        garment.fit_type = payload.fit_type
        garment.brand = payload.brand
        garment.price_inr = payload.price_inr
        garment.user_confirmed_at = now
        garment.extraction_status = "ready"
        garment.garment_version += 1
        garment.updated_at = now

        if payload.add_to_wardrobe:
            stmt = (
                pg_insert(WardrobeItem)
                .values(user_id=user_id, garment_id=garment.id, added_at=now)
                .on_conflict_do_nothing(index_elements=["user_id", "garment_id"])
            )
            await db.execute(stmt)

        db.add(
            AuditLog(
                actor_user_hash=security.hash_actor_id(user_id),
                event_type="garment.classification.confirmed",
                resource_type="garment",
                resource_id=garment.id,
                outcome="success",
                metadata_json={
                    "category": garment.category,
                    "subcategory": garment.subcategory,
                    "is_tryon_supported": authoritative_supported,
                },
            )
        )
        await db.commit()
        await db.refresh(garment)
        assets_map = await _fetch_garment_assets_map(db, [garment.id])
        wardrobe_ids = await _fetch_wardrobe_ids(db, user_id=user_id, garment_ids=[garment.id])
        db.expunge(garment)
        await db.rollback()
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error(
            "garment_confirm_classification_postgres_unavailable", error_type=type(exc).__name__
        )
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Garment classification database unavailable.",
            retryable=True,
        ) from exc

    return await serialize_garment(
        garment,
        assets=assets_map.get(garment.id, []),
        in_wardrobe=(garment.id in wardrobe_ids),
        storage=storage,
        settings=settings,
    )


async def update_garment(
    *,
    garment_id: UUID,
    user_id: UUID,
    payload: UpdateGarmentRequest,
    db: AsyncSession,
    security: SecurityManager,
    storage: ObjectStoragePort,
    settings: Settings,
) -> GarmentSummaryOut:
    """Update editable metadata on a user-owned garment (403 on catalog, 404 on unowned)."""
    now = datetime.now(UTC)
    provided_fields = payload.model_fields_set

    try:
        garment = (
            await db.execute(
                select(Garment)
                .where(Garment.id == garment_id, Garment.deleted_at.is_(None))
                .with_for_update()
            )
        ).scalar_one_or_none()

        if garment is None or (not garment.is_system_catalog and garment.owner_user_id != user_id):
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="NOT_FOUND",
                message="Garment was not found.",
            )
        if garment.is_system_catalog:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=403,
                code="SYSTEM_CATALOG_READ_ONLY",
                message="System catalog garments cannot be modified.",
            )

        for field_name in (
            "name",
            "color",
            "color_hex",
            "pattern",
            "sleeve_type",
            "style_type",
            "fit_type",
            "brand",
            "price_inr",
        ):
            if field_name in provided_fields:
                setattr(garment, field_name, getattr(payload, field_name))

        if "category" in provided_fields and payload.category is not None:
            garment.category = payload.category
        if "subcategory" in provided_fields and payload.subcategory is not None:
            garment.subcategory = payload.subcategory

        if "category" in provided_fields or "subcategory" in provided_fields:
            garment.is_tryon_supported = compute_is_tryon_supported(
                category=garment.category,
                subcategory=garment.subcategory,
            )

        if provided_fields:
            garment.garment_version += 1
        garment.updated_at = now

        db.add(
            AuditLog(
                actor_user_hash=security.hash_actor_id(user_id),
                event_type="garment.updated",
                resource_type="garment",
                resource_id=garment.id,
                outcome="success",
            )
        )
        await db.commit()
        await db.refresh(garment)
        assets_map = await _fetch_garment_assets_map(db, [garment.id])
        wardrobe_ids = await _fetch_wardrobe_ids(db, user_id=user_id, garment_ids=[garment.id])
        db.expunge(garment)
        await db.rollback()
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("garment_update_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Garment database unavailable.",
            retryable=True,
        ) from exc

    return await serialize_garment(
        garment,
        assets=assets_map.get(garment.id, []),
        in_wardrobe=(garment.id in wardrobe_ids),
        storage=storage,
        settings=settings,
    )


async def request_garment_deletion(
    *,
    garment_id: UUID,
    user_id: UUID,
    db: AsyncSession,
    security: SecurityManager,
    settings: Settings,
    dispatcher: JobDispatcher | None = None,
) -> GarmentDeletionReceiptResponse:
    """T=0 garment access revocation + 72h background deletion purge enqueue."""
    now = datetime.now(UTC)
    sla_deadline = now + timedelta(hours=settings.deletion_sla_hours)

    async def _t0_garment_del(_attempt: int = 1) -> GarmentDeletionReceiptResponse:
        garment = (
            await db.execute(
                select(Garment)
                .where(Garment.id == garment_id, Garment.deleted_at.is_(None))
                .with_for_update()
            )
        ).scalar_one_or_none()

        if garment is None or (not garment.is_system_catalog and garment.owner_user_id != user_id):
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="NOT_FOUND",
                message="Garment was not found.",
            )
        if garment.is_system_catalog:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=403,
                code="SYSTEM_CATALOG_READ_ONLY",
                message="System catalog garments cannot be deleted.",
            )

        keys: list[str] = []
        if garment.pending_upload_id is not None:
            keys.append(staging_upload_key(user_id, garment.pending_upload_id))

        asset_keys = (
            (
                await db.execute(
                    select(GarmentAsset.s3_key).where(GarmentAsset.garment_id == garment_id)
                )
            )
            .scalars()
            .all()
        )
        keys.extend(str(k) for k in asset_keys if k)

        await db.execute(delete(WardrobeItem).where(WardrobeItem.garment_id == garment_id))
        await db.execute(
            update(Garment)
            .where(Garment.id == garment_id)
            .values(
                deleted_at=now,
                pending_upload_id=None,
                pending_upload_sha256=None,
                pending_upload_expires_at=None,
                updated_at=now,
            )
        )

        actor_hash = security.hash_actor_id(user_id)
        del_req = DeletionRequest(
            user_id=user_id,
            actor_user_hash=actor_hash,
            target_type="garment",
            target_id=garment_id,
            s3_keys_to_purge=sorted(set(keys)),
            status="pending",
            requested_at=now,
            sla_deadline_at=sla_deadline,
        )
        db.add(del_req)
        await db.flush()

        db.add(
            AuditLog(
                actor_user_hash=actor_hash,
                event_type="garment.deletion.requested",
                resource_type="deletion_request",
                resource_id=del_req.id,
                outcome="success",
                metadata_json={"garment_id": str(garment_id), "s3_key_count": len(set(keys))},
            )
        )
        await db.commit()
        return GarmentDeletionReceiptResponse(
            deletion_request_id=del_req.id,
            target_type=del_req.target_type,
            status=del_req.status,
            sla_deadline_at=del_req.sla_deadline_at,
        )

    try:
        receipt = await run_with_deadlock_retry(db, _t0_garment_del)
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("garment_deletion_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Garment deletion database unavailable.",
            retryable=True,
        ) from exc

    if dispatcher is not None:
        try:
            await dispatcher.enqueue_deletion_purge(receipt.deletion_request_id)
        except (JobDispatchError, Exception) as exc:
            logger.warning(
                "garment_deletion_dispatch_deferred_to_sweep",
                deletion_request_id=str(receipt.deletion_request_id),
                error_type=type(exc).__name__,
            )

    return receipt


async def recover_pending_garment_extractions(
    *,
    db: AsyncSession,
    storage: ObjectStoragePort,
    security: SecurityManager,
    settings: Settings,
    stale_after_seconds: int = 60,
    batch_limit: int = 25,
) -> int:
    """Reprocess garments stuck in 'processing' when Taskiq dispatch failed after commit."""
    cutoff = datetime.now(UTC) - timedelta(seconds=stale_after_seconds)
    rows = (
        await db.execute(
            select(Garment.id, Garment.predicted_attrs_json)
            .where(
                Garment.deleted_at.is_(None),
                Garment.is_system_catalog.is_(False),
                Garment.extraction_status == "processing",
                Garment.updated_at <= cutoff,
            )
            .order_by(Garment.updated_at.asc())
            .limit(batch_limit)
        )
    ).all()

    processed = 0
    for garment_id, attrs_json in rows:
        attrs = dict(attrs_json or {})
        upload_id = attrs.get("last_confirmed_upload_id")
        if not upload_id:
            continue
        crop_bbox = attrs.get("crop_bbox")
        await process_confirmed_garment_upload(
            garment_id=garment_id,
            upload_id=str(upload_id),
            crop_bbox=crop_bbox if isinstance(crop_bbox, list) else None,
            db=db,
            storage=storage,
            security=security,
            settings=settings,
        )
        processed += 1
    return processed
