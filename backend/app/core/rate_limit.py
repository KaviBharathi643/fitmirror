"""Redis-backed conservative IP rate limiting and login brute-force backoff."""

from __future__ import annotations

import hashlib
import time
from uuid import uuid4

from fastapi import Request
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import Settings
from app.core.errors import FitMirrorAPIError


def extract_client_ip(request: Request, settings: Settings) -> str:
    """Resolve client IP safely (ignoring spoofable X-Forwarded-For unless trusted)."""
    if settings.trust_proxy_headers:
        forwarded_for = request.headers.get("X-Forwarded-For")
        if forwarded_for:
            first_hop = forwarded_for.split(",", 1)[0].strip()
            if first_hop:
                return first_hop
    if request.client and request.client.host:
        return request.client.host
    return "127.0.0.1"


async def _enforce_sliding_window_ip_limit(
    *,
    redis_client: Redis,
    key: str,
    limit: int,
    window_sec: int,
    exceeded_message: str,
) -> None:
    """Shared conservative Redis ZSET sliding-window IP limiter (fails closed)."""
    now_ms = int(time.time() * 1000)
    cutoff_ms = now_ms - (window_sec * 1000)
    member = f"{now_ms}:{uuid4().hex}"

    try:
        async with redis_client.pipeline(transaction=True) as pipe:
            pipe.zremrangebyscore(key, 0, cutoff_ms)
            pipe.zcard(key)
            results = await pipe.execute()
        current_count = int(results[1])

        if current_count >= limit:
            oldest = await redis_client.zrange(key, 0, 0, withscores=True)
            retry_after = window_sec
            if oldest:
                oldest_ms = int(oldest[0][1])
                retry_after = max(1, (oldest_ms + window_sec * 1000 - now_ms + 999) // 1000)
            raise FitMirrorAPIError(
                status_code=429,
                code="RATE_LIMIT_EXCEEDED",
                message=exceeded_message,
                retryable=True,
                headers={"Retry-After": str(retry_after)},
            )

        async with redis_client.pipeline(transaction=True) as pipe:
            pipe.zadd(key, {member: now_ms})
            pipe.expire(key, window_sec)
            await pipe.execute()
    except FitMirrorAPIError:
        raise
    except RedisError as exc:
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Security rate-limit store unavailable.",
            retryable=True,
        ) from exc


async def enforce_register_rate_limit(
    *,
    redis_client: Redis,
    client_ip: str,
    settings: Settings,
) -> None:
    """Conservative sliding-window IP limiter for open registration (fails closed)."""
    await _enforce_sliding_window_ip_limit(
        redis_client=redis_client,
        key=f"rl:register:{client_ip}",
        limit=settings.register_rate_limit_requests,
        window_sec=settings.register_rate_limit_window_seconds,
        exceeded_message="Too many registration attempts from this network. Please retry shortly.",
    )


async def enforce_url_import_rate_limit(
    *,
    redis_client: Redis,
    client_ip: str,
    settings: Settings,
) -> None:
    """Conservative sliding-window IP limiter for /garments/import-url (fails closed)."""
    await _enforce_sliding_window_ip_limit(
        redis_client=redis_client,
        key=f"rl:import_url:{client_ip}",
        limit=settings.url_import_rate_limit_requests,
        window_sec=settings.url_import_rate_limit_window_seconds,
        exceeded_message=(
            "Too many product URL import requests from this network. Please retry shortly."
        ),
    )


def _login_key(client_ip: str, email: str) -> str:
    digest = hashlib.sha256(f"{client_ip}|{email.strip().lower()}".encode()).hexdigest()
    return f"rl:login:{digest}"


async def check_login_backoff(
    *,
    redis_client: Redis,
    client_ip: str,
    email: str,
) -> None:
    """Reject login attempts currently inside temporary per-(IP, email) cooldown."""
    key = _login_key(client_ip, email)
    try:
        blocked_until_raw = await redis_client.hget(key, "blocked_until")
        if blocked_until_raw is not None:
            now_ts = time.time()
            blocked_until = float(blocked_until_raw)
            if blocked_until > now_ts:
                retry_after = max(1, int(blocked_until - now_ts + 0.999))
                raise FitMirrorAPIError(
                    status_code=429,
                    code="RATE_LIMIT_EXCEEDED",
                    message="Too many failed login attempts. Please wait before retrying.",
                    retryable=True,
                    headers={"Retry-After": str(retry_after)},
                )
    except FitMirrorAPIError:
        raise
    except RedisError as exc:
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Authentication security store unavailable.",
            retryable=True,
        ) from exc


async def record_login_failure(
    *,
    redis_client: Redis,
    client_ip: str,
    email: str,
    settings: Settings,
) -> None:
    """Increment per-(IP, email) failure counter and apply exponential cooldown past threshold."""
    key = _login_key(client_ip, email)
    try:
        failures = int(await redis_client.hincrby(key, "failures", 1))
        if failures >= settings.login_backoff_threshold:
            exponent = failures - settings.login_backoff_threshold
            cooldown = min(
                settings.login_backoff_max_seconds,
                settings.login_backoff_base_seconds * (2**exponent),
            )
            blocked_until = time.time() + cooldown
            await redis_client.hset(key, "blocked_until", str(blocked_until))
        await redis_client.expire(key, settings.login_backoff_window_seconds)
    except RedisError as exc:
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Authentication security store unavailable.",
            retryable=True,
        ) from exc


async def clear_login_failures(
    *,
    redis_client: Redis,
    client_ip: str,
    email: str,
) -> None:
    """Reset per-(IP, email) failure backoff after successful authentication."""
    key = _login_key(client_ip, email)
    try:
        await redis_client.delete(key)
    except RedisError as exc:
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Authentication security store unavailable.",
            retryable=True,
        ) from exc
