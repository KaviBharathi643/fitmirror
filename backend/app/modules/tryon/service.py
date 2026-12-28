"""Domain services for /api/v1/tryon jobs, deterministic cache, regeneration, cancel & export."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

import structlog
from sqlalchemy import and_, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import FitMirrorAPIError
from app.core.security import SecurityManager
from app.models.garments import Garment, GarmentAsset
from app.models.privacy import AuditLog
from app.models.profiles import PersonProfile, PersonRepresentation
from app.models.tryon import GenerationCache, TryOnJob, TryOnResult
from app.modules.tryon.cache import compute_tryon_cache_key
from app.modules.tryon.schemas import (
    AI_DISCLOSURE_BADGE_TEXT,
    CreateTryOnJobRequest,
    SignedResultUrlOut,
    TryOnErrorOut,
    TryOnExportUrlOut,
    TryOnJobOut,
    TryOnResultOut,
)
from app.modules.tryon.worker_pipeline import TERMINAL_JOB_STATUSES
from app.ports.job_dispatcher import JobDispatcher, JobDispatchError
from app.ports.object_storage import ObjectStorageError, ObjectStoragePort

logger = structlog.get_logger(__name__)


def _resolve_provider_and_model(
    *,
    preference: str,
    settings: Settings,
) -> tuple[str, str]:
    if preference == "fashn_vton_1_5":
        return "fashn_vton_1_5", "fashn-vton-v1.5"
    if preference == "vertex_ai":
        return "vertex_ai", settings.tryon_model_version
    default_provider = (
        "vertex_ai" if settings.tryon_provider == "mock_disabled" else settings.tryon_provider
    )
    return default_provider, settings.tryon_model_version


def _build_customization_payload(payload: CreateTryOnJobRequest) -> dict[str, object]:
    return {
        "generation_settings": payload.generation_settings.model_dump(mode="json"),
        "customization": dict(payload.customization),
    }


async def _serialize_result(
    result: TryOnResult,
    *,
    user_id: UUID,
    storage: ObjectStoragePort,
    settings: Settings,
) -> TryOnResultOut | None:
    now = datetime.now(UTC)
    if (
        result.deleted_at is not None
        or result.expires_at <= now
        or result.moderation_status != "passed"
    ):
        return None

    try:
        signed = await storage.create_presigned_get(
            result.preview_s3_key,
            owner_user_id=user_id,
            expires_seconds=settings.s3_presign_preview_get_ttl_seconds,
        )
    except ObjectStorageError as exc:
        if exc.retryable:
            raise FitMirrorAPIError(
                status_code=503,
                code="SERVICE_UNAVAILABLE",
                message="Preview storage unavailable while signing URL.",
                retryable=True,
            ) from exc
        return None

    return TryOnResultOut(
        id=result.id,
        job_id=result.job_id,
        person_profile_id=result.person_profile_id,
        garment_id=result.garment_id,
        width_px=result.width_px,
        height_px=result.height_px,
        preview_url=SignedResultUrlOut(url=signed.url, expires_at=signed.expires_at),
        ai_disclosure_badge=AI_DISCLOSURE_BADGE_TEXT,
        provenance_status=result.provenance_status,  # type: ignore[arg-type]
        moderation_status=result.moderation_status,
        expires_at=result.expires_at,
        created_at=result.created_at,
    )


async def _serialize_job(
    job: TryOnJob,
    *,
    result: TryOnResult | None,
    storage: ObjectStoragePort,
    settings: Settings,
) -> TryOnJobOut:
    serialized_result: TryOnResultOut | None = None
    if result is not None and job.status == "succeeded":
        serialized_result = await _serialize_result(
            result,
            user_id=job.user_id,
            storage=storage,
            settings=settings,
        )

    error_out: TryOnErrorOut | None = None
    if job.error_code:
        error_out = TryOnErrorOut(
            code=job.error_code,
            message=job.error_message or "Virtual try-on job failed.",
        )

    return TryOnJobOut(
        job_id=job.id,
        status=job.status,
        cache_hit=job.cache_hit,
        force_regenerate=job.force_regenerate,
        person_profile_id=job.person_profile_id,
        person_repr_id=job.person_repr_id,
        garment_id=job.garment_id,
        attempt_count=job.attempt_count,
        provider=job.provider,
        model_version=job.model_version,
        duration_ms=job.duration_ms,
        error=error_out,
        result=serialized_result,
        queued_at=job.queued_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
    )


async def _load_result_for_job(db: AsyncSession, job: TryOnJob) -> TryOnResult | None:
    if job.status != "succeeded":
        return None
    if job.cache_hit and job.cached_result_id is not None:
        return (
            await db.execute(
                select(TryOnResult).where(
                    TryOnResult.id == job.cached_result_id,
                    TryOnResult.user_id == job.user_id,
                )
            )
        ).scalar_one_or_none()
    if not job.cache_hit:
        return (
            await db.execute(
                select(TryOnResult).where(
                    TryOnResult.job_id == job.id,
                    TryOnResult.user_id == job.user_id,
                )
            )
        ).scalar_one_or_none()
    return None


def _matches_idempotent_request(
    existing: TryOnJob,
    *,
    payload: CreateTryOnJobRequest,
    customization_payload: dict[str, object],
) -> bool:
    return (
        existing.person_profile_id == payload.person_profile_id
        and existing.garment_id == payload.garment_id
        and existing.force_regenerate == payload.force_regenerate
        and dict(existing.customization_json or {}) == customization_payload
    )


async def create_tryon_job(
    *,
    user_id: UUID,
    payload: CreateTryOnJobRequest,
    idempotency_key: str | None,
    db: AsyncSession,
    security: SecurityManager,
    storage: ObjectStoragePort,
    dispatcher: JobDispatcher,
    settings: Settings,
) -> tuple[TryOnJobOut, bool]:
    """Create/replay try-on job with deterministic caching, backpressure & zero quotas."""
    clean_idem_key = idempotency_key.strip() if idempotency_key else None
    if clean_idem_key and len(clean_idem_key) > 128:
        raise FitMirrorAPIError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Idempotency-Key header cannot exceed 128 characters.",
        )

    customization_payload = _build_customization_payload(payload)
    now = datetime.now(UTC)

    try:
        # 1. Idempotency-Key replay/conflict inspection before creating any new job
        if clean_idem_key:
            existing = (
                await db.execute(
                    select(TryOnJob).where(
                        TryOnJob.user_id == user_id,
                        TryOnJob.idempotency_key == clean_idem_key,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                if not _matches_idempotent_request(
                    existing, payload=payload, customization_payload=customization_payload
                ):
                    await db.rollback()
                    raise FitMirrorAPIError(
                        status_code=409,
                        code="IDEMPOTENCY_KEY_CONFLICT",
                        message=(
                            "Idempotency-Key was already used with different request parameters."
                        ),
                    )
                existing_res = await _load_result_for_job(db, existing)
                db.expunge(existing)
                if existing_res is not None:
                    db.expunge(existing_res)
                await db.rollback()
                return (
                    await _serialize_job(
                        existing, result=existing_res, storage=storage, settings=settings
                    ),
                    True,
                )

        # 2. Validate profile ownership + ready representation (always original repr!)
        profile = (
            await db.execute(
                select(PersonProfile).where(
                    PersonProfile.id == payload.person_profile_id,
                    PersonProfile.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if profile is None or (not profile.is_sample_model and profile.user_id != user_id):
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="NOT_FOUND",
                message="Selected person profile was not found.",
            )

        active_repr = (
            await db.execute(
                select(PersonRepresentation).where(
                    PersonRepresentation.person_profile_id == profile.id,
                    PersonRepresentation.is_active.is_(True),
                    PersonRepresentation.status == "ready",
                )
            )
        ).scalar_one_or_none()
        if profile.validation_status != "ready" or active_repr is None:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=422,
                code="PROFILE_NOT_READY",
                message="Selected person profile has no validated ready representation.",
            )

        # 3. Validate garment ownership, readiness & authoritative V1 try-on eligibility
        garment = (
            await db.execute(
                select(Garment).where(
                    Garment.id == payload.garment_id,
                    Garment.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if garment is None or (not garment.is_system_catalog and garment.owner_user_id != user_id):
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="NOT_FOUND",
                message="Selected garment was not found.",
            )
        if garment.extraction_status != "ready":
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=422,
                code="GARMENT_NOT_READY",
                message="Selected garment extraction and classification are not confirmed ready.",
            )
        if not garment.is_tryon_supported:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=422,
                code="GARMENT_NOT_TRYON_SUPPORTED",
                message="Selected garment category is not supported for V1 virtual try-on.",
            )
        if not garment.is_system_catalog:
            has_usable_asset = (
                await db.execute(
                    select(GarmentAsset.id)
                    .where(
                        GarmentAsset.garment_id == garment.id,
                        GarmentAsset.asset_role.in_(("isolated_clean", "sanitized_original")),
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            if has_usable_asset is None:
                await db.rollback()
                raise FitMirrorAPIError(
                    status_code=422,
                    code="GARMENT_NOT_READY",
                    message="Custom garment is missing a sanitized image asset.",
                )

        # 4. Deterministic multi-tenant SHA-256 cache key calculation
        provider_id, model_version = _resolve_provider_and_model(
            preference=payload.generation_settings.provider_preference,
            settings=settings,
        )
        cache_key = compute_tryon_cache_key(
            user_id=user_id,
            person_repr_id=active_repr.id,
            repr_version=active_repr.repr_version,
            garment_id=garment.id,
            garment_version=garment.garment_version,
            customization=dict(payload.customization),
            provider_id=provider_id,
            model_version=model_version,
            generation_settings=payload.generation_settings.model_dump(mode="json"),
        )

        # 5. Deterministic Cache Lookup (unless force_regenerate=True)
        if not payload.force_regenerate:
            cached_row = (
                await db.execute(
                    select(GenerationCache, TryOnResult)
                    .join(
                        TryOnResult,
                        and_(
                            GenerationCache.result_id == TryOnResult.id,
                            GenerationCache.user_id == TryOnResult.user_id,
                        ),
                    )
                    .where(
                        GenerationCache.cache_key == cache_key,
                        GenerationCache.user_id == user_id,
                        GenerationCache.expires_at > now,
                        TryOnResult.person_profile_id == profile.id,
                        TryOnResult.garment_id == garment.id,
                        TryOnResult.deleted_at.is_(None),
                        TryOnResult.expires_at > now,
                        TryOnResult.moderation_status == "passed",
                    )
                )
            ).first()

            if cached_row is not None:
                cache_entry, cached_result = cached_row
                hit_job = TryOnJob(
                    user_id=user_id,
                    person_profile_id=profile.id,
                    person_repr_id=active_repr.id,
                    garment_id=garment.id,
                    idempotency_key=clean_idem_key,
                    force_regenerate=False,
                    status="succeeded",
                    cache_hit=True,
                    cached_result_id=cached_result.id,
                    cache_key=cache_key,
                    provider=provider_id,
                    model_version=model_version,
                    customization_json=customization_payload,
                    attempt_count=0,
                    queued_at=now,
                    started_at=now,
                    completed_at=now,
                    duration_ms=0,
                )
                db.add(hit_job)
                await db.flush()

                await db.execute(
                    update(GenerationCache)
                    .where(GenerationCache.cache_key == cache_entry.cache_key)
                    .values(hit_count=GenerationCache.hit_count + 1, updated_at=now)
                )
                db.add(
                    AuditLog(
                        actor_user_hash=security.hash_actor_id(user_id),
                        event_type="tryon.job.cache_hit",
                        resource_type="tryon_job",
                        resource_id=hit_job.id,
                        outcome="success",
                        metadata_json={"cached_result_id": str(cached_result.id)},
                    )
                )
                await db.commit()
                await db.refresh(hit_job)
                db.expunge(hit_job)
                db.expunge(cached_result)
                await db.rollback()
                return (
                    await _serialize_job(
                        hit_job, result=cached_result, storage=storage, settings=settings
                    ),
                    False,
                )

        # 6. Cache miss or force_regenerate: inspect queue backpressure (NFR-AVAIL-001)
        try:
            queue_depth = await dispatcher.get_tryon_queue_depth()
        except JobDispatchError as exc:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=503,
                code="SERVICE_UNAVAILABLE",
                message="Async job queue unavailable.",
                retryable=True,
            ) from exc

        if queue_depth >= settings.tryon_queue_backpressure_threshold:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=503,
                code="QUEUE_BACKPRESSURE",
                message="Generation queue is temporarily busy. Please retry shortly.",
                retryable=True,
                headers={"Retry-After": "5"},
            )

        queued_job = TryOnJob(
            user_id=user_id,
            person_profile_id=profile.id,
            person_repr_id=active_repr.id,
            garment_id=garment.id,
            idempotency_key=clean_idem_key,
            force_regenerate=payload.force_regenerate,
            status="queued",
            cache_hit=False,
            cached_result_id=None,
            cache_key=cache_key,
            provider=provider_id,
            model_version=model_version,
            customization_json=customization_payload,
            attempt_count=0,
            queued_at=now,
        )
        db.add(queued_job)
        await db.flush()

        db.add(
            AuditLog(
                actor_user_hash=security.hash_actor_id(user_id),
                event_type="tryon.job.queued",
                resource_type="tryon_job",
                resource_id=queued_job.id,
                outcome="success",
                metadata_json={"force_regenerate": payload.force_regenerate},
            )
        )
        await db.commit()
        await db.refresh(queued_job)
        db.expunge(queued_job)
        await db.rollback()
    except FitMirrorAPIError:
        raise
    except IntegrityError:
        await db.rollback()
        if clean_idem_key:
            raced = (
                await db.execute(
                    select(TryOnJob).where(
                        TryOnJob.user_id == user_id,
                        TryOnJob.idempotency_key == clean_idem_key,
                    )
                )
            ).scalar_one_or_none()
            if raced is not None:
                if not _matches_idempotent_request(
                    raced, payload=payload, customization_payload=customization_payload
                ):
                    await db.rollback()
                    raise FitMirrorAPIError(
                        status_code=409,
                        code="IDEMPOTENCY_KEY_CONFLICT",
                        message=(
                            "Idempotency-Key was already used with different request parameters."
                        ),
                    ) from None
                raced_res = await _load_result_for_job(db, raced)
                db.expunge(raced)
                if raced_res is not None:
                    db.expunge(raced_res)
                await db.rollback()
                return (
                    await _serialize_job(
                        raced, result=raced_res, storage=storage, settings=settings
                    ),
                    True,
                )
        raise FitMirrorAPIError(
            status_code=409,
            code="CONFLICT",
            message="Conflicting try-on job state.",
        ) from None
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("tryon_create_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Try-on job database unavailable.",
            retryable=True,
        ) from exc

    # Enqueue Taskiq job AFTER ACID commit
    try:
        await dispatcher.enqueue_tryon_job(queued_job.id)
    except (JobDispatchError, Exception) as exc:
        logger.warning(
            "tryon_job_dispatch_deferred",
            job_id=str(queued_job.id),
            error_type=type(exc).__name__,
        )

    return (
        await _serialize_job(queued_job, result=None, storage=storage, settings=settings),
        False,
    )


async def get_tryon_job(
    *,
    job_id: UUID,
    user_id: UUID,
    db: AsyncSession,
    storage: ObjectStoragePort,
    settings: Settings,
) -> TryOnJobOut:
    """Poll status and signed preview for an owner-scoped try-on job."""
    try:
        job = (
            await db.execute(
                select(TryOnJob).where(TryOnJob.id == job_id, TryOnJob.user_id == user_id)
            )
        ).scalar_one_or_none()
        if job is None:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="NOT_FOUND",
                message="Try-on job was not found.",
            )
        res_row = await _load_result_for_job(db, job)
        db.expunge(job)
        if res_row is not None:
            db.expunge(res_row)
        await db.rollback()
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("tryon_get_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Try-on job database unavailable.",
            retryable=True,
        ) from exc

    return await _serialize_job(job, result=res_row, storage=storage, settings=settings)


async def regenerate_tryon_job(
    *,
    source_job_id: UUID,
    user_id: UUID,
    idempotency_key: str | None,
    db: AsyncSession,
    security: SecurityManager,
    storage: ObjectStoragePort,
    dispatcher: JobDispatcher,
    settings: Settings,
) -> tuple[TryOnJobOut, bool]:
    """Convenience manual Regenerate cloning original inputs with force_regenerate=True."""
    try:
        source = (
            await db.execute(
                select(TryOnJob).where(
                    TryOnJob.id == source_job_id,
                    TryOnJob.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if source is None:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="NOT_FOUND",
                message="Source try-on job was not found.",
            )
        custom_json = dict(source.customization_json or {})
        gen_settings = custom_json.get("generation_settings") or {}
        customization = custom_json.get("customization") or {}
        req = CreateTryOnJobRequest(
            person_profile_id=source.person_profile_id,
            garment_id=source.garment_id,
            force_regenerate=True,
            generation_settings=gen_settings,
            customization=dict(customization),
        )
        await db.rollback()
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("tryon_regen_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Try-on job database unavailable.",
            retryable=True,
        ) from exc

    return await create_tryon_job(
        user_id=user_id,
        payload=req,
        idempotency_key=idempotency_key,
        db=db,
        security=security,
        storage=storage,
        dispatcher=dispatcher,
        settings=settings,
    )


async def cancel_tryon_job(
    *,
    job_id: UUID,
    user_id: UUID,
    db: AsyncSession,
    security: SecurityManager,
    storage: ObjectStoragePort,
    settings: Settings,
) -> TryOnJobOut:
    """Cancel a still-queued try-on job before inference starts."""
    now = datetime.now(UTC)
    try:
        job = (
            await db.execute(
                select(TryOnJob)
                .where(TryOnJob.id == job_id, TryOnJob.user_id == user_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if job is None:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="NOT_FOUND",
                message="Try-on job was not found.",
            )
        if job.status in TERMINAL_JOB_STATUSES or job.status != "queued":
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=409,
                code="JOB_ALREADY_TERMINAL",
                message="Only queued jobs can be cancelled before execution begins.",
            )

        job.status = "cancelled"
        job.completed_at = now
        db.add(
            AuditLog(
                actor_user_hash=security.hash_actor_id(user_id),
                event_type="tryon.job.cancelled",
                resource_type="tryon_job",
                resource_id=job.id,
                outcome="success",
            )
        )
        await db.commit()
        await db.refresh(job)
        db.expunge(job)
        await db.rollback()
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("tryon_cancel_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Try-on job database unavailable.",
            retryable=True,
        ) from exc

    return await _serialize_job(job, result=None, storage=storage, settings=settings)


async def _get_owned_active_result(
    *,
    result_id: UUID,
    user_id: UUID,
    db: AsyncSession,
) -> TryOnResult:
    now = datetime.now(UTC)
    result = (
        await db.execute(
            select(TryOnResult).where(
                TryOnResult.id == result_id,
                TryOnResult.user_id == user_id,
                TryOnResult.deleted_at.is_(None),
                TryOnResult.expires_at > now,
                TryOnResult.moderation_status == "passed",
            )
        )
    ).scalar_one_or_none()
    if result is None:
        await db.rollback()
        raise FitMirrorAPIError(
            status_code=404,
            code="NOT_FOUND",
            message="Try-on result was not found or has expired.",
        )
    db.expunge(result)
    await db.rollback()
    return result


async def get_tryon_result(
    *,
    result_id: UUID,
    user_id: UUID,
    db: AsyncSession,
    storage: ObjectStoragePort,
    settings: Settings,
) -> TryOnResultOut:
    """Fetch short-lived signed preview URL for a valid, non-expired result."""
    try:
        row = await _get_owned_active_result(result_id=result_id, user_id=user_id, db=db)
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("tryon_result_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Try-on result database unavailable.",
            retryable=True,
        ) from exc

    serialized = await _serialize_result(row, user_id=user_id, storage=storage, settings=settings)
    if serialized is None:
        raise FitMirrorAPIError(
            status_code=404,
            code="NOT_FOUND",
            message="Try-on result was not found or has expired.",
        )
    return serialized


async def get_tryon_result_export_url(
    *,
    result_id: UUID,
    user_id: UUID,
    db: AsyncSession,
    storage: ObjectStoragePort,
    settings: Settings,
) -> TryOnExportUrlOut:
    """Issue short-lived download attachment URL preserving provenance metadata."""
    try:
        row = await _get_owned_active_result(result_id=result_id, user_id=user_id, db=db)
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("tryon_export_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Try-on result database unavailable.",
            retryable=True,
        ) from exc

    try:
        signed = await storage.create_presigned_get(
            row.preview_s3_key,
            owner_user_id=user_id,
            expires_seconds=settings.s3_presign_preview_get_ttl_seconds,
            response_content_disposition=f'attachment; filename="fitmirror-tryon-{row.id}.webp"',
        )
    except ObjectStorageError as exc:
        raise FitMirrorAPIError(
            status_code=503 if exc.retryable else 404,
            code="SERVICE_UNAVAILABLE" if exc.retryable else "NOT_FOUND",
            message=exc.message,
            retryable=exc.retryable,
        ) from exc

    return TryOnExportUrlOut(
        result_id=row.id,
        url=signed.url,
        expires_at=signed.expires_at,
        ai_disclosure_badge=AI_DISCLOSURE_BADGE_TEXT,
        provenance_status=row.provenance_status,  # type: ignore[arg-type]
    )
