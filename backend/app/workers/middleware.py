"""Taskiq middleware for structured telemetry, execution timing, and DLQ capture."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from typing import Any

import structlog
from redis.exceptions import RedisError
from taskiq import TaskiqMessage, TaskiqMiddleware, TaskiqResult

logger = structlog.get_logger(__name__)

DLQ_MAX_ENTRIES = 1000


class FitMirrorTaskiqMiddleware(TaskiqMiddleware):
    """Emit non-PII worker execution metrics and record failures onto Redis DLQ lists."""

    def __init__(self, *, queue_name: str) -> None:
        super().__init__()
        self._queue_name = queue_name

    async def pre_execute(self, message: TaskiqMessage) -> TaskiqMessage:
        message.labels["_started_monotonic"] = f"{time.perf_counter():.6f}"
        logger.info(
            "taskiq_task_started",
            queue_name=self._queue_name,
            task_name=message.task_name,
            task_id=message.task_id,
        )
        return message

    async def post_execute(self, message: TaskiqMessage, result: TaskiqResult[Any]) -> None:
        started_raw = message.labels.get("_started_monotonic")
        duration_ms = (
            int((time.perf_counter() - float(started_raw)) * 1000)
            if started_raw is not None
            else None
        )
        logger.info(
            "taskiq_task_finished",
            queue_name=self._queue_name,
            task_name=message.task_name,
            task_id=message.task_id,
            is_err=result.is_err,
            duration_ms=duration_ms,
        )

    async def on_error(
        self,
        message: TaskiqMessage,
        result: TaskiqResult[Any],
        exception: BaseException,
    ) -> None:
        logger.error(
            "taskiq_task_failed",
            queue_name=self._queue_name,
            task_name=message.task_name,
            task_id=message.task_id,
            error_type=type(exception).__name__,
        )
        redis_client = getattr(self.broker.state, "redis_client", None)
        if redis_client is None:
            return
        dlq_key = f"dlq:{self._queue_name}"
        entry = json.dumps(
            {
                "task_id": message.task_id,
                "task_name": message.task_name,
                "queue_name": self._queue_name,
                "error_type": type(exception).__name__,
                "failed_at": datetime.now(UTC).isoformat(),
            }
        )
        try:
            async with redis_client.pipeline(transaction=True) as pipe:
                pipe.lpush(dlq_key, entry)
                pipe.ltrim(dlq_key, 0, DLQ_MAX_ENTRIES - 1)
                await pipe.execute()
        except (RedisError, OSError) as dlq_exc:
            logger.warning(
                "taskiq_dlq_record_failed",
                queue_name=self._queue_name,
                error_type=type(dlq_exc).__name__,
            )
