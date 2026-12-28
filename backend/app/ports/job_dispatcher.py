"""Queue dispatcher port isolating domain services from Taskiq/Redis internals."""

from __future__ import annotations

from typing import Protocol, runtime_checkable
from uuid import UUID


class QueueNames:
    """Logical queue partitions separating fast CPU/maintenance tasks from heavy AI work."""

    CPU_TASKS = "cpu_tasks"
    MAINTENANCE = "maintenance"


class JobDispatchError(Exception):
    """Raised when enqueuing or inspecting async background jobs fails."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.code = "JOB_DISPATCH_FAILED"
        self.message = message
        self.retryable = retryable


@runtime_checkable
class JobDispatcher(Protocol):
    """Port isolating domain modules from Taskiq/Redis or future Celery swaps (ADR-022)."""

    async def enqueue_person_validation(self, profile_id: UUID, upload_id: str) -> str: ...

    async def enqueue_garment_extraction(
        self,
        garment_id: UUID,
        upload_id: str,
        crop_bbox: list[float] | None,
    ) -> str: ...

    async def enqueue_tryon_job(self, job_id: UUID) -> str: ...

    async def enqueue_deletion_purge(self, deletion_request_id: UUID) -> str: ...

    async def enqueue_hourly_recovery_sweep(self) -> str: ...

    async def enqueue_preview_expiry_sweep(self) -> str: ...

    async def get_queue_depth(self, queue_name: str) -> int: ...

    async def get_tryon_queue_depth(self) -> int: ...
