from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.adapters.s3_storage import S3StorageAdapter
from app.adapters.taskiq_dispatcher import TaskiqJobDispatcher
from app.core.config import Settings, get_settings
from app.core.database import build_async_engine, build_session_factory
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.metrics import (
    HttpRequestTimer,
    normalize_route_label,
    record_http_request,
    render_prometheus_metrics,
)
from app.core.redis import build_redis_client
from app.core.security import SecurityManager
from app.modules.auth.router import router as auth_router
from app.modules.garments.router import router as garments_router
from app.modules.health.router import router as health_router
from app.modules.outfits.router import router as outfits_router
from app.modules.profiles.router import router as profiles_router
from app.modules.tryon.router import router as tryon_router
from app.modules.users.router import router as users_router
from app.modules.wardrobe.router import router as wardrobe_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize and cleanly tear down PostgreSQL 16, Redis 7, S3, Taskiq, and crypto pools."""
    settings: Settings = app.state.settings
    db_engine = build_async_engine(settings)
    redis_client = build_redis_client(settings)
    storage = S3StorageAdapter(settings)
    if settings.app_env != "testing":
        try:
            await storage.ensure_bucket_exists()
        except Exception as exc:
            structlog.get_logger(__name__).warning(
                "s3_startup_bucket_ensure_failed",
                error=str(exc),
            )
    dispatcher = TaskiqJobDispatcher(redis_client=redis_client, settings=settings)
    await dispatcher.startup()

    app.state.db_engine = db_engine
    app.state.session_factory = build_session_factory(db_engine)
    app.state.redis_client = redis_client
    app.state.storage = storage
    app.state.job_dispatcher = dispatcher
    app.state.security_manager = SecurityManager(settings)
    try:
        yield
    finally:
        app.state.security_manager.close()
        await dispatcher.shutdown()
        await redis_client.aclose()
        await db_engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct the FitMirror modular monolith FastAPI application."""
    resolved_settings = settings or get_settings()
    configure_logging()

    app = FastAPI(
        title=resolved_settings.app_name,
        version="0.1.0",
        docs_url="/docs",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_context_and_security_headers(request: Request, call_next) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid4())
        request.state.request_id = request_id
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)

        timer = HttpRequestTimer()
        try:
            response: Response = await call_next(request)
        except Exception:
            if resolved_settings.metrics_enabled and request.url.path != "/metrics":
                record_http_request(
                    method=request.method,
                    route=normalize_route_label(request),
                    status_code=500,
                    duration_sec=timer.elapsed_seconds(),
                )
            raise
        if resolved_settings.metrics_enabled and request.url.path != "/metrics":
            record_http_request(
                method=request.method,
                route=normalize_route_label(request),
                status_code=response.status_code,
                duration_sec=timer.elapsed_seconds(),
            )
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    if resolved_settings.metrics_enabled:
        app.add_api_route(
            "/metrics",
            render_prometheus_metrics,
            methods=["GET"],
            include_in_schema=False,
        )

    register_exception_handlers(app)
    app.include_router(health_router, prefix=resolved_settings.api_v1_prefix)
    app.include_router(auth_router, prefix=resolved_settings.api_v1_prefix)
    app.include_router(users_router, prefix=resolved_settings.api_v1_prefix)
    app.include_router(profiles_router, prefix=resolved_settings.api_v1_prefix)
    app.include_router(garments_router, prefix=resolved_settings.api_v1_prefix)
    app.include_router(wardrobe_router, prefix=resolved_settings.api_v1_prefix)
    app.include_router(tryon_router, prefix=resolved_settings.api_v1_prefix)
    app.include_router(outfits_router, prefix=resolved_settings.api_v1_prefix)
    return app


app = create_app()
