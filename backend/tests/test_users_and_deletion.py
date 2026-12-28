"""Live PostgreSQL 16 & Redis 7 integration tests for Step 4 user profile & T=0 deletion."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.core.config import Settings
from app.core.database import build_async_engine
from app.core.redis import build_redis_client
from app.main import create_app
from app.models import (
    AuditLog,
    DeletionRequest,
    Garment,
    Outfit,
    PersonProfile,
    RefreshToken,
    TryOnJob,
    TryOnResult,
    User,
    UserIdentity,
    WardrobeItem,
)
from app.models.profiles import PersonRepresentation
from app.seeds.catalog_seed import deterministic_seed_uuid
from tests.test_auth_and_security import STRONG_PASSWORD, _make_ed25519_pems


@pytest.fixture
async def users_app() -> AsyncIterator[FastAPI]:
    priv_pem, pub_pem = _make_ed25519_pems()
    settings = Settings(
        jwt_private_key_pem=priv_pem,
        jwt_public_key_pem=pub_pem,
        register_rate_limit_requests=50,
    )
    app = create_app(settings)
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
        engine = build_async_engine(settings)
        try:
            async with engine.begin() as conn:
                if created_emails:
                    uids = (
                        await conn.execute(
                            select(UserIdentity.user_id).where(
                                UserIdentity.identifier.in_(list(created_emails))
                            )
                        )
                    ).scalars().all()
                    if uids:
                        del_ids = (
                            await conn.execute(
                                select(DeletionRequest.id).where(DeletionRequest.user_id.in_(uids))
                            )
                        ).scalars().all()
                        await conn.execute(
                            delete(AuditLog).where(
                                AuditLog.resource_id.in_(list(uids) + list(del_ids))
                            )
                        )
                        await conn.execute(
                            delete(DeletionRequest).where(DeletionRequest.user_id.in_(uids))
                        )
                        await conn.execute(delete(User).where(User.id.in_(uids)))
        finally:
            await engine.dispose()


async def _register(client: AsyncClient, app: FastAPI, *, email: str, name: str) -> dict:
    app.state._test_created_emails.add(email.lower())
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": STRONG_PASSWORD,
            "display_name": name,
            "is_adult_confirmed": True,
            "accepted_terms_version": "v1-2026-12",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.mark.asyncio
async def test_get_and_patch_users_me_with_counts_and_preferences(users_app: FastAPI) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=users_app), base_url="http://test"
    ) as client:
        # Unauthenticated request fails 401
        unauth = await client.get("/api/v1/users/me")
        assert unauth.status_code == 401

        email = f"me_{uuid4().hex[:6]}@example.com"
        reg = await _register(client, users_app, email=email, name="Meera Nair")
        user_id = UUID(reg["user"]["id"])
        token = reg["tokens"]["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Initial GET /users/me returns defaults and 0 user counts (ignores 4 sample profiles)
        me_resp = await client.get("/api/v1/users/me", headers=headers)
        assert me_resp.status_code == 200
        body = me_resp.json()
        assert body["email"] == email
        assert body["display_name"] == "Meera Nair"
        assert body["preferences"]["theme"] == "light"
        assert body["preferences"]["image_privacy_mode"] == "private_signed"
        assert body["preferences"]["show_ai_badges"] is True
        assert body["counts"] == {
            "saved_outfits_count": 0,
            "wardrobe_count": 0,
            "profiles_count": 0,
        }

        # Add 1 active profile, 1 deleted profile, 1 wardrobe pin, 1 saved outfit -> check counts
        async with users_app.state.session_factory() as s:
            active_prof = PersonProfile(
                user_id=user_id,
                is_sample_model=False,
                name="Primary Front",
                framing_type="upper_body",
                original_s3_key=f"profiles/{user_id}/front.webp",
            )
            deleted_prof = PersonProfile(
                user_id=user_id,
                is_sample_model=False,
                name="Old Deleted",
                framing_type="upper_body",
                deleted_at=datetime.now(UTC),
            )
            s.add_all([active_prof, deleted_prof])
            await s.flush()

            s.add(
                WardrobeItem(
                    user_id=user_id,
                    garment_id=deterministic_seed_uuid("g-fs-01"),
                )
            )
            s.add(
                Outfit(
                    user_id=user_id,
                    name="Morning Look",
                    person_profile_id=active_prof.id,
                    saved_image_s3_key=f"saved/{user_id}/outfit1.webp",
                )
            )
            await s.commit()

        # Partial PATCH /users/me preserves omitted preference fields and updates counts
        patch_resp = await client.patch(
            "/api/v1/users/me",
            headers=headers,
            json={
                "display_name": "Meera K.",
                "preferences": {
                    "location": "Bengaluru, India",
                    "preferred_categories": ["upper_body"],
                    "preferred_styles": ["Smart Casual", "Formal"],
                    "theme": "dark",
                },
            },
        )
        assert patch_resp.status_code == 200
        patched = patch_resp.json()
        assert patched["display_name"] == "Meera K."
        assert patched["preferences"]["location"] == "Bengaluru, India"
        assert patched["preferences"]["preferred_categories"] == ["upper_body"]
        assert patched["preferences"]["preferred_styles"] == ["Smart Casual", "Formal"]
        assert patched["preferences"]["theme"] == "dark"
        assert patched["preferences"]["show_ai_badges"] is True
        assert patched["counts"] == {
            "saved_outfits_count": 1,
            "wardrobe_count": 1,
            "profiles_count": 1,
        }

        # Explicit null clears location without overwriting theme
        clear_loc = await client.patch(
            "/api/v1/users/me",
            headers=headers,
            json={"preferences": {"location": None}},
        )
        assert clear_loc.status_code == 200
        assert clear_loc.json()["preferences"]["location"] is None
        assert clear_loc.json()["preferences"]["theme"] == "dark"

        # Invalid theme fails 422
        bad_patch = await client.patch(
            "/api/v1/users/me",
            headers=headers,
            json={"preferences": {"theme": "neon-rainbow"}},
        )
        assert bad_patch.status_code == 422


@pytest.mark.asyncio
async def test_t0_account_deletion_revokes_immediately_and_isolates_deletion_status(
    users_app: FastAPI,
) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=users_app), base_url="http://test"
    ) as client:
        alice_email = f"alice_del_{uuid4().hex[:6]}@example.com"
        bob_email = f"bob_del_{uuid4().hex[:6]}@example.com"
        alice = await _register(client, users_app, email=alice_email, name="Alice")
        bob = await _register(client, users_app, email=bob_email, name="Bob")

        alice_id = UUID(alice["user"]["id"])
        bob_headers = {"Authorization": f"Bearer {bob['tokens']['access_token']}"}
        alice_headers = {"Authorization": f"Bearer {alice['tokens']['access_token']}"}
        alice_rt = alice["tokens"]["refresh_token"]

        # Create Alice's owned profile, representation, custom garment, result, and outfit
        async with users_app.state.session_factory() as s:
            prof = PersonProfile(
                user_id=alice_id,
                is_sample_model=False,
                name="Alice Selfie",
                framing_type="upper_body",
                original_s3_key=f"profiles/{alice_id}/orig.webp",
            )
            garm = Garment(
                owner_user_id=alice_id,
                is_system_catalog=False,
                name="Alice Custom Polo",
                category="upper_body",
                subcategory="Polo Shirts",
                is_tryon_supported=True,
                extraction_status="ready",
            )
            s.add_all([prof, garm])
            await s.flush()

            repr_row = PersonRepresentation(
                person_profile_id=prof.id,
                repr_version=1,
                status="ready",
                canonical_s3_key=f"repr/{alice_id}/canon.webp",
                pose_keypoints_s3_key=f"repr/{alice_id}/pose.json",
                silhouette_mask_s3_key=f"repr/{alice_id}/mask.png",
                torso_bbox_json={"x": 0, "y": 0, "w": 100, "h": 100},
                is_active=True,
            )
            s.add(repr_row)
            await s.flush()

            job = TryOnJob(
                user_id=alice_id,
                person_profile_id=prof.id,
                person_repr_id=repr_row.id,
                garment_id=garm.id,
                cache_key="9" * 64,
                provider="vertex_ai",
                model_version="virtual-try-on-001",
                status="succeeded",
            )
            s.add(job)
            await s.flush()

            res = TryOnResult(
                job_id=job.id,
                user_id=alice_id,
                person_profile_id=prof.id,
                garment_id=garm.id,
                preview_s3_key=f"unsaved/{alice_id}/prev.webp",
                width_px=768,
                height_px=1024,
                expires_at=datetime.now(UTC) + timedelta(days=7),
            )
            outfit = Outfit(
                user_id=alice_id,
                name="Alice Saved Look",
                person_profile_id=prof.id,
                saved_image_s3_key=f"saved/{alice_id}/look.webp",
            )
            s.add_all([res, outfit])
            await s.commit()

        # T=0 Account deletion returns 202 Accepted receipt
        del_resp = await client.delete("/api/v1/users/me", headers=alice_headers)
        assert del_resp.status_code == 202, del_resp.text
        receipt = del_resp.json()
        deletion_id = UUID(receipt["deletion_request_id"])
        assert receipt["target_type"] == "account"
        assert receipt["status"] == "pending"
        assert "72 hours" in receipt["backup_disclosure"]

        # Immediate T=0 revocation: Alice's JWT, refresh token, and login all fail immediately
        me_after = await client.get("/api/v1/users/me", headers=alice_headers)
        assert me_after.status_code == 401
        assert me_after.json()["error"]["code"] == "AUTH_ACCOUNT_DELETED"

        rt_after = await client.post("/api/v1/auth/refresh", json={"refresh_token": alice_rt})
        assert rt_after.status_code == 401

        login_after = await client.post(
            "/api/v1/auth/login",
            json={"email": alice_email, "password": STRONG_PASSWORD},
        )
        assert login_after.status_code == 401
        assert login_after.json()["error"]["code"] == "AUTH_INVALID_CREDENTIALS"

        # Cross-tenant isolation: Bob querying Alice's deletion_id gets 404 NOT_FOUND
        bob_lookup = await client.get(
            f"/api/v1/deletions/{deletion_id}",
            headers=bob_headers,
        )
        assert bob_lookup.status_code == 404
        assert bob_lookup.json()["error"]["code"] == "NOT_FOUND"

        # Verify own-deletion status endpoint works for active user (e.g. pending profile purge)
        async with users_app.state.session_factory() as s:
            bob_del = DeletionRequest(
                user_id=UUID(bob["user"]["id"]),
                actor_user_hash="b" * 64,
                target_type="person_profile",
                target_id=uuid4(),
                sla_deadline_at=datetime.now(UTC) + timedelta(hours=72),
            )
            s.add(bob_del)
            await s.commit()
            bob_del_id = bob_del.id

        bob_own = await client.get(f"/api/v1/deletions/{bob_del_id}", headers=bob_headers)
        assert bob_own.status_code == 200
        assert bob_own.json()["status"] == "pending"
        assert bob_own.json()["target_type"] == "person_profile"

        # Inspect database state: bumped token_version, revoked refresh tokens, S3 purge list
        async with users_app.state.session_factory() as s:
            u = await s.get(User, alice_id)
            assert u is not None
            assert u.account_status == "pending_deletion"
            assert u.deleted_at is not None
            # T=0 bumps token_version (1 -> 2); revoked refresh probe bumps again (2 -> 3)
            assert u.token_version == 3

            rts = (
                await s.scalars(select(RefreshToken).where(RefreshToken.user_id == alice_id))
            ).all()
            assert all(r.revoked_at is not None for r in rts)

            del_row = await s.get(DeletionRequest, deletion_id)
            assert del_row is not None
            assert set(del_row.s3_keys_to_purge) == {
                f"profiles/{alice_id}/orig.webp",
                f"repr/{alice_id}/canon.webp",
                f"repr/{alice_id}/pose.json",
                f"repr/{alice_id}/mask.png",
                f"unsaved/{alice_id}/prev.webp",
                f"saved/{alice_id}/look.webp",
            }
