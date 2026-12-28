from dataclasses import dataclass

from redis.asyncio import Redis

from app.core.config import Settings


@dataclass(frozen=True, slots=True)
class RedisReadinessStatus:
    """Structured Redis connectivity + AOF persistence health report."""

    reachable: bool
    aof_healthy: bool
    detail: str = "ok"


def build_redis_client(settings: Settings) -> Redis:
    """Create an async Redis client with short fail-closed timeouts."""
    return Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=settings.redis_socket_timeout_sec,
        socket_timeout=settings.redis_socket_timeout_sec,
    )


async def check_redis_readiness(
    client: Redis, *, require_aof: bool = True
) -> RedisReadinessStatus:
    """Verify Redis PING AND AOF persistence health (never rely on PING alone)."""
    try:
        pong = await client.ping()
        if not pong:
            return RedisReadinessStatus(
                reachable=False,
                aof_healthy=False,
                detail="ping_failed",
            )

        if not require_aof:
            return RedisReadinessStatus(reachable=True, aof_healthy=True, detail="ok")

        persistence_info = await client.info("persistence")
        aof_enabled = int(persistence_info.get("aof_enabled", 0))
        aof_last_write_status = persistence_info.get("aof_last_write_status", "unknown")
        aof_bgrewrite_status = persistence_info.get("aof_last_bgrewrite_status", "ok")

        if aof_enabled != 1:
            return RedisReadinessStatus(
                reachable=True,
                aof_healthy=False,
                detail="aof_disabled",
            )
        if aof_last_write_status != "ok":
            return RedisReadinessStatus(
                reachable=True,
                aof_healthy=False,
                detail=f"aof_write_{aof_last_write_status}",
            )
        if aof_bgrewrite_status not in ("ok", "none", None):
            return RedisReadinessStatus(
                reachable=True,
                aof_healthy=False,
                detail=f"aof_bgrewrite_{aof_bgrewrite_status}",
            )

        return RedisReadinessStatus(reachable=True, aof_healthy=True, detail="ok")
    except Exception:
        return RedisReadinessStatus(
            reachable=False,
            aof_healthy=False,
            detail="connection_or_timeout_error",
        )
