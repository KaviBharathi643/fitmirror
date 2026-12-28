"""Periodic maintenance scheduler dispatching Taskiq recovery and 7d preview sweeps.

Runs as a lightweight standalone container (`python -m app.workers.scheduler`) that
enqueues idempotent maintenance jobs onto Redis queues handled by `worker-maintenance`.
"""

from __future__ import annotations

import asyncio
import signal

import structlog

from app.adapters.taskiq_dispatcher import TaskiqJobDispatcher
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.redis import build_redis_client

logger = structlog.get_logger(__name__)

RECOVERY_INTERVAL_SECONDS = 3600  # 1 hour
PREVIEW_SWEEP_INTERVAL_SECONDS = 21600  # 6 hours


async def run_scheduler_loop(stop_event: asyncio.Event | None = None) -> None:
    """Dispatch periodic recovery & 7d expiry sweeps cleanly until shutdown."""
    configure_logging()
    settings = get_settings()
    redis_client = build_redis_client(settings)
    dispatcher = TaskiqJobDispatcher(redis_client=redis_client, settings=settings)
    await dispatcher.startup()

    shutdown_flag = stop_event or asyncio.Event()
    last_recovery_at = 0.0
    last_preview_sweep_at = 0.0

    logger.info(
        "fitmirror_scheduler_started",
        recovery_interval_sec=RECOVERY_INTERVAL_SECONDS,
        preview_sweep_interval_sec=PREVIEW_SWEEP_INTERVAL_SECONDS,
    )
    try:
        while not shutdown_flag.is_set():
            now = asyncio.get_running_loop().time()
            if last_recovery_at == 0.0 or (now - last_recovery_at) >= RECOVERY_INTERVAL_SECONDS:
                try:
                    task_id = await dispatcher.enqueue_hourly_recovery_sweep()
                    last_recovery_at = now
                    logger.info("scheduler_enqueued_recovery_sweep", task_id=task_id)
                except Exception as exc:
                    logger.error(
                        "scheduler_recovery_dispatch_failed",
                        error_type=type(exc).__name__,
                    )

            if (
                last_preview_sweep_at == 0.0
                or (now - last_preview_sweep_at) >= PREVIEW_SWEEP_INTERVAL_SECONDS
            ):
                try:
                    task_id = await dispatcher.enqueue_preview_expiry_sweep()
                    last_preview_sweep_at = now
                    logger.info("scheduler_enqueued_preview_sweep", task_id=task_id)
                except Exception as exc:
                    logger.error(
                        "scheduler_preview_dispatch_failed",
                        error_type=type(exc).__name__,
                    )

            try:
                await asyncio.wait_for(shutdown_flag.wait(), timeout=60.0)
            except TimeoutError:
                continue
    finally:
        await dispatcher.shutdown()
        await redis_client.aclose()
        logger.info("fitmirror_scheduler_stopped")


def main() -> None:
    loop = asyncio.new_event_loop()
    stop_event = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass
    try:
        loop.run_until_complete(run_scheduler_loop(stop_event))
    finally:
        loop.close()


if __name__ == "__main__":
    main()
