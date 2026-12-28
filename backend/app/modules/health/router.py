import asyncio

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.core.database import check_postgres_health
from app.core.redis import check_redis_readiness

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str


class ReadinessChecks(BaseModel):
    postgres: str
    redis: str
    redis_aof: str


class ReadinessResponse(BaseModel):
    status: str
    checks: ReadinessChecks


@router.get(
    "/healthz",
    response_model=HealthResponse,
    summary="Liveness probe",
)
async def healthz() -> HealthResponse:
    """Lightweight process liveness probe (API_SPECIFICATION.md §9.2)."""
    return HealthResponse(status="ok")


@router.get(
    "/readyz",
    response_model=ReadinessResponse,
    summary="Dependency and persistence readiness probe",
)
async def readyz(request: Request) -> JSONResponse:
    """Verify live PostgreSQL SELECT 1 and Redis PING + AOF persistence health."""
    settings = request.app.state.settings
    pg_ok, redis_status = await asyncio.gather(
        check_postgres_health(request.app.state.db_engine),
        check_redis_readiness(
            request.app.state.redis_client,
            require_aof=settings.redis_require_aof,
        ),
    )

    is_ready = pg_ok and redis_status.reachable and redis_status.aof_healthy
    body = ReadinessResponse(
        status="ready" if is_ready else "degraded",
        checks=ReadinessChecks(
            postgres="ok" if pg_ok else "unavailable",
            redis="ok" if redis_status.reachable else "unavailable",
            redis_aof="ok" if redis_status.aof_healthy else redis_status.detail,
        ),
    )
    return JSONResponse(
        status_code=status.HTTP_200_OK if is_ready else status.HTTP_503_SERVICE_UNAVAILABLE,
        content=body.model_dump(mode="json"),
    )
