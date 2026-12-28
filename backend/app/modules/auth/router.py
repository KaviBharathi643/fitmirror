"""REST endpoints for /api/v1/auth/* authentication and session management."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.rate_limit import (
    check_login_backoff,
    enforce_register_rate_limit,
    extract_client_ip,
)
from app.core.security import SecurityManager
from app.modules.auth.dependencies import (
    AuthenticatedPrincipal,
    get_app_settings,
    get_current_principal,
    get_db_session,
    get_redis_client,
    get_security_manager,
)
from app.modules.auth.schemas import (
    AuthResponse,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RefreshResponse,
    RegisterRequest,
)
from app.modules.auth.service import (
    login_user,
    logout_session,
    refresh_session_tokens,
    register_user,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register(
    payload: RegisterRequest,
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    redis_client: Annotated[Redis, Depends(get_redis_client)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> AuthResponse:
    """Open email/password registration requiring 18+ confirmation."""
    client_ip = extract_client_ip(request, settings)
    await enforce_register_rate_limit(
        redis_client=redis_client,
        client_ip=client_ip,
        settings=settings,
    )
    return await register_user(
        payload=payload,
        db=db,
        security=security,
        settings=settings,
    )


@router.post(
    "/login",
    response_model=AuthResponse,
    status_code=status.HTTP_200_OK,
)
async def login(
    payload: LoginRequest,
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    redis_client: Annotated[Redis, Depends(get_redis_client)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> AuthResponse:
    """Authenticate email/password with constant-time dummy verification and backoff."""
    client_ip = extract_client_ip(request, settings)
    await check_login_backoff(
        redis_client=redis_client,
        client_ip=client_ip,
        email=str(payload.email),
    )
    return await login_user(
        payload=payload,
        client_ip=client_ip,
        user_agent=request.headers.get("User-Agent"),
        db=db,
        redis_client=redis_client,
        security=security,
        settings=settings,
    )


@router.post(
    "/refresh",
    response_model=RefreshResponse,
    status_code=status.HTTP_200_OK,
)
async def refresh(
    payload: RefreshRequest,
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> RefreshResponse:
    """Atomically rotate opaque refresh token with reuse-detection revocation."""
    return await refresh_session_tokens(
        payload=payload,
        user_agent=request.headers.get("User-Agent"),
        db=db,
        security=security,
        settings=settings,
    )


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def logout(
    payload: LogoutRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    redis_client: Annotated[Redis, Depends(get_redis_client)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> Response:
    """Revoke active session JTI/refresh token or increment token_version across all sessions."""
    await logout_session(
        user_id=principal.user.id,
        claims=principal.claims,
        payload=payload,
        db=db,
        redis_client=redis_client,
        security=security,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
