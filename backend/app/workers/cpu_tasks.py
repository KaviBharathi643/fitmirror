"""Taskiq cpu_tasks queue implementations (M1.3 person validation + M1.4/M1.5 stubs)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from taskiq import Context, TaskiqDepends

from app.modules.garments.extraction_pipeline import process_confirmed_garment_upload
from app.modules.profiles.representation_pipeline import process_confirmed_profile_upload
from app.modules.tryon.worker_pipeline import execute_tryon_job
from app.workers.broker import cpu_broker


@cpu_broker.task(task_name="cpu.validate_person_profile", retry_on_error=True)
async def validate_person_profile_task(
    profile_id: str,
    upload_id: str,
    context: Annotated[Context, TaskiqDepends()],
) -> dict[str, object]:
    """Execute sanitization, validation gates, and versioned repr creation in cpu_tasks."""
    session_factory = context.state.session_factory
    storage = context.state.storage
    security = context.state.security_manager
    settings = context.state.settings

    async with session_factory() as db:
        outcome = await process_confirmed_profile_upload(
            profile_id=UUID(profile_id),
            upload_id=upload_id,
            db=db,
            storage=storage,
            security=security,
            settings=settings,
        )
    return {
        "profile_id": str(outcome.profile_id),
        "validation_status": outcome.validation_status,
        "active_repr_id": str(outcome.active_repr_id) if outcome.active_repr_id else None,
        "repr_version": outcome.repr_version,
        "rejection_code": outcome.rejection_code,
        "idempotent_skip": outcome.idempotent_skip,
    }


@cpu_broker.task(task_name="cpu.extract_garment", retry_on_error=True)
async def extract_garment_task(
    garment_id: str,
    upload_id: str,
    crop_bbox: list[float] | None = None,
    context: Annotated[Context, TaskiqDepends()] = ...,  # type: ignore[assignment]
) -> dict[str, object]:
    """Execute garment binary sanitization and pluggable segmentation/classification."""
    session_factory = context.state.session_factory
    storage = context.state.storage
    security = context.state.security_manager
    settings = context.state.settings

    async with session_factory() as db:
        out = await process_confirmed_garment_upload(
            garment_id=UUID(garment_id),
            upload_id=upload_id,
            crop_bbox=crop_bbox,
            db=db,
            storage=storage,
            security=security,
            settings=settings,
        )
    return {
        "garment_id": str(out.garment_id),
        "extraction_status": out.extraction_status,
        "is_tryon_supported": out.is_tryon_supported,
        "mask_generated": out.mask_generated,
        "model_unavailable": out.model_unavailable,
        "rejection_reason": out.rejection_reason,
        "idempotent_skip": out.idempotent_skip,
    }


@cpu_broker.task(task_name="cpu.run_tryon_job")
async def run_tryon_job_task(
    job_id: str,
    context: Annotated[Context, TaskiqDepends()] = ...,  # type: ignore[assignment]
) -> dict[str, object]:
    """Execute async virtual try-on generation, moderation, provenance & caching."""
    session_factory = context.state.session_factory
    storage = context.state.storage
    security = context.state.security_manager
    settings = context.state.settings
    provider = getattr(context.state, "tryon_provider", None)

    async with session_factory() as db:
        out = await execute_tryon_job(
            job_id=UUID(job_id),
            db=db,
            storage=storage,
            security=security,
            settings=settings,
            provider=provider,
        )
    return {
        "job_id": str(out.job_id),
        "status": out.status,
        "attempt_count": out.attempt_count,
        "result_id": str(out.result_id) if out.result_id else None,
        "error_code": out.error_code,
        "idempotent_skip": out.idempotent_skip,
    }
