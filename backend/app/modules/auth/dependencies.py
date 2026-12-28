"""FastAPI dependencies for fail-closed JWT verification and database sessions."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

import structlog
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import exists, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import FitMirrorAPIError
from app.core.security import AccessTokenClaims, SecurityManager
from app.models.auth import RevokedAccessToken, User
from app.ports.job_dispatcher import JobDispatcher
from app.ports.object_storage import ObjectStoragePort

logger = structlog.get_logger(__name__)

_bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True, slots=True)
class AuthenticatedPrincipal:
    """Verified user entity + decoded JWT claims attached to protected requests."""

    user: User
    claims: AccessTokenClaims


def get_app_settings(request: Request) -> Settings:
    """Return runtime Settings stored on FastAPI application state."""
    return request.app.state.settings


def get_security_manager(request: Request) -> SecurityManager:
    """Return runtime SecurityManager holding Ed25519 keys and Argon2id pool."""
    return request.app.state.security_manager


def get_redis_client(request: Request) -> Redis:
    """Return runtime async Redis 7 client."""
    return request.app.state.redis_client


def get_storage_port(request: Request) -> ObjectStoragePort:
    """Return configured ObjectStoragePort adapter."""
    return request.app.state.storage


def get_job_dispatcher(request: Request) -> JobDispatcher:
    """Return configured JobDispatcher adapter."""
    return request.app.state.job_dispatcher


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield an async PostgreSQL session, translating connectivity failures to 503."""
    session_factory = request.app.state.session_factory
    try:
        async with session_factory() as session:
            yield session
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        logger.error("postgres_session_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Database service unavailable.",
            retryable=True,
        ) from exc


async def get_current_principal(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    redis_client: Annotated[Redis, Depends(get_redis_client)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> AuthenticatedPrincipal:
    """Fail-closed JWT + Redis fast-reject + authoritative PostgreSQL auth guard.

    Verification sequence (`SECURITY_AND_PRIVACY.md §2.3`):
    1. Validate Ed25519/EdDSA signature, exp, iss, aud, and required claims.
    2. Check Redis `EXISTS revoked_jti:{jti}` (fast reject 401; fail closed 503 on error).
    3. Execute single authoritative PostgreSQL query reading `users` + checking
       `EXISTS(revoked_access_tokens WHERE jti = :jti AND expires_at > NOW())`.
       Fails closed 503 on PostgreSQL error.
    4. Enforce active status, non-deleted account, and exact `token_version == jwt.ver`.
    """
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise FitMirrorAPIError(
            status_code=401,
            code="UNAUTHORIZED",
            message="Authentication credentials were not provided.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    claims = security.decode_access_token(credentials.credentials)

    # 1. Fast-reject cache lookup in Redis (fail-closed 503 on outage/timeout)
    try:
        is_cached_revoked = await redis_client.exists(f"revoked_jti:{claims.jti}")
    except (RedisError, OSError, TimeoutError) as exc:
        logger.error("auth_redis_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Authentication revocation store unavailable.",
            retryable=True,
        ) from exc

    if is_cached_revoked:
        raise FitMirrorAPIError(
            status_code=401,
            code="AUTH_TOKEN_REVOKED",
            message="Session has been revoked.",
        )

    # 2. Authoritative PostgreSQL PK + revoked_access_tokens lookup
    revoked_subquery = exists(
        select(RevokedAccessToken.jti).where(
            RevokedAccessToken.jti == claims.jti,
            RevokedAccessToken.expires_at > text("NOW()"),
        )
    )
    stmt = select(User, revoked_subquery.label("is_jti_revoked")).where(User.id == claims.user_id)

    try:
        result = await db.execute(stmt)
        row = result.first()
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        logger.error("auth_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Authentication database unavailable.",
            retryable=True,
        ) from exc

    if row is None:
        raise FitMirrorAPIError(
            status_code=401,
            code="AUTH_TOKEN_REVOKED",
            message="Account no longer exists.",
        )

    user: User = row[0]
    is_jti_revoked: bool = bool(row[1])

    if is_jti_revoked:
        raise FitMirrorAPIError(
            status_code=401,
            code="AUTH_TOKEN_REVOKED",
            message="Session has been revoked.",
        )

    if user.deleted_at is not None or user.account_status == "pending_deletion":
        raise FitMirrorAPIError(
            status_code=401,
            code="AUTH_ACCOUNT_DELETED",
            message="Account deletion is in progress or complete.",
        )

    if user.account_status == "suspended":
        raise FitMirrorAPIError(
            status_code=403,
            code="ACCOUNT_SUSPENDED",
            message="This account is currently suspended.",
        )

    if user.account_status != "active":
        raise FitMirrorAPIError(
            status_code=401,
            code="UNAUTHORIZED",
            message="Account is not active.",
        )

    if user.token_version != claims.token_version:
        raise FitMirrorAPIError(
            status_code=401,
            code="AUTH_TOKEN_REVOKED",
            message="Access token is no longer valid.",
        )

    # Detach loaded user attributes before rolling back read transaction
    db.expunge(user)
    await db.rollback()
    return AuthenticatedPrincipal(user=user, claims=claims)


async def get_current_user(
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
) -> User:
    """Return the authenticated active User model for endpoint handlers."""
    return principal.user
