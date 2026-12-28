"""Taskiq + Redis JobDispatcher implementation isolating domain services from broker details."""

from __future__ import annotations

from uuid import UUID

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError
from taskiq import AsyncBroker

from app.core.config import Settings
from app.ports.job_dispatcher import JobDispatchError, QueueNames
from app.workers import broker as broker_module
from app.workers.cpu_tasks import (
    extract_garment_task,
    run_tryon_job_task,
    validate_person_profile_task,
)
from app.workers.maintenance_tasks import (
    hourly_recovery_sweep_task,
    purge_deletion_request_task,
    unsaved_preview_expiry_sweep_task,
)

logger = structlog.get_logger(__name__)


class TaskiqJobDispatcher:
    """Concrete JobDispatcher backed by Taskiq ListQueueBroker on Redis 7."""

    def __init__(
        self,
        *,
        redis_client: Redis,
        settings: Settings | None = None,
        maintenance_broker: AsyncBroker | None = None,
        cpu_broker: AsyncBroker | None = None,
    ) -> None:
        self._redis = redis_client
        if settings is not None:
            self._maintenance_broker = maintenance_broker or broker_module.build_redis_broker(
                queue_name=QueueNames.MAINTENANCE,
                settings=settings,
                max_retries=3,
            )
            self._cpu_broker = cpu_broker or broker_module.build_redis_broker(
                queue_name=QueueNames.CPU_TASKS,
                settings=settings,
                max_retries=2,
            )
        else:
            self._maintenance_broker = maintenance_broker or broker_module.maintenance_broker
            self._cpu_broker = cpu_broker or broker_module.cpu_broker

    async def startup(self) -> None:
        """Open producer connections on API lifespan startup."""
        await self._maintenance_broker.startup()
        await self._cpu_broker.startup()

    async def shutdown(self) -> None:
        """Close producer connections cleanly on API lifespan shutdown."""
        await self._maintenance_broker.shutdown()
        await self._cpu_broker.shutdown()

    async def enqueue_person_validation(self, profile_id: UUID, upload_id: str) -> str:
        try:
            task = (
                await validate_person_profile_task.kicker()
                .with_broker(self._cpu_broker)
                .kiq(str(profile_id), upload_id)
            )
            return task.task_id
        except Exception as exc:
            logger.error(
                "taskiq_enqueue_failed",
                queue=QueueNames.CPU_TASKS,
                error_type=type(exc).__name__,
            )
            raise JobDispatchError("Failed to enqueue person validation task.") from exc

    async def enqueue_garment_extraction(
        self,
        garment_id: UUID,
        upload_id: str,
        crop_bbox: list[float] | None,
    ) -> str:
        try:
            task = (
                await extract_garment_task.kicker()
                .with_broker(self._cpu_broker)
                .kiq(str(garment_id), upload_id, crop_bbox)
            )
            return task.task_id
        except Exception as exc:
            logger.error(
                "taskiq_enqueue_failed",
                queue=QueueNames.CPU_TASKS,
                error_type=type(exc).__name__,
            )
            raise JobDispatchError("Failed to enqueue garment extraction task.") from exc

    async def enqueue_tryon_job(self, job_id: UUID) -> str:
        try:
            task = (
                await run_tryon_job_task.kicker()
                .with_broker(self._cpu_broker)
                .kiq(str(job_id))
            )
            return task.task_id
        except Exception as exc:
            logger.error(
                "taskiq_enqueue_failed",
                queue=QueueNames.CPU_TASKS,
                error_type=type(exc).__name__,
            )
            raise JobDispatchError("Failed to enqueue try-on job.") from exc

    async def enqueue_deletion_purge(self, deletion_request_id: UUID) -> str:
        try:
            task = (
                await purge_deletion_request_task.kicker()
                .with_broker(self._maintenance_broker)
                .kiq(str(deletion_request_id))
            )
            return task.task_id
        except Exception as exc:
            logger.error(
                "taskiq_enqueue_failed",
                queue=QueueNames.MAINTENANCE,
                error_type=type(exc).__name__,
            )
            raise JobDispatchError("Failed to enqueue deletion purge task.") from exc

    async def enqueue_hourly_recovery_sweep(self) -> str:
        try:
            task = (
                await hourly_recovery_sweep_task.kicker()
                .with_broker(self._maintenance_broker)
                .kiq()
            )
            return task.task_id
        except Exception as exc:
            logger.error(
                "taskiq_enqueue_failed",
                queue=QueueNames.MAINTENANCE,
                error_type=type(exc).__name__,
            )
            raise JobDispatchError("Failed to enqueue hourly recovery sweep.") from exc

    async def enqueue_preview_expiry_sweep(self) -> str:
        try:
            task = (
                await unsaved_preview_expiry_sweep_task.kicker()
                .with_broker(self._maintenance_broker)
                .kiq()
            )
            return task.task_id
        except Exception as exc:
            logger.error(
                "taskiq_enqueue_failed",
                queue=QueueNames.MAINTENANCE,
                error_type=type(exc).__name__,
            )
            raise JobDispatchError("Failed to enqueue preview expiry sweep.") from exc

    async def get_queue_depth(self, queue_name: str) -> int:
        try:
            return int(await self._redis.llen(queue_name))
        except (RedisError, OSError, TimeoutError) as exc:
            logger.error(
                "queue_depth_lookup_failed",
                queue=queue_name,
                error_type=type(exc).__name__,
            )
            raise JobDispatchError("Queue depth lookup unavailable.") from exc

    async def get_tryon_queue_depth(self) -> int:
        return await self.get_queue_depth(QueueNames.CPU_TASKS)
