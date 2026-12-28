"""Taskiq async try-on generation worker pipeline (`cpu.run_tryon_job`).

Enforces strict invariants from AI_ENGINE_SPEC, DATABASE_SCHEMA & SECURITY_AND_PRIVACY:
- Always uses the original `PersonRepresentation.canonical_s3_key` (never chains generated
  preview images back as identity source).
- Enforces configurable `90s` hard timeout (`tryon_job_timeout_seconds`).
- Retries transient provider errors/timeouts once (`tryon_transient_max_retries=1`), recording
  `retrying` state and bounded `attempt_count`.
- Respects `cancelled` state both before start and before result persistence.
- Runs post-generation output moderation BEFORE storing in `previews/unsaved/` or creating
  `tryon_results` / `generation_cache`. Blocked outputs are NEVER persisted or exposed.
- Embeds honest C2PA/IPTC provenance post-encode and sets `expires_at = now + 7 days`.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import structlog
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import SecurityManager
from app.models.garments import Garment, GarmentAsset
from app.models.privacy import AuditLog
from app.models.profiles import PersonProfile, PersonRepresentation
from app.models.tryon import GenerationCache, TryOnJob, TryOnResult
from app.modules.tryon.providers import resolve_tryon_provider
from app.modules.tryon.safety_provenance import (
    DefaultOutputModerationBackend,
    DefaultProvenanceEmbedder,
)
from app.ports.object_storage import (
    ObjectStorageError,
    ObjectStoragePort,
    unsaved_preview_key,
)
from app.ports.tryon_provider import (
    OutputModerationPort,
    ProvenanceEmbedderPort,
    ProviderTimeoutError,
    TryOnGenerationRequest,
    TryOnGenerationResponse,
    TryOnProviderError,
    TryOnProviderPort,
)

logger = structlog.get_logger(__name__)

TERMINAL_JOB_STATUSES = frozenset({"succeeded", "failed", "timed_out", "cancelled"})


@dataclass(frozen=True, slots=True)
class TryOnWorkerOutcome:
    """Structured telemetry result returned by `execute_tryon_job`."""

    job_id: UUID
    status: str
    attempt_count: int = 0
    result_id: UUID | None = None
    error_code: str | None = None
    idempotent_skip: bool = False


async def _load_garment_input_bytes(
    db: AsyncSession,
    *,
    garment: Garment,
    storage: ObjectStoragePort,
) -> bytes | None:
    """Load clean isolated or sanitized original garment bytes (preferred role order)."""
    assets = (
        await db.execute(select(GarmentAsset).where(GarmentAsset.garment_id == garment.id))
    ).scalars().all()
    priority = {"isolated_clean": 0, "sanitized_original": 1, "thumbnail": 2}
    ordered = sorted(
        (a for a in assets if a.asset_role != "segmentation_mask" and a.s3_key),
        key=lambda a: priority.get(a.asset_role, 99),
    )
    if not ordered:
        return None
    owner_uid = garment.owner_user_id if not garment.is_system_catalog else None
    return await storage.get_object_bytes(ordered[0].s3_key, owner_user_id=owner_uid)


async def _mark_job_failed(
    db: AsyncSession,
    *,
    job_id: UUID,
    actor_hash: str,
    status: str,
    error_code: str,
    error_message: str,
    attempt_count: int,
    started_at: datetime,
    duration_ms: int,
    audit_event: str,
) -> TryOnWorkerOutcome:
    now = datetime.now(UTC)
    await db.execute(
        update(TryOnJob)
        .where(TryOnJob.id == job_id, TryOnJob.status != "cancelled")
        .values(
            status=status,
            error_code=error_code,
            error_message=error_message,
            attempt_count=attempt_count,
            started_at=started_at,
            completed_at=now,
            duration_ms=duration_ms,
        )
    )
    db.add(
        AuditLog(
            actor_user_hash=actor_hash,
            event_type=audit_event,
            resource_type="tryon_job",
            resource_id=job_id,
            outcome="denied" if error_code == "MODERATION_BLOCKED" else "error",
            metadata_json={"error_code": error_code, "attempts": attempt_count},
        )
    )
    await db.commit()
    return TryOnWorkerOutcome(
        job_id=job_id,
        status=status,
        attempt_count=attempt_count,
        error_code=error_code,
    )


async def execute_tryon_job(
    *,
    job_id: UUID,
    db: AsyncSession,
    storage: ObjectStoragePort,
    security: SecurityManager,
    settings: Settings,
    provider: TryOnProviderPort | None = None,
    moderation: OutputModerationPort | None = None,
    provenance: ProvenanceEmbedderPort | None = None,
) -> TryOnWorkerOutcome:
    """Execute one async `tryon_jobs` item end-to-end with timeout, retry & moderation."""
    wall_start = time.perf_counter()
    resolved_moderation = moderation or DefaultOutputModerationBackend(settings)
    resolved_provenance = provenance or DefaultProvenanceEmbedder(settings)

    # 1. Atomically claim queued/retrying job or skip duplicate/terminal deliveries
    job = (
        await db.execute(select(TryOnJob).where(TryOnJob.id == job_id).with_for_update())
    ).scalar_one_or_none()
    if job is None:
        await db.rollback()
        return TryOnWorkerOutcome(job_id=job_id, status="not_found", idempotent_skip=True)

    resolved_provider = provider or resolve_tryon_provider(
        settings, provider_override=job.provider
    )

    if job.status in TERMINAL_JOB_STATUSES or job.cache_hit:
        outcome = TryOnWorkerOutcome(
            job_id=job.id,
            status=job.status,
            attempt_count=job.attempt_count,
            error_code=job.error_code,
            idempotent_skip=True,
        )
        await db.rollback()
        return outcome

    user_id = job.user_id
    actor_hash = security.hash_actor_id(user_id)
    started_at = job.started_at or datetime.now(UTC)

    job.status = "processing"
    job.started_at = started_at
    await db.commit()

    # 2. Load authoritative original PersonRepresentation & Garment inputs
    profile = (
        await db.execute(
            select(PersonProfile).where(
                PersonProfile.id == job.person_profile_id,
                PersonProfile.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    person_repr = (
        await db.execute(
            select(PersonRepresentation).where(
                PersonRepresentation.id == job.person_repr_id,
                PersonRepresentation.status == "ready",
            )
        )
    ).scalar_one_or_none()
    garment = (
        await db.execute(
            select(Garment).where(
                Garment.id == job.garment_id,
                Garment.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()

    if (
        profile is None
        or person_repr is None
        or garment is None
        or profile.validation_status != "ready"
        or garment.extraction_status != "ready"
        or not garment.is_tryon_supported
    ):
        await db.rollback()
        elapsed = int((time.perf_counter() - wall_start) * 1000)
        return await _mark_job_failed(
            db,
            job_id=job_id,
            actor_hash=actor_hash,
            status="failed",
            error_code="INPUT_NO_LONGER_READY",
            error_message="Selected profile or garment is no longer ready for generation.",
            attempt_count=0,
            started_at=started_at,
            duration_ms=elapsed,
            audit_event="tryon.job.failed",
        )

    try:
        person_owner = profile.user_id if not profile.is_sample_model else None
        person_bytes = await storage.get_object_bytes(
            person_repr.canonical_s3_key,
            owner_user_id=person_owner,
        )
        garment_bytes = await _load_garment_input_bytes(db, garment=garment, storage=storage)
    except ObjectStorageError as exc:
        await db.rollback()
        elapsed = int((time.perf_counter() - wall_start) * 1000)
        return await _mark_job_failed(
            db,
            job_id=job_id,
            actor_hash=actor_hash,
            status="failed",
            error_code=exc.code,
            error_message="Required source assets could not be loaded from private storage.",
            attempt_count=0,
            started_at=started_at,
            duration_ms=elapsed,
            audit_event="tryon.job.failed",
        )

    custom_json = dict(job.customization_json or {})
    gen_settings = dict(custom_json.get("generation_settings") or {})
    user_customization = dict(custom_json.get("customization") or {})
    target_resolution = str(
        gen_settings.get("target_resolution", settings.tryon_default_resolution)
    )

    req = TryOnGenerationRequest(
        person_image_bytes=person_bytes,
        garment_image_bytes=garment_bytes or b"",
        garment_category=garment.category,
        garment_subcategory=garment.subcategory,
        framing_type=profile.framing_type,
        target_resolution=target_resolution,
        force_regenerate=job.force_regenerate,
        customization=user_customization,
    )

    gen_request_meta = (
        job.person_profile_id,
        job.person_repr_id,
        job.garment_id,
        job.cache_key,
        job.force_regenerate,
    )
    await db.rollback()

    # 3. Execute inference with configurable timeout (90s) and 1x auto-retry on transient failure
    max_attempts = 1 + max(0, settings.tryon_transient_max_retries)
    attempts = 0
    gen_resp: TryOnGenerationResponse | None = None
    last_error: TryOnProviderError | None = None

    for attempt in range(1, max_attempts + 1):
        # Abort before calling external inference if user cancelled while queued/retrying
        current_status = (
            await db.execute(select(TryOnJob.status).where(TryOnJob.id == job_id))
        ).scalar_one_or_none()
        await db.rollback()
        if current_status == "cancelled":
            return TryOnWorkerOutcome(
                job_id=job_id,
                status="cancelled",
                attempt_count=attempts,
                idempotent_skip=True,
            )

        attempts = attempt
        if attempt > 1:
            await db.execute(
                update(TryOnJob)
                .where(TryOnJob.id == job_id, TryOnJob.status != "cancelled")
                .values(status="retrying", attempt_count=attempts)
            )
            await db.commit()
        else:
            await db.execute(
                update(TryOnJob)
                .where(TryOnJob.id == job_id, TryOnJob.status != "cancelled")
                .values(attempt_count=attempts)
            )
            await db.commit()

        try:
            gen_resp = await asyncio.wait_for(
                resolved_provider.generate(req),
                timeout=settings.tryon_job_timeout_seconds,
            )
            last_error = None
            break
        except TimeoutError:
            last_error = ProviderTimeoutError(
                f"Generation exceeded {settings.tryon_job_timeout_seconds:.0f}s timeout."
            )
            logger.warning(
                "tryon_attempt_timeout",
                job_id=str(job_id),
                attempt=attempts,
                max_attempts=max_attempts,
            )
            if attempt < max_attempts:
                continue
        except TryOnProviderError as exc:
            last_error = exc
            logger.warning(
                "tryon_attempt_provider_error",
                job_id=str(job_id),
                attempt=attempts,
                code=exc.code,
                retryable=exc.retryable,
            )
            if exc.retryable and attempt < max_attempts:
                continue
            break

    if gen_resp is None or last_error is not None:
        elapsed = int((time.perf_counter() - wall_start) * 1000)
        err = last_error or TryOnProviderError(
            code="PROVIDER_EXECUTION_FAILED",
            message="Virtual try-on generation failed.",
        )
        final_status = "timed_out" if err.code == "PROVIDER_TIMEOUT" else "failed"
        return await _mark_job_failed(
            db,
            job_id=job_id,
            actor_hash=actor_hash,
            status=final_status,
            error_code=err.code,
            error_message=err.message,
            attempt_count=attempts,
            started_at=started_at,
            duration_ms=elapsed,
            audit_event=f"tryon.job.{final_status}",
        )

    # 4. Post-generation moderation gate BEFORE storing any preview in S3 or DB
    await db.execute(
        update(TryOnJob)
        .where(TryOnJob.id == job_id, TryOnJob.status != "cancelled")
        .values(status="moderating")
    )
    await db.commit()

    mod_outcome = await resolved_moderation.check_output(gen_resp.image_bytes)
    if not mod_outcome.passed:
        elapsed = int((time.perf_counter() - wall_start) * 1000)
        return await _mark_job_failed(
            db,
            job_id=job_id,
            actor_hash=actor_hash,
            status="failed",
            error_code=mod_outcome.reason_code or "MODERATION_BLOCKED",
            error_message=(
                mod_outcome.reason_message
                or "Generated image failed automated safety screening and was discarded."
            ),
            attempt_count=attempts,
            started_at=started_at,
            duration_ms=elapsed,
            audit_event="tryon.moderation.blocked",
        )

    # 5. Re-encode WebP cleanly and embed honest C2PA / IPTC metadata post-encode
    prov_outcome = await resolved_provenance.finalize_image(gen_resp.image_bytes)
    preview_key = unsaved_preview_key(user_id, job_id, "webp")
    await storage.put_object_bytes(
        preview_key,
        prov_outcome.image_bytes,
        content_type="image/webp",
        owner_user_id=user_id,
    )

    # 6. Atomically persist TryOnResult, GenerationCache & succeeded status
    try:
        locked_job = (
            await db.execute(select(TryOnJob).where(TryOnJob.id == job_id).with_for_update())
        ).scalar_one_or_none()
        if locked_job is None or locked_job.status == "cancelled":
            await db.rollback()
            await storage.delete_objects([preview_key])
            return TryOnWorkerOutcome(
                job_id=job_id,
                status="cancelled" if locked_job else "not_found",
                attempt_count=attempts,
                idempotent_skip=True,
            )

        if locked_job.status == "succeeded":
            existing_res = (
                await db.execute(select(TryOnResult.id).where(TryOnResult.job_id == job_id))
            ).scalar_one_or_none()
            await db.rollback()
            return TryOnWorkerOutcome(
                job_id=job_id,
                status="succeeded",
                attempt_count=locked_job.attempt_count,
                result_id=existing_res,
                idempotent_skip=True,
            )

        now = datetime.now(UTC)
        expires_at = now + timedelta(days=settings.unsaved_preview_ttl_days)
        elapsed = int((time.perf_counter() - wall_start) * 1000)

        p_profile_id, _p_repr_id, g_id, c_key, _force_regen = gen_request_meta
        result_row = TryOnResult(
            job_id=job_id,
            user_id=user_id,
            person_profile_id=p_profile_id,
            garment_id=g_id,
            preview_s3_key=preview_key,
            width_px=prov_outcome.width_px,
            height_px=prov_outcome.height_px,
            provenance_status=prov_outcome.provenance_status,
            moderation_status="passed",
            expires_at=expires_at,
        )
        db.add(result_row)
        await db.flush()

        cache_upsert = (
            pg_insert(GenerationCache)
            .values(
                cache_key=c_key,
                user_id=user_id,
                result_id=result_row.id,
                hit_count=0,
                expires_at=expires_at,
                updated_at=now,
            )
            .on_conflict_do_update(
                index_elements=["cache_key"],
                set_={
                    "user_id": user_id,
                    "result_id": result_row.id,
                    "expires_at": expires_at,
                    "updated_at": now,
                },
            )
        )
        await db.execute(cache_upsert)

        locked_job.status = "succeeded"
        locked_job.attempt_count = attempts
        locked_job.provider = gen_resp.provider_id
        locked_job.model_version = gen_resp.model_version
        locked_job.error_code = None
        locked_job.error_message = None
        locked_job.completed_at = now
        locked_job.duration_ms = elapsed
        locked_job.estimated_cost_usd = gen_resp.estimated_cost_usd

        db.add(
            AuditLog(
                actor_user_hash=actor_hash,
                event_type="tryon.job.succeeded",
                resource_type="tryon_job",
                resource_id=job_id,
                outcome="success",
                metadata_json={
                    "provider": gen_resp.provider_id,
                    "provenance": prov_outcome.provenance_status,
                    "duration_ms": elapsed,
                },
            )
        )
        await db.commit()
        return TryOnWorkerOutcome(
            job_id=job_id,
            status="succeeded",
            attempt_count=attempts,
            result_id=result_row.id,
        )
    except Exception:
        await db.rollback()
        try:
            await storage.delete_objects([preview_key])
        except Exception as cleanup_exc:
            logger.warning(
                "tryon_preview_orphan_cleanup_failed",
                job_id=str(job_id),
                error_type=type(cleanup_exc).__name__,
            )
        raise


async def recover_stuck_queued_tryon_jobs(
    *,
    db: AsyncSession,
    storage: ObjectStoragePort,
    security: SecurityManager,
    settings: Settings,
    provider: TryOnProviderPort | None = None,
    stale_after_seconds: int = 120,
    batch_limit: int = 10,
) -> int:
    """Re-drive stale queued jobs whose Redis Taskiq dispatch failed after DB commit."""
    cutoff = datetime.now(UTC) - timedelta(seconds=stale_after_seconds)
    job_ids = (
        await db.execute(
            select(TryOnJob.id)
            .where(
                TryOnJob.status == "queued",
                TryOnJob.cache_hit.is_(False),
                TryOnJob.queued_at <= cutoff,
            )
            .order_by(TryOnJob.queued_at.asc())
            .limit(batch_limit)
        )
    ).scalars().all()
    await db.rollback()

    processed = 0
    for jid in job_ids:
        await execute_tryon_job(
            job_id=jid,
            db=db,
            storage=storage,
            security=security,
            settings=settings,
            provider=provider,
        )
        processed += 1
    return processed
