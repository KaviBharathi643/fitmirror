"""Taskiq cpu_tasks queue stubs reserved cleanly for M1.3-M1.5 pipelines."""

from __future__ import annotations

from app.workers.broker import cpu_broker


@cpu_broker.task(task_name="cpu.validate_person_profile")
async def validate_person_profile_task(profile_id: str, upload_id: str) -> None:
    """Person sanitization and validation task placeholder (implemented in M1.3)."""
    raise NotImplementedError(
        f"Person validation pipeline is scheduled for M1.3 (profile_id={profile_id})."
    )


@cpu_broker.task(task_name="cpu.extract_garment")
async def extract_garment_task(
    garment_id: str,
    upload_id: str,
    crop_bbox: list[float] | None = None,
) -> None:
    """Garment segmentation & extraction task placeholder (implemented in M1.4)."""
    raise NotImplementedError(
        f"Garment extraction pipeline is scheduled for M1.4 (garment_id={garment_id})."
    )


@cpu_broker.task(task_name="cpu.run_tryon_job")
async def run_tryon_job_task(job_id: str) -> None:
    """Virtual try-on execution task placeholder (implemented in M1.5)."""
    raise NotImplementedError(
        f"Virtual try-on execution pipeline is scheduled for M1.5 (job_id={job_id})."
    )
