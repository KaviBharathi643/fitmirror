"""Live PostgreSQL 16 & Redis 7 integration tests for authentication & security."""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID, uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import DBAPIError

from app.core.config import Settings
from app.core.database import build_async_engine
from app.core.redis import build_redis_client
from app.core.security import SecurityManager
from app.main import create_app
from app.models import (
    AuditLog,
    ConsentRecord,
    RefreshToken,
    User,
    UserIdentity,
)
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.schemas import LoginRequest, LogoutRequest
from app.modules.auth.service import login_user, logout_session, run_with_deadlock_retry

STRONG_PASSWORD = "FitMirror#ValidPass2026!"


def _make_ed25519_pems() -> tuple[str, str]:
    priv = Ed25519PrivateKey.generate()
    priv_pem = priv.private_bytes(
        encoding=Encoding.PEM,
        format=PrivateFormat.PKCS8,
        encryption_algorithm=NoEncryption(),
    ).decode("utf-8")
    pub_pem = priv.public_key().public_bytes(
        encoding=Encoding.PEM,
        format=PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    return priv_pem, pub_pem


def _attach_test_protected_probe(app: FastAPI) -> None:
    """Mount an ephemeral /api/v1/_test/whoami probe for testing get_current_user."""

    @app.get("/api/v1/_test/whoami")
    async def whoami(
        current_user: Annotated[User, Depends(get_current_user)],
    ) -> dict[str, str | int]:
        return {
            "user_id": str(current_user.id),
            "role": current_user.role,
            "token_version": current_user.token_version,
        }


@pytest.fixture
async def auth_app() -> AsyncIterator[FastAPI]:
    """Build live FastAPI app with dedicated Ed25519 keys and clean DB/Redis test cleanup."""
    priv_pem, pub_pem = _make_ed25519_pems()
    settings = Settings(
        jwt_private_key_pem=priv_pem,
        jwt_public_key_pem=pub_pem,
        register_rate_limit_requests=50,
        login_backoff_threshold=5,
        login_backoff_base_seconds=2,
    )
    app = create_app(settings)
    _attach_test_protected_probe(app)

    redis_cleanup = build_redis_client(settings)
    created_emails: set[str] = set()
    app.state._test_created_emails = created_emails

    try:
        async with app.router.lifespan_context(app):
            await redis_cleanup.flushdb()
            yield app
            await redis_cleanup.flushdb()
    finally:
        await redis_cleanup.aclose()
        # Clean up any users created during this test
        engine = build_async_engine(settings)
        try:
            async with engine.begin() as conn:
                if created_emails:
                    user_ids = (
                        await conn.execute(
                            select(UserIdentity.user_id).where(
                                UserIdentity.identifier.in_(list(created_emails))
                            )
                        )
                    ).scalars().all()
                    if user_ids:
                        await conn.execute(
                            delete(AuditLog).where(AuditLog.resource_id.in_(user_ids))
                        )
                        await conn.execute(delete(User).where(User.id.in_(user_ids)))
        finally:
            await engine.dispose()


async def _register_helper(
    client: AsyncClient,
    app: FastAPI,
    *,
    email: str,
    password: str = STRONG_PASSWORD,
    display_name: str = "Aarav Sharma",
) -> dict:
    app.state._test_created_emails.add(email.lower())
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": password,
            "display_name": display_name,
            "is_adult_confirmed": True,
            "accepted_terms_version": "v1-2026-12",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.mark.asyncio
async def test_open_registration_no_account_cap_and_login_flow(auth_app: FastAPI) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=auth_app), base_url="http://test"
    ) as client:
        # Open V1 registration must allow >5 accounts without cap
        emails = [f"open_user_{i}_{uuid4().hex[:6]}@example.com" for i in range(6)]
        last_reg = None
        for idx, email in enumerate(emails):
            last_reg = await _register_helper(
                client, auth_app, email=email, display_name=f"User {idx}"
            )

        assert last_reg is not None
        access_token = last_reg["tokens"]["access_token"]
        raw_refresh = last_reg["tokens"]["refresh_token"]
        assert last_reg["tokens"]["token_type"] == "bearer"
        assert last_reg["tokens"]["expires_in"] == 900

        # Duplicate email rejected cleanly with 409 AUTH_EMAIL_ALREADY_EXISTS
        dup = await client.post(
            "/api/v1/auth/register",
            json={
                "email": emails[0].upper(),
                "password": STRONG_PASSWORD,
                "display_name": "Duplicate",
                "is_adult_confirmed": True,
            },
        )
        assert dup.status_code == 409
        assert dup.json()["error"]["code"] == "AUTH_EMAIL_ALREADY_EXISTS"

        # JWT payload must NOT contain PII like email
        unverified_claims = jwt.decode(access_token, options={"verify_signature": False})
        assert "email" not in unverified_claims
        assert unverified_claims["iss"] == "fitmirror-api"
        assert unverified_claims["aud"] == "fitmirror-clients"
        assert unverified_claims["ver"] == 1

        # Protected probe succeeds
        me = await client.get(
            "/api/v1/_test/whoami",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        assert me.status_code == 200
        assert me.json()["user_id"] == last_reg["user"]["id"]

        # Login with valid email + password returns new tokens
        login_resp = await client.post(
            "/api/v1/auth/login",
            json={"email": emails[0], "password": STRONG_PASSWORD},
        )
        assert login_resp.status_code == 200
        assert login_resp.json()["user"]["email"] == emails[0].lower()

    # Verify ConsentRecord & SHA-256 refresh hash (no plaintext refresh in DB)
    async with auth_app.state.session_factory() as session:
        user_uuid = UUID(last_reg["user"]["id"])
        consents = (
            await session.scalars(select(ConsentRecord).where(ConsentRecord.user_id == user_uuid))
        ).all()
        assert {c.consent_type for c in consents} == {"adult_age_gate_18_plus", "privacy_notice_v1"}

        rt = (
            await session.scalars(select(RefreshToken).where(RefreshToken.user_id == user_uuid))
        ).one()
        expected_hash = hashlib.sha256(raw_refresh.encode("utf-8")).hexdigest()
        assert rt.token_hash == expected_hash
        assert rt.token_hash != raw_refresh


@pytest.mark.asyncio
async def test_password_boundaries_breached_check_and_adult_gate(auth_app: FastAPI) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=auth_app), base_url="http://test"
    ) as client:
        # 1. is_adult_confirmed = false rejected 422
        underage = await client.post(
            "/api/v1/auth/register",
            json={
                "email": f"minor_{uuid4().hex[:6]}@example.com",
                "password": STRONG_PASSWORD,
                "display_name": "Young User",
                "is_adult_confirmed": False,
            },
        )
        assert underage.status_code == 422
        assert underage.json()["error"]["code"] == "VALIDATION_ERROR"

        # 2. Too short (9 chars) & too long (129 chars)
        for bad_pw in ("Abcd#1234", "A" * 129):
            resp = await client.post(
                "/api/v1/auth/register",
                json={
                    "email": f"len_{uuid4().hex[:6]}@example.com",
                    "password": bad_pw,
                    "display_name": "Boundary User",
                    "is_adult_confirmed": True,
                },
            )
            assert resp.status_code == 422
            assert resp.json()["error"]["code"] == "VALIDATION_ERROR"

        # 3. Breached / weak passwords rejected
        for breached in ("password123", "1234567890", "aaaaaaaaaaaa"):
            resp = await client.post(
                "/api/v1/auth/register",
                json={
                    "email": f"breach_{uuid4().hex[:6]}@example.com",
                    "password": breached,
                    "display_name": "Breach User",
                    "is_adult_confirmed": True,
                },
            )
            assert resp.status_code == 422
            assert resp.json()["error"]["code"] == "VALIDATION_ERROR"

        # 4. Valid 10-char and 128-char boundary passwords succeed
        await _register_helper(
            client,
            auth_app,
            email=f"min10_{uuid4().hex[:6]}@example.com",
            password="Valid#10ch",
        )
        await _register_helper(
            client,
            auth_app,
            email=f"max128_{uuid4().hex[:6]}@example.com",
            password="V#9" + ("xK4!" * 31) + "Z",
        )


@pytest.mark.asyncio
async def test_invalid_credentials_and_unknown_email_dummy_timing(auth_app: FastAPI) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=auth_app), base_url="http://test"
    ) as client:
        email = f"timing_{uuid4().hex[:6]}@example.com"
        await _register_helper(client, auth_app, email=email)

        t0 = time.perf_counter()
        bad_pw_resp = await client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "WrongPassword#999"},
        )
        known_bad_elapsed = time.perf_counter() - t0

        t1 = time.perf_counter()
        unknown_resp = await client.post(
            "/api/v1/auth/login",
            json={
                "email": f"missing_{uuid4().hex[:8]}@example.com",
                "password": "WrongPassword#999",
            },
        )
        unknown_elapsed = time.perf_counter() - t1

        assert bad_pw_resp.status_code == 401
        assert unknown_resp.status_code == 401
        assert bad_pw_resp.json()["error"]["code"] == "AUTH_INVALID_CREDENTIALS"
        assert unknown_resp.json()["error"]["code"] == "AUTH_INVALID_CREDENTIALS"
        # Dummy Argon2id verification executes real Argon2id work (>= 20ms, never sub-millisecond)
        assert known_bad_elapsed >= 0.02
        assert unknown_elapsed >= 0.02


@pytest.mark.asyncio
async def test_jwt_signature_expiration_issuer_and_audience_validation(auth_app: FastAPI) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=auth_app), base_url="http://test"
    ) as client:
        email = f"jwtval_{uuid4().hex[:6]}@example.com"
        reg = await _register_helper(client, auth_app, email=email)
        user_id = reg["user"]["id"]

        # 1. Wrong signing key
        other_priv = Ed25519PrivateKey.generate()
        now = int(time.time())
        wrong_sig_token = jwt.encode(
            {
                "sub": user_id,
                "role": "user",
                "ver": 1,
                "jti": str(uuid4()),
                "iat": now,
                "exp": now + 900,
                "iss": "fitmirror-api",
                "aud": "fitmirror-clients",
            },
            other_priv,
            algorithm="EdDSA",
        )
        r_sig = await client.get(
            "/api/v1/_test/whoami",
            headers={"Authorization": f"Bearer {wrong_sig_token}"},
        )
        assert r_sig.status_code == 401
        assert r_sig.json()["error"]["code"] == "AUTH_INVALID_TOKEN"

        # Signed with valid private key but bad exp / iss / aud
        sec: SecurityManager = auth_app.state.security_manager
        valid_priv = sec._private_key

        expired_tok = jwt.encode(
            {
                "sub": user_id,
                "role": "user",
                "ver": 1,
                "jti": str(uuid4()),
                "iat": now - 1000,
                "exp": now - 10,
                "iss": "fitmirror-api",
                "aud": "fitmirror-clients",
            },
            valid_priv,
            algorithm="EdDSA",
        )
        r_exp = await client.get(
            "/api/v1/_test/whoami",
            headers={"Authorization": f"Bearer {expired_tok}"},
        )
        assert r_exp.status_code == 401
        assert r_exp.json()["error"]["code"] == "AUTH_TOKEN_EXPIRED"

        for bad_claim in ({"iss": "evil-issuer"}, {"aud": "other-client"}):
            claims = {
                "sub": user_id,
                "role": "user",
                "ver": 1,
                "jti": str(uuid4()),
                "iat": now,
                "exp": now + 900,
                "iss": "fitmirror-api",
                "aud": "fitmirror-clients",
                **bad_claim,
            }
            bad_tok = jwt.encode(claims, valid_priv, algorithm="EdDSA")
            r_bad = await client.get(
                "/api/v1/_test/whoami",
                headers={"Authorization": f"Bearer {bad_tok}"},
            )
            assert r_bad.status_code == 401
            assert r_bad.json()["error"]["code"] == "AUTH_INVALID_TOKEN"


@pytest.mark.asyncio
async def test_single_session_logout_flushall_resilience_and_logout_all(auth_app: FastAPI) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=auth_app), base_url="http://test"
    ) as client:
        email = f"logout_{uuid4().hex[:6]}@example.com"
        sess_a = await _register_helper(client, auth_app, email=email)
        sess_b = (
            await client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": STRONG_PASSWORD},
            )
        ).json()

        # Single-session logout on Session A leaves Session B active
        out_a = await client.post(
            "/api/v1/auth/logout",
            headers={"Authorization": f"Bearer {sess_a['tokens']['access_token']}"},
            json={
                "refresh_token": sess_a["tokens"]["refresh_token"],
                "all_sessions": False,
            },
        )
        assert out_a.status_code == 204

        check_a = await client.get(
            "/api/v1/_test/whoami",
            headers={"Authorization": f"Bearer {sess_a['tokens']['access_token']}"},
        )
        assert check_a.status_code == 401
        assert check_a.json()["error"]["code"] == "AUTH_TOKEN_REVOKED"

        # Session B still works cleanly
        check_b = await client.get(
            "/api/v1/_test/whoami",
            headers={"Authorization": f"Bearer {sess_b['tokens']['access_token']}"},
        )
        assert check_b.status_code == 200

        # Redis FLUSHALL loses cache -> PostgreSQL revoked_access_tokens STILL rejects A
        await auth_app.state.redis_client.flushall()
        check_a_after_flush = await client.get(
            "/api/v1/_test/whoami",
            headers={"Authorization": f"Bearer {sess_a['tokens']['access_token']}"},
        )
        assert check_a_after_flush.status_code == 401
        assert check_a_after_flush.json()["error"]["code"] == "AUTH_TOKEN_REVOKED"

        # Logout-all on Session B increments token_version -> revokes B and all refresh tokens
        out_all = await client.post(
            "/api/v1/auth/logout",
            headers={"Authorization": f"Bearer {sess_b['tokens']['access_token']}"},
            json={"all_sessions": True},
        )
        assert out_all.status_code == 204

        check_b_revoked = await client.get(
            "/api/v1/_test/whoami",
            headers={"Authorization": f"Bearer {sess_b['tokens']['access_token']}"},
        )
        assert check_b_revoked.status_code == 401

        refresh_b_revoked = await client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": sess_b["tokens"]["refresh_token"]},
        )
        assert refresh_b_revoked.status_code == 401

        # Immediate login with simulated -2s app clock skew succeeds via current token_version
        sess_c = (
            await client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": STRONG_PASSWORD},
            )
        ).json()
        sec: SecurityManager = auth_app.state.security_manager
        current_ver = sec.decode_access_token(sess_c["tokens"]["access_token"]).token_version
        assert current_ver >= 2
        skewed_tok, _, _ = sec.create_access_token(
            user_id=UUID(sess_c["user"]["id"]),
            role="user",
            token_version=current_ver,
            now=datetime.now(UTC) - timedelta(seconds=2),
        )
        skew_ok = await client.get(
            "/api/v1/_test/whoami",
            headers={"Authorization": f"Bearer {skewed_tok}"},
        )
        assert skew_ok.status_code == 200
        assert skew_ok.json()["token_version"] == current_ver


@pytest.mark.asyncio
async def test_refresh_rotation_replay_detection_and_concurrent_refresh(auth_app: FastAPI) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=auth_app), base_url="http://test"
    ) as client:
        email = f"refresh_{uuid4().hex[:6]}@example.com"
        reg = await _register_helper(client, auth_app, email=email)
        rt1 = reg["tokens"]["refresh_token"]

        # Valid single-use rotation -> rt2
        rot1 = await client.post("/api/v1/auth/refresh", json={"refresh_token": rt1})
        assert rot1.status_code == 200
        rt2 = rot1.json()["tokens"]["refresh_token"]
        access2 = rot1.json()["tokens"]["access_token"]
        assert rt2 != rt1

        # Replay of old rt1 triggers family revocation & bumps token_version
        replay = await client.post("/api/v1/auth/refresh", json={"refresh_token": rt1})
        assert replay.status_code == 401
        assert replay.json()["error"]["code"] == "AUTH_TOKEN_REUSE_DETECTED"

        # Descendant rt2 and minted access2 are now both dead!
        rot2_after_replay = await client.post("/api/v1/auth/refresh", json={"refresh_token": rt2})
        assert rot2_after_replay.status_code == 401
        me_after_replay = await client.get(
            "/api/v1/_test/whoami",
            headers={"Authorization": f"Bearer {access2}"},
        )
        assert me_after_replay.status_code == 401

        # Concurrent double refresh on a fresh login session: exactly 1 succeeds, 1 rejects replay
        login2 = (
            await client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": STRONG_PASSWORD},
            )
        ).json()
        concurrent_rt = login2["tokens"]["refresh_token"]
        res1, res2 = await asyncio.gather(
            client.post("/api/v1/auth/refresh", json={"refresh_token": concurrent_rt}),
            client.post("/api/v1/auth/refresh", json={"refresh_token": concurrent_rt}),
        )
        statuses = sorted([res1.status_code, res2.status_code])
        assert statuses == [200, 401]
        failed = res1 if res1.status_code == 401 else res2
        assert failed.json()["error"]["code"] == "AUTH_TOKEN_REUSE_DETECTED"


@pytest.mark.asyncio
async def test_concurrent_login_racing_logout_all_leaves_zero_orphan_refresh_tokens(
    auth_app: FastAPI,
) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=auth_app), base_url="http://test"
    ) as client:
        email = f"race_{uuid4().hex[:6]}@example.com"
        reg = await _register_helper(client, auth_app, email=email)
        user_id = UUID(reg["user"]["id"])
        sec: SecurityManager = auth_app.state.security_manager
        claims = sec.decode_access_token(reg["tokens"]["access_token"])

    session_factory = auth_app.state.session_factory
    settings: Settings = auth_app.state.settings
    redis_client = auth_app.state.redis_client

    async def do_login() -> str:
        async with session_factory() as s:
            resp = await login_user(
                payload=LoginRequest(email=email, password=STRONG_PASSWORD),
                client_ip="127.0.0.1",
                user_agent="pytest-race",
                db=s,
                redis_client=redis_client,
                security=sec,
                settings=settings,
            )
            return resp.tokens.refresh_token

    async def do_logout_all() -> None:
        async with session_factory() as s:
            await logout_session(
                user_id=user_id,
                claims=claims,
                payload=LogoutRequest(all_sessions=True),
                db=s,
                redis_client=redis_client,
                security=sec,
            )

    raced_refresh_token, _ = await asyncio.gather(do_login(), do_logout_all())

    # If login serialized AFTER logout-all, token_version == 2 so refresh succeeds legitimately;
    # if login committed BEFORE logout-all, issued_token_version(1) < token_version(2) rejects!
    async with AsyncClient(
        transport=ASGITransport(app=auth_app), base_url="http://test"
    ) as client:
        async with session_factory() as s:
            current_ver = await s.scalar(select(User.token_version).where(User.id == user_id))
            rt_ver = await s.scalar(
                select(RefreshToken.issued_token_version).where(
                    RefreshToken.token_hash == sec.hash_refresh_token(raced_refresh_token)
                )
            )
        assert current_ver == 2
        check_refresh = await client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": raced_refresh_token},
        )
        if rt_ver < current_ver:
            assert check_refresh.status_code == 401
        else:
            assert check_refresh.status_code == 200


@pytest.mark.asyncio
async def test_fail_closed_redis_and_postgres_outages(auth_app: FastAPI) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=auth_app), base_url="http://test"
    ) as client:
        email = f"outage_{uuid4().hex[:6]}@example.com"
        reg = await _register_helper(client, auth_app, email=email)
        valid_token = reg["tokens"]["access_token"]

    # 1. Simulate real Redis outage (unreachable local port 6399)
    priv_pem, pub_pem = _make_ed25519_pems()
    down_redis_settings = Settings(
        jwt_private_key_pem=priv_pem,
        jwt_public_key_pem=pub_pem,
        redis_url="redis://127.0.0.1:6399/0",
        redis_socket_timeout_sec=0.2,
    )
    app_redis_down = create_app(down_redis_settings)
    _attach_test_protected_probe(app_redis_down)
    async with app_redis_down.router.lifespan_context(app_redis_down):
        sec_r: SecurityManager = app_redis_down.state.security_manager
        tok_r, _, _ = sec_r.create_access_token(
            user_id=UUID(reg["user"]["id"]), role="user", token_version=1
        )
        async with AsyncClient(
            transport=ASGITransport(app=app_redis_down), base_url="http://test"
        ) as c_r:
            resp = await c_r.get(
                "/api/v1/_test/whoami",
                headers={"Authorization": f"Bearer {tok_r}"},
            )
            assert resp.status_code == 503
            assert resp.json()["error"]["code"] == "SERVICE_UNAVAILABLE"

    # 2. Simulate real PostgreSQL outage (unreachable local port 5499)
    down_pg_settings = Settings(
        jwt_private_key_pem=priv_pem,
        jwt_public_key_pem=pub_pem,
        database_url="postgresql+asyncpg://fitmirror:fitmirror_dev_pw@127.0.0.1:5499/fitmirror",
    )
    app_pg_down = create_app(down_pg_settings)
    _attach_test_protected_probe(app_pg_down)
    async with app_pg_down.router.lifespan_context(app_pg_down):
        sec_p: SecurityManager = app_pg_down.state.security_manager
        tok_p, _, _ = sec_p.create_access_token(
            user_id=UUID(reg["user"]["id"]), role="user", token_version=1
        )
        async with AsyncClient(
            transport=ASGITransport(app=app_pg_down), base_url="http://test"
        ) as c_p:
            resp = await c_p.get(
                "/api/v1/_test/whoami",
                headers={"Authorization": f"Bearer {tok_p}"},
            )
            assert resp.status_code == 503
            assert resp.json()["error"]["code"] == "SERVICE_UNAVAILABLE"

    assert valid_token


@pytest.mark.asyncio
async def test_suspended_and_deleted_account_rejection(auth_app: FastAPI) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=auth_app), base_url="http://test"
    ) as client:
        email = f"status_{uuid4().hex[:6]}@example.com"
        reg = await _register_helper(client, auth_app, email=email)
        user_id = UUID(reg["user"]["id"])
        token = reg["tokens"]["access_token"]
        rt = reg["tokens"]["refresh_token"]

        # Suspend user
        async with auth_app.state.session_factory() as s:
            await s.execute(
                update(User).where(User.id == user_id).values(account_status="suspended")
            )
            await s.commit()

        assert (
            await client.get(
                "/api/v1/_test/whoami", headers={"Authorization": f"Bearer {token}"}
            )
        ).status_code == 403
        assert (
            await client.post("/api/v1/auth/refresh", json={"refresh_token": rt})
        ).status_code == 403
        assert (
            await client.post(
                "/api/v1/auth/login", json={"email": email, "password": STRONG_PASSWORD}
            )
        ).status_code == 403

        # Soft-delete / pending_deletion user
        async with auth_app.state.session_factory() as s:
            await s.execute(
                update(User)
                .where(User.id == user_id)
                .values(account_status="pending_deletion", deleted_at=datetime.now(UTC))
            )
            await s.commit()

        me_del = await client.get(
            "/api/v1/_test/whoami", headers={"Authorization": f"Bearer {token}"}
        )
        assert me_del.status_code == 401
        assert me_del.json()["error"]["code"] == "AUTH_ACCOUNT_DELETED"
        assert (
            await client.post("/api/v1/auth/refresh", json={"refresh_token": rt})
        ).status_code == 401
        # Login returns generic 401 AUTH_INVALID_CREDENTIALS
        assert (
            await client.post(
                "/api/v1/auth/login", json={"email": email, "password": STRONG_PASSWORD}
            )
        ).status_code == 401


@pytest.mark.asyncio
async def test_register_rate_limit_and_login_backoff() -> None:
    priv_pem, pub_pem = _make_ed25519_pems()
    settings = Settings(
        jwt_private_key_pem=priv_pem,
        jwt_public_key_pem=pub_pem,
        register_rate_limit_requests=3,
        register_rate_limit_window_seconds=60,
        login_backoff_threshold=3,
        login_backoff_base_seconds=5,
    )
    app = create_app(settings)
    emails_created: list[str] = []

    try:
        async with app.router.lifespan_context(app):
            await app.state.redis_client.flushdb()
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                # 3 registrations allowed, 4th returns 429 RATE_LIMIT_EXCEEDED + Retry-After
                for idx in range(3):
                    em = f"rl_{idx}_{uuid4().hex[:6]}@example.com"
                    emails_created.append(em)
                    r = await client.post(
                        "/api/v1/auth/register",
                        json={
                            "email": em,
                            "password": STRONG_PASSWORD,
                            "display_name": "Rate User",
                            "is_adult_confirmed": True,
                        },
                    )
                    assert r.status_code == 201

                blocked_reg = await client.post(
                    "/api/v1/auth/register",
                    json={
                        "email": f"rl_blocked_{uuid4().hex[:6]}@example.com",
                        "password": STRONG_PASSWORD,
                        "display_name": "Rate User",
                        "is_adult_confirmed": True,
                    },
                )
                assert blocked_reg.status_code == 429
                assert blocked_reg.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
                assert int(blocked_reg.headers["Retry-After"]) >= 1

                # 3 failed logins trigger exponential backoff on 4th attempt
                target_email = emails_created[0]
                for _ in range(3):
                    fail_r = await client.post(
                        "/api/v1/auth/login",
                        json={"email": target_email, "password": "WrongPassword#123"},
                    )
                    assert fail_r.status_code == 401

                throttled_login = await client.post(
                    "/api/v1/auth/login",
                    json={"email": target_email, "password": STRONG_PASSWORD},
                )
                assert throttled_login.status_code == 429
                assert throttled_login.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
                assert int(throttled_login.headers["Retry-After"]) >= 1
            await app.state.redis_client.flushdb()
    finally:
        engine = build_async_engine(settings)
        try:
            async with engine.begin() as conn:
                if emails_created:
                    uids = (
                        await conn.execute(
                            select(UserIdentity.user_id).where(
                                UserIdentity.identifier.in_(emails_created)
                            )
                        )
                    ).scalars().all()
                    if uids:
                        await conn.execute(delete(AuditLog).where(AuditLog.resource_id.in_(uids)))
                        await conn.execute(delete(User).where(User.id.in_(uids)))
        finally:
            await engine.dispose()


@pytest.mark.asyncio
async def test_sqlstate_40p01_deadlock_retry_recovers_cleanly(auth_app: FastAPI) -> None:
    """Verify bounded deadlock retry rolls back and completes cleanly on SQLSTATE 40P01."""

    class FakeOrigDeadlockError(Exception):
        sqlstate = "40P01"
        pgcode = "40P01"

    session_factory = auth_app.state.session_factory
    async with session_factory() as db:
        attempts_seen: list[int] = []

        async def flaky_txn(attempt: int) -> int:
            attempts_seen.append(attempt)
            if attempt == 1:
                raise DBAPIError("SELECT 1", {}, FakeOrigDeadlockError("deadlock detected"))
            val = await db.scalar(select(func.count()).select_from(User))
            return int(val or 0)

        result = await run_with_deadlock_retry(db, flaky_txn, max_attempts=3)
        assert attempts_seen == [1, 2]
        assert result >= 0


def test_structured_logging_redacts_secrets() -> None:
    """Verify log redaction scrubs tokens, passwords, and secrets cleanly."""
    from app.core.logging import _redact_sensitive

    event = _redact_sensitive(
        None,
        "info",
        {
            "event": "test_event",
            "password": "secret-value",
            "access_token": "jwt-value",
            "refresh_token": "rt-value",
            "request_id": "req-123",
        },
    )
    assert event["password"] == "[REDACTED]"
    assert event["access_token"] == "[REDACTED]"
    assert event["refresh_token"] == "[REDACTED]"
    assert event["request_id"] == "req-123"
