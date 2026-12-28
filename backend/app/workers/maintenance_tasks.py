"""Taskiq maintenance tasks for 72h deletion purge, recovery sweep, and 7d expiry."""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated
from uuid import UUID

from taskiq import Context, TaskiqDepends

from app.modules.garments.service import recover_pending_garment_extractions
from app.modules.privacy.deletion_service import (
    execute_deletion_purge,
    run_hourly_deletion_recovery_sweep,
    run_unsaved_preview_expiry_sweep,
)
from app.modules.profiles.representation_pipeline import recover_pending_profile_validations
from app.modules.tryon.worker_pipeline import recover_stuck_queued_tryon_jobs
from app.workers.broker import maintenance_broker


@maintenance_broker.task(task_name="privacy.purge_deletion_request", retry_on_error=True)
async def purge_deletion_request_task(
    deletion_request_id: str,
    context: Annotated[Context, TaskiqDepends()],
) -> dict[str, object]:
    """Execute idempotent Layer 1 S3 + Layer 3 PostgreSQL PII purge for one deletion request."""
    session_factory = context.state.session_factory
    storage = context.state.storage
    async with session_factory() as db:
        summary = await execute_deletion_purge(
            deletion_request_id=UUID(deletion_request_id),
            db=db,
            storage=storage,
        )
    return {
        "deletion_request_id": str(summary.deletion_request_id),
        "status": summary.status,
        "already_completed": summary.already_completed,
        "deleted_s3_count": summary.deleted_s3_count,
        "failed_s3_count": summary.failed_s3_count,
    }


@maintenance_broker.task(task_name="privacy.hourly_recovery_sweep", retry_on_error=True)
async def hourly_recovery_sweep_task(
    context: Annotated[Context, TaskiqDepends()],
) -> dict[str, object]:
    """Recover deferred/failed deletion requests and emit 72h SLA alerts."""
    session_factory = context.state.session_factory
    storage = context.state.storage
    settings = context.state.settings
    security = context.state.security_manager
    async with session_factory() as db:
        summary = await run_hourly_deletion_recovery_sweep(
            db=db,
            storage=storage,
            settings=settings,
        )
        recovered_profiles = await recover_pending_profile_validations(
            db=db,
            storage=storage,
            security=security,
            settings=settings,
        )
        recovered_garments = await recover_pending_garment_extractions(
            db=db,
            storage=storage,
            security=security,
            settings=settings,
        )
        recovered_tryon_jobs = await recover_stuck_queued_tryon_jobs(
            db=db,
            storage=storage,
            security=security,
            settings=settings,
        )
    return {
        "processed_count": summary.processed_count,
        "completed_count": summary.completed_count,
        "retry_count": summary.retry_count,
        "breached_count": len(summary.sla_alerts.breached_ids),
        "approaching_count": len(summary.sla_alerts.approaching_ids),
        "recovered_profiles": recovered_profiles,
        "recovered_garments": recovered_garments,
        "recovered_tryon_jobs": recovered_tryon_jobs,
    }


@maintenance_broker.task(task_name="privacy.unsaved_preview_expiry_sweep", retry_on_error=True)
async def unsaved_preview_expiry_sweep_task(
    context: Annotated[Context, TaskiqDepends()],
) -> dict[str, int]:
    """Sweep expired unsaved try-on previews (>7 days) from S3 and PostgreSQL."""
    session_factory = context.state.session_factory
    storage = context.state.storage
    security = context.state.security_manager
    async with session_factory() as db:
        summary = await run_unsaved_preview_expiry_sweep(
            db=db,
            storage=storage,
            security=security,
        )
    return asdict(summary)
