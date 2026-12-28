"""Taskiq Redis ListQueueBroker instances and worker startup/shutdown lifecycle."""

from __future__ import annotations

import pathlib
import tempfile

import structlog
from taskiq import AsyncBroker, TaskiqEvents, TaskiqState
from taskiq.middlewares import SimpleRetryMiddleware
from taskiq_redis import ListQueueBroker

from app.core.config import Settings, get_settings
from app.core.database import build_async_engine, build_session_factory
from app.core.logging import configure_logging
from app.core.redis import build_redis_client
from app.core.security import SecurityManager
from app.ports.job_dispatcher import QueueNames
from app.workers.middleware import FitMirrorTaskiqMiddleware

logger = structlog.get_logger(__name__)


async def startup_worker_state(
    state: TaskiqState,
    *,
    settings: Settings,
    queue_name: str,
) -> None:
    """Initialize PostgreSQL, Redis, S3 storage, and SecurityManager on worker startup."""
    from app.adapters.s3_storage import S3StorageAdapter

    configure_logging()
    engine = build_async_engine(settings)
    session_factory = build_session_factory(engine)
    redis_client = build_redis_client(settings)
    storage = S3StorageAdapter(settings)
    security = SecurityManager(settings, require_jwt_keys=False)

    await storage.ensure_bucket_exists()

    state.settings = settings
    state.db_engine = engine
    state.session_factory = session_factory
    state.redis_client = redis_client
    state.storage = storage
    state.security_manager = security
    ready_file = pathlib.Path(tempfile.gettempdir()) / f"fitmirror-worker-{queue_name}.ready"
    ready_file.write_text("ready\n", encoding="utf-8")
    state._worker_ready_file = ready_file
    logger.info("taskiq_worker_started", queue_name=queue_name)


async def shutdown_worker_state(state: TaskiqState, *, queue_name: str) -> None:
    """Dispose database pool, Redis client, and Argon2 threadpool on shutdown."""
    ready_file = getattr(state, "_worker_ready_file", None)
    if isinstance(ready_file, pathlib.Path):
        ready_file.unlink(missing_ok=True)
    security = getattr(state, "security_manager", None)
    if security is not None:
        security.close()

    redis_client = getattr(state, "redis_client", None)
    if redis_client is not None:
        await redis_client.aclose()

    engine = getattr(state, "db_engine", None)
    if engine is not None:
        await engine.dispose()

    logger.info("taskiq_worker_stopped", queue_name=queue_name)


def build_redis_broker(
    *,
    queue_name: str,
    settings: Settings | None = None,
    max_retries: int = 3,
) -> AsyncBroker:
    """Construct a Taskiq ListQueueBroker bound to a dedicated FitMirror queue."""
    resolved = settings or get_settings()
    broker_url = resolved.taskiq_redis_url or resolved.redis_url

    broker = ListQueueBroker(
        url=broker_url,
        queue_name=queue_name,
        socket_connect_timeout=resolved.redis_socket_timeout_sec,
        socket_timeout=None,
        socket_keepalive=True,
        health_check_interval=30,
    ).with_middlewares(
        SimpleRetryMiddleware(default_retry_count=max_retries),
        FitMirrorTaskiqMiddleware(queue_name=queue_name),
    )

    @broker.on_event(TaskiqEvents.WORKER_STARTUP)
    async def _on_startup(state: TaskiqState) -> None:
        await startup_worker_state(state, settings=resolved, queue_name=queue_name)

    @broker.on_event(TaskiqEvents.WORKER_SHUTDOWN)
    async def _on_shutdown(state: TaskiqState) -> None:
        await shutdown_worker_state(state, queue_name=queue_name)

    return broker


maintenance_broker = build_redis_broker(queue_name=QueueNames.MAINTENANCE, max_retries=3)
cpu_broker = build_redis_broker(queue_name=QueueNames.CPU_TASKS, max_retries=2)
