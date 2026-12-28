import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app


async def test_healthz_returns_ok() -> None:
    app = create_app(Settings())
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get(
                "/api/v1/healthz",
                headers={"X-Request-ID": "req-health-check-1"},
            )
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["X-Request-ID"] == "req-health-check-1"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"


async def test_readyz_succeeds_with_live_postgres_and_redis_aof() -> None:
    settings = Settings(redis_require_aof=True)
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/v1/readyz")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "status": "ready",
        "checks": {
            "postgres": "ok",
            "redis": "ok",
            "redis_aof": "ok",
        },
    }


async def test_readyz_returns_503_when_redis_is_unreachable() -> None:
    settings = Settings(
        redis_url="redis://127.0.0.1:6399/0",
        redis_socket_timeout_sec=0.25,
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/v1/readyz")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["checks"]["postgres"] == "ok"
    assert body["checks"]["redis"] == "unavailable"


async def test_readyz_returns_503_when_postgres_is_unreachable() -> None:
    settings = Settings(
        database_url="postgresql+asyncpg://fitmirror:fitmirror_dev_pw@127.0.0.1:5499/fitmirror",
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/v1/readyz")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["checks"]["postgres"] == "unavailable"
    assert body["checks"]["redis"] == "ok"
    assert body["checks"]["redis_aof"] == "ok"


@pytest.mark.asyncio
async def test_error_envelope_on_unknown_route() -> None:
    app = create_app(Settings())
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/v1/nonexistent-endpoint")
    assert response.status_code == 404
    body = response.json()
    assert "error" in body
    assert body["error"]["code"] == "HTTP_ERROR"
    assert body["error"]["request_id"]
