"""Authentication & session lifecycle service with canonical lock ordering.

Enforces canonical PostgreSQL lock acquisition order:
    users FIRST -> refresh_tokens SECOND
and bounded retries for SQLSTATE 40P01 (deadlock_detected).
"""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import TypeVar
from uuid import UUID, uuid4

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError, IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ErrorDetail, FitMirrorAPIError
from app.core.rate_limit import clear_login_failures, record_login_failure
from app.core.security import AccessTokenClaims, SecurityManager
from app.models.auth import (
    RefreshToken,
    RevokedAccessToken,
    User,
    UserIdentity,
    UserPreference,
)
from app.models.privacy import AuditLog, ConsentRecord
from app.modules.auth.schemas import (
    AuthResponse,
    AuthTokensOut,
    AuthUserOut,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RefreshResponse,
    RegisterRequest,
)

logger = structlog.get_logger(__name__)

T = TypeVar("T")


def is_postgres_deadlock(exc: BaseException) -> bool:
    """Return True if exception wraps PostgreSQL SQLSTATE 40P01 deadlock_detected."""
    orig = getattr(exc, "orig", None)
    sqlstate = getattr(orig, "sqlstate", None) or getattr(exc, "sqlstate", None)
    if sqlstate == "40P01":
        return True
    pgcode = getattr(orig, "pgcode", None)
    return pgcode == "40P01"


async def run_with_deadlock_retry(
    db: AsyncSession,
    operation: Callable[[int], Awaitable[T]],
    *,
    max_attempts: int = 3,
) -> T:
    """Execute transactional unit with bounded retries on PostgreSQL SQLSTATE 40P01."""
    for attempt in range(1, max_attempts + 1):
        try:
            return await operation(attempt)
        except DBAPIError as exc:
            if not is_postgres_deadlock(exc) or attempt >= max_attempts:
                raise
            await db.rollback()
            logger.warning("postgres_deadlock_retry", attempt=attempt, sqlstate="40P01")
            await asyncio.sleep(0.015 * attempt + random.uniform(0.002, 0.012))
    raise AssertionError("Unreachable deadlock retry exit")


def _normalize_email(email: str) -> str:
    return email.strip().lower()


async def register_user(
    *,
    payload: RegisterRequest,
    db: AsyncSession,
    security: SecurityManager,
    settings: Settings,
) -> AuthResponse:
    """Register a new adult user with Argon2id hashing and open V1 registration."""
    if payload.is_adult_confirmed is not True:
        raise FitMirrorAPIError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Registration requires confirmation that you are 18 years or older.",
            details=[
                ErrorDetail(
                    field="is_adult_confirmed",
                    issue="is_adult_confirmed must be true.",
                )
            ],
        )

    normalized_email = _normalize_email(str(payload.email))
    security.validate_password_policy(payload.password, email=normalized_email)

    # Hash off-transaction in bounded threadpool so Postgres connections stay free
    password_hash = await security.hash_password(payload.password)

    now = datetime.now(UTC)
    raw_refresh, refresh_hash = security.generate_refresh_token()
    refresh_expires_at = now + timedelta(days=settings.refresh_token_ttl_days)
    family_id = uuid4()

    try:
        user = User(
            display_name=payload.display_name,
            role="user",
            is_adult_confirmed=True,
            adult_confirmed_at=now,
            account_status="active",
        )
        db.add(user)
        await db.flush()

        identity = UserIdentity(
            user_id=user.id,
            provider="password",
            identifier=normalized_email,
            password_hash=password_hash,
            last_login_at=now,
        )
        preferences = UserPreference(user_id=user.id)
        consents = [
            ConsentRecord(
                user_id=user.id,
                consent_type="adult_age_gate_18_plus",
                policy_version=payload.accepted_terms_version,
                granted=True,
            ),
            ConsentRecord(
                user_id=user.id,
                consent_type="privacy_notice_v1",
                policy_version=payload.accepted_terms_version,
                granted=True,
            ),
        ]
        # Canonical order: newly created users row already locked first -> insert refresh_tokens
        refresh_row = RefreshToken(
            user_id=user.id,
            token_family_id=family_id,
            token_hash=refresh_hash,
            issued_token_version=user.token_version,
            expires_at=refresh_expires_at,
        )
        audit = AuditLog(
            actor_user_hash=security.hash_actor_id(user.id),
            event_type="auth.register",
            resource_type="user",
            resource_id=user.id,
            outcome="success",
        )
        db.add_all([identity, preferences, *consents, refresh_row, audit])
        await db.commit()
        await db.refresh(user)
    except IntegrityError as exc:
        await db.rollback()
        orig_constraint = getattr(getattr(exc, "orig", None), "constraint_name", "")
        if "uq_identities_provider_identifier" in str(orig_constraint) or (
            "uq_identities_provider_identifier" in str(exc)
        ):
            raise FitMirrorAPIError(
                status_code=409,
                code="AUTH_EMAIL_ALREADY_EXISTS",
                message="An account with this email address already exists.",
            ) from exc
        logger.error("register_integrity_error", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=500,
            code="INTERNAL_SERVER_ERROR",
            message="Unable to complete registration.",
            retryable=True,
        ) from exc
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("register_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Registration service database unavailable.",
            retryable=True,
        ) from exc

    access_token, _, _ = security.create_access_token(
        user_id=user.id,
        role=user.role,
        token_version=user.token_version,
    )
    return AuthResponse(
        user=AuthUserOut(
            id=user.id,
            display_name=user.display_name,
            email=normalized_email,
            role=user.role,
            is_adult_confirmed=user.is_adult_confirmed,
            created_at=user.created_at,
        ),
        tokens=AuthTokensOut(
            access_token=access_token,
            refresh_token=raw_refresh,
            expires_in=settings.jwt_access_ttl_seconds,
        ),
    )


async def login_user(
    *,
    payload: LoginRequest,
    client_ip: str,
    user_agent: str | None,
    db: AsyncSession,
    redis_client: Redis,
    security: SecurityManager,
    settings: Settings,
) -> AuthResponse:
    """Authenticate email/password with constant-time dummy hash and canonical locking."""
    normalized_email = _normalize_email(str(payload.email))

    try:
        identity_row = (
            await db.execute(
                select(UserIdentity).where(
                    UserIdentity.provider == "password",
                    UserIdentity.identifier == normalized_email,
                )
            )
        ).scalar_one_or_none()
        identity_id = identity_row.id if identity_row is not None else None
        identity_user_id = identity_row.user_id if identity_row is not None else None
        stored_password_hash = identity_row.password_hash if identity_row is not None else None
        await db.rollback()
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("login_postgres_lookup_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Authentication database unavailable.",
            retryable=True,
        ) from exc

    if identity_id is None or identity_user_id is None or not stored_password_hash:
        # Unknown email: always run real Argon2id dummy verification
        await security.verify_dummy_password(payload.password)
        await record_login_failure(
            redis_client=redis_client,
            client_ip=client_ip,
            email=normalized_email,
            settings=settings,
        )
        raise FitMirrorAPIError(
            status_code=401,
            code="AUTH_INVALID_CREDENTIALS",
            message="Invalid email or password.",
        )

    is_valid_password = await security.verify_password(stored_password_hash, payload.password)
    if not is_valid_password:
        await record_login_failure(
            redis_client=redis_client,
            client_ip=client_ip,
            email=normalized_email,
            settings=settings,
        )
        try:
            db.add(
                AuditLog(
                    actor_user_hash=security.hash_actor_id(identity_user_id),
                    event_type="auth.login",
                    resource_type="user",
                    resource_id=identity_user_id,
                    outcome="denied",
                    metadata_json={"reason": "invalid_password"},
                )
            )
            await db.commit()
        except SQLAlchemyError:
            await db.rollback()
        raise FitMirrorAPIError(
            status_code=401,
            code="AUTH_INVALID_CREDENTIALS",
            message="Invalid email or password.",
        )

    raw_refresh, refresh_hash = security.generate_refresh_token()
    family_id = uuid4()

    async def _issue_session_txn(_: int) -> User:
        # Canonical lock order: users FIRST (FOR SHARE serializes cleanly with logout-all)
        locked_user = (
            await db.execute(
                select(User).where(User.id == identity_user_id).with_for_update(read=True)
            )
        ).scalar_one_or_none()

        if (
            locked_user is None
            or locked_user.deleted_at is not None
            or locked_user.account_status == "pending_deletion"
        ):
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=401,
                code="AUTH_INVALID_CREDENTIALS",
                message="Invalid email or password.",
            )

        if locked_user.account_status == "suspended":
            db.add(
                AuditLog(
                    actor_user_hash=security.hash_actor_id(locked_user.id),
                    event_type="auth.login",
                    resource_type="user",
                    resource_id=locked_user.id,
                    outcome="denied",
                    metadata_json={"reason": "account_suspended"},
                )
            )
            await db.commit()
            raise FitMirrorAPIError(
                status_code=403,
                code="ACCOUNT_SUSPENDED",
                message="This account is currently suspended.",
            )

        now = datetime.now(UTC)
        refresh_expires_at = now + timedelta(days=settings.refresh_token_ttl_days)
        # Canonical lock order SECOND: insert refresh_tokens with snapshot token_version
        db.add(
            RefreshToken(
                user_id=locked_user.id,
                token_family_id=family_id,
                token_hash=refresh_hash,
                issued_token_version=locked_user.token_version,
                user_agent=(user_agent[:255] if user_agent else None),
                expires_at=refresh_expires_at,
            )
        )
        await db.execute(
            update(UserIdentity)
            .where(UserIdentity.id == identity_id)
            .values(last_login_at=now)
        )
        db.add(
            AuditLog(
                actor_user_hash=security.hash_actor_id(locked_user.id),
                event_type="auth.login",
                resource_type="user",
                resource_id=locked_user.id,
                outcome="success",
            )
        )
        await db.commit()
        return locked_user

    try:
        user = await run_with_deadlock_retry(db, _issue_session_txn)
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("login_postgres_commit_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Authentication database unavailable.",
            retryable=True,
        ) from exc

    await clear_login_failures(
        redis_client=redis_client,
        client_ip=client_ip,
        email=normalized_email,
    )

    access_token, _, _ = security.create_access_token(
        user_id=user.id,
        role=user.role,
        token_version=user.token_version,
    )
    return AuthResponse(
        user=AuthUserOut(
            id=user.id,
            display_name=user.display_name,
            email=normalized_email,
            role=user.role,
            is_adult_confirmed=user.is_adult_confirmed,
            created_at=user.created_at,
        ),
        tokens=AuthTokensOut(
            access_token=access_token,
            refresh_token=raw_refresh,
            expires_in=settings.jwt_access_ttl_seconds,
        ),
    )


async def refresh_session_tokens(
    *,
    payload: RefreshRequest,
    user_agent: str | None,
    db: AsyncSession,
    security: SecurityManager,
    settings: Settings,
) -> RefreshResponse:
    """Atomically rotate opaque refresh token, enforce issued_token_version, and block replay."""
    presented_hash = security.hash_refresh_token(payload.refresh_token)
    new_raw_refresh, new_refresh_hash = security.generate_refresh_token()

    async def _rotate_attempt(attempt: int) -> tuple[UUID, str, int]:
        # Step 1: Unlocked pre-lookup to discover owning user_id before canonical lock order
        target_user_id = (
            await db.execute(
                select(RefreshToken.user_id).where(RefreshToken.token_hash == presented_hash)
            )
        ).scalar_one_or_none()

        if target_user_id is None:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=401,
                code="AUTH_TOKEN_INVALID_OR_EXPIRED",
                message="Refresh token is invalid or expired.",
            )

        # Step 2: Canonical lock order — lock users FIRST, refresh_tokens SECOND.
        # Use FOR UPDATE on deadlock retry so concurrent replay upgrades never collide again.
        user_stmt = select(User).where(User.id == target_user_id)
        if attempt > 1:
            user_stmt = user_stmt.with_for_update()
        else:
            user_stmt = user_stmt.with_for_update(read=True)
        locked_user = (await db.execute(user_stmt)).scalar_one_or_none()

        if locked_user is None:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=401,
                code="AUTH_TOKEN_INVALID_OR_EXPIRED",
                message="Refresh token is invalid or expired.",
            )

        locked_rt = (
            await db.execute(
                select(RefreshToken)
                .where(
                    RefreshToken.token_hash == presented_hash,
                    RefreshToken.user_id == target_user_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()

        if locked_rt is None:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=401,
                code="AUTH_TOKEN_INVALID_OR_EXPIRED",
                message="Refresh token is invalid or expired.",
            )

        now = datetime.now(UTC)

        # Replay detection: token already used or revoked
        if locked_rt.used_at is not None or locked_rt.revoked_at is not None:
            await db.execute(
                update(RefreshToken)
                .where(
                    RefreshToken.token_family_id == locked_rt.token_family_id,
                    RefreshToken.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            await db.execute(
                update(User)
                .where(User.id == locked_user.id)
                .values(
                    token_version=User.token_version + 1,
                    tokens_valid_after=text("clock_timestamp()"),
                    updated_at=now,
                )
            )
            db.add(
                AuditLog(
                    actor_user_hash=security.hash_actor_id(locked_user.id),
                    event_type="auth.token.reuse_revoked",
                    resource_type="refresh_token",
                    resource_id=locked_rt.id,
                    outcome="denied",
                    metadata_json={"token_family_id": str(locked_rt.token_family_id)},
                )
            )
            await db.commit()
            raise FitMirrorAPIError(
                status_code=401,
                code="AUTH_TOKEN_REUSE_DETECTED",
                message="Refresh token reuse detected. All sessions have been revoked.",
            )

        if locked_rt.expires_at <= now:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=401,
                code="AUTH_TOKEN_INVALID_OR_EXPIRED",
                message="Refresh token has expired.",
            )

        if locked_user.deleted_at is not None or locked_user.account_status == "pending_deletion":
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=401,
                code="AUTH_ACCOUNT_DELETED",
                message="Account deletion is in progress or complete.",
            )

        if locked_user.account_status == "suspended":
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=403,
                code="ACCOUNT_SUSPENDED",
                message="This account is currently suspended.",
            )

        if locked_rt.issued_token_version != locked_user.token_version:
            locked_rt.revoked_at = now
            db.add(
                AuditLog(
                    actor_user_hash=security.hash_actor_id(locked_user.id),
                    event_type="auth.refresh.version_mismatch",
                    resource_type="refresh_token",
                    resource_id=locked_rt.id,
                    outcome="denied",
                )
            )
            await db.commit()
            raise FitMirrorAPIError(
                status_code=401,
                code="AUTH_TOKEN_REVOKED",
                message="Session has been invalidated by a global sign-out.",
            )

        # Valid single-use rotation
        locked_rt.used_at = now
        db.add(
            RefreshToken(
                user_id=locked_user.id,
                token_family_id=locked_rt.token_family_id,
                token_hash=new_refresh_hash,
                issued_token_version=locked_user.token_version,
                user_agent=(user_agent[:255] if user_agent else None),
                expires_at=now + timedelta(days=settings.refresh_token_ttl_days),
            )
        )
        await db.commit()
        return locked_user.id, locked_user.role, locked_user.token_version

    try:
        user_id, role, token_version = await run_with_deadlock_retry(db, _rotate_attempt)
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("refresh_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Authentication database unavailable.",
            retryable=True,
        ) from exc

    access_token, _, _ = security.create_access_token(
        user_id=user_id,
        role=role,
        token_version=token_version,
    )
    return RefreshResponse(
        tokens=AuthTokensOut(
            access_token=access_token,
            refresh_token=new_raw_refresh,
            expires_in=settings.jwt_access_ttl_seconds,
        )
    )


async def logout_session(
    *,
    user_id: UUID,
    claims: AccessTokenClaims,
    payload: LogoutRequest,
    db: AsyncSession,
    redis_client: Redis,
    security: SecurityManager,
) -> None:
    """Revoke current session (PostgreSQL + Redis JTI) or all sessions (token_version)."""
    now = datetime.now(UTC)

    async def _logout_txn(_: int) -> None:
        if payload.all_sessions:
            # Canonical order: users FOR UPDATE first -> refresh_tokens second
            await db.execute(select(User.id).where(User.id == user_id).with_for_update())
            await db.execute(
                update(User)
                .where(User.id == user_id)
                .values(
                    token_version=User.token_version + 1,
                    tokens_valid_after=text("clock_timestamp()"),
                    updated_at=now,
                )
            )
            await db.execute(
                update(RefreshToken)
                .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
                .values(revoked_at=now)
            )
            db.add(
                AuditLog(
                    actor_user_hash=security.hash_actor_id(user_id),
                    event_type="auth.logout_all",
                    resource_type="user",
                    resource_id=user_id,
                    outcome="success",
                )
            )
        else:
            # Canonical order: users FOR SHARE first -> refresh_tokens / revoked_access_tokens
            await db.execute(select(User.id).where(User.id == user_id).with_for_update(read=True))
            if payload.refresh_token:
                presented_hash = security.hash_refresh_token(payload.refresh_token)
                await db.execute(
                    update(RefreshToken)
                    .where(
                        RefreshToken.token_hash == presented_hash,
                        RefreshToken.user_id == user_id,
                        RefreshToken.revoked_at.is_(None),
                    )
                    .values(revoked_at=now)
                )
            await db.execute(
                pg_insert(RevokedAccessToken)
                .values(
                    jti=claims.jti,
                    user_id=user_id,
                    expires_at=datetime.fromtimestamp(claims.exp, UTC),
                )
                .on_conflict_do_nothing(index_elements=["jti"])
            )
            db.add(
                AuditLog(
                    actor_user_hash=security.hash_actor_id(user_id),
                    event_type="auth.logout",
                    resource_type="user",
                    resource_id=user_id,
                    outcome="success",
                )
            )
        await db.commit()

    try:
        await run_with_deadlock_retry(db, _logout_txn)
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("logout_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Authentication database unavailable.",
            retryable=True,
        ) from exc

    if not payload.all_sessions:
        remaining_ttl = max(1, claims.exp - int(time.time()))
        try:
            await redis_client.setex(f"revoked_jti:{claims.jti}", remaining_ttl, "1")
        except (RedisError, OSError, TimeoutError) as exc:
            # PostgreSQL revoked_access_tokens already committed durably
            logger.warning("redis_revoked_jti_mirror_failed", error_type=type(exc).__name__)
