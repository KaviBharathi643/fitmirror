"""Live PG16, Redis 7 & LocalStack S3 tests for Saved Outfits, Promotion & Compare."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from app.adapters.s3_storage import S3StorageAdapter
from app.core.config import Settings
from app.core.database import build_async_engine
from app.core.redis import build_redis_client
from app.core.security import SecurityManager
from app.main import create_app
from app.models import (
    AuditLog,
    DeletionRequest,
    Garment,
    GarmentAsset,
    GenerationCache,
    Outfit,
    OutfitItem,
    PersonProfile,
    PersonRepresentation,
    TryOnJob,
    TryOnResult,
    User,
    UserIdentity,
)
from app.modules.privacy.deletion_service import (
    execute_deletion_purge,
    run_unsaved_preview_expiry_sweep,
)
from app.modules.tryon.worker_pipeline import execute_tryon_job
from app.ports.object_storage import ObjectStorageError
from app.ports.tryon_provider import TryOnGenerationRequest, TryOnGenerationResponse
from tests.test_auth_and_security import STRONG_PASSWORD, _make_ed25519_pems
from tests.test_sanitization_validation_and_repr import _make_textured_rgb_bytes
from tests.test_tryon_jobs_and_cache import _seed_ready_inputs


@pytest.fixture
async def outfits_app() -> AsyncIterator[tuple[FastAPI, S3StorageAdapter, Settings]]:
    priv_pem, pub_pem = _make_ed25519_pems()
    bucket = f"fitmirror-out-{uuid4().hex[:10]}"
    settings = Settings(
        jwt_private_key_pem=priv_pem,
        jwt_public_key_pem=pub_pem,
        s3_bucket_name=bucket,
        register_rate_limit_requests=50,
    )
    app = create_app(settings)
    storage = S3StorageAdapter(settings)
    await storage.ensure_bucket_exists()

    redis_cleanup = build_redis_client(settings)
    created_emails: set[str] = set()
    created_del_ids: set[UUID] = set()
    app.state._test_emails = created_emails
    app.state._test_del_ids = created_del_ids

    try:
        async with app.router.lifespan_context(app):
            await redis_cleanup.flushdb()
            yield app, storage, settings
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
                        job_ids = (
                            await conn.execute(
                                select(TryOnJob.id).where(TryOnJob.user_id.in_(uids))
                            )
                        ).scalars().all()
                        out_ids = (
                            await conn.execute(
                                select(Outfit.id).where(Outfit.user_id.in_(uids))
                            )
                        ).scalars().all()
                        garm_ids = (
                            await conn.execute(
                                select(Garment.id).where(Garment.owner_user_id.in_(uids))
                            )
                        ).scalars().all()
                        prof_ids = (
                            await conn.execute(
                                select(PersonProfile.id).where(PersonProfile.user_id.in_(uids))
                            )
                        ).scalars().all()
                        await conn.execute(
                            delete(AuditLog).where(
                                AuditLog.resource_id.in_(
                                    list(uids)
                                    + list(del_ids)
                                    + list(created_del_ids)
                                    + list(job_ids)
                                    + list(out_ids)
                                    + list(garm_ids)
                                    + list(prof_ids)
                                )
                            )
                        )
                        await conn.execute(delete(OutfitItem).where(OutfitItem.user_id.in_(uids)))
                        await conn.execute(delete(Outfit).where(Outfit.user_id.in_(uids)))
                        await conn.execute(
                            delete(GenerationCache).where(GenerationCache.user_id.in_(uids))
                        )
                        await conn.execute(
                            delete(TryOnResult).where(TryOnResult.user_id.in_(uids))
                        )
                        await conn.execute(delete(TryOnJob).where(TryOnJob.user_id.in_(uids)))
                        if garm_ids:
                            await conn.execute(
                                delete(GarmentAsset).where(GarmentAsset.garment_id.in_(garm_ids))
                            )
                        if prof_ids:
                            await conn.execute(
                                delete(PersonRepresentation).where(
                                    PersonRepresentation.person_profile_id.in_(prof_ids)
                                )
                            )
                        await conn.execute(
                            delete(DeletionRequest).where(DeletionRequest.user_id.in_(uids))
                        )
                        await conn.execute(delete(Garment).where(Garment.owner_user_id.in_(uids)))
                        await conn.execute(
                            delete(PersonProfile).where(PersonProfile.user_id.in_(uids))
                        )
                        await conn.execute(delete(User).where(User.id.in_(uids)))
                if created_del_ids:
                    await conn.execute(
                        delete(DeletionRequest).where(DeletionRequest.id.in_(list(created_del_ids)))
                    )
        finally:
            await engine.dispose()


async def _register_user(client: AsyncClient, app: FastAPI, tag: str) -> tuple[str, UUID]:
    email = f"outfits-{tag}-{uuid4().hex[:8]}@example.com"
    app.state._test_emails.add(email)
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": STRONG_PASSWORD,
            "display_name": f"Outfits {tag}",
            "is_adult_confirmed": True,
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    return body["tokens"]["access_token"], UUID(body["user"]["id"])


class _QuickProvider:
    @property
    def provider_id(self) -> str:
        return "vertex_ai"

    @property
    def model_version(self) -> str:
        return "virtual-try-on-001"

    async def generate(self, _req: TryOnGenerationRequest) -> TryOnGenerationResponse:
        img = _make_textured_rgb_bytes(width=768, height=1024, fmt="PNG", brightness=155)
        return TryOnGenerationResponse(
            image_bytes=img,
            mime_type="image/png",
            width_px=768,
            height_px=1024,
            provider_id=self.provider_id,
            model_version=self.model_version,
            estimated_cost_usd=Decimal("0.06000"),
        )


async def _create_succeeded_result(
    client: AsyncClient,
    app: FastAPI,
    storage: S3StorageAdapter,
    settings: Settings,
    *,
    headers: dict[str, str],
    prof_id: UUID,
    garm_id: UUID,
) -> UUID:
    security = SecurityManager(settings)
    j_resp = await client.post(
        "/api/v1/tryon/jobs",
        headers=headers,
        json={
            "person_profile_id": str(prof_id),
            "garment_id": str(garm_id),
            "force_regenerate": True,
        },
    )
    assert j_resp.status_code == 202
    job_id = UUID(j_resp.json()["job_id"])
    async with app.state.session_factory() as db:
        out = await execute_tryon_job(
            job_id=job_id,
            db=db,
            storage=storage,
            security=security,
            settings=settings,
            provider=_QuickProvider(),
        )
        assert out.status == "succeeded" and out.result_id is not None
        return out.result_id


@pytest.mark.asyncio
async def test_outfits_save_promote_compare_rollback_and_7d_independence(
    outfits_app: tuple[FastAPI, S3StorageAdapter, Settings],
) -> None:
    app, storage, settings = outfits_app
    security = SecurityManager(settings)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        token_a, user_a = await _register_user(client, app, "oa")
        token_b, user_b = await _register_user(client, app, "ob")
        headers_a = {"Authorization": f"Bearer {token_a}"}
        headers_b = {"Authorization": f"Bearer {token_b}"}

        prof_a, _ra, garm_a1, _ = await _seed_ready_inputs(app, storage, user_id=user_a)
        prof_b, _rb, garm_b, _ = await _seed_ready_inputs(app, storage, user_id=user_b)

        res1_id = await _create_succeeded_result(
            client, app, storage, settings, headers=headers_a, prof_id=prof_a, garm_id=garm_a1
        )
        res2_id = await _create_succeeded_result(
            client, app, storage, settings, headers=headers_a, prof_id=prof_a, garm_id=garm_a1
        )
        res3_id = await _create_succeeded_result(
            client, app, storage, settings, headers=headers_a, prof_id=prof_a, garm_id=garm_a1
        )
        res_b_id = await _create_succeeded_result(
            client, app, storage, settings, headers=headers_b, prof_id=prof_b, garm_id=garm_b
        )

        # 1. Cross-tenant save blocked -> 404
        assert (
            await client.post(
                "/api/v1/outfits",
                headers=headers_b,
                json={"name": "Stolen Look", "tryon_result_id": str(res1_id)},
            )
        ).status_code == 404

        # 2. Save Outfit promotes unsaved/ -> saved/{user_id}/{outfit_id}/render.webp
        idem = f"save-{uuid4().hex}"
        s1 = await client.post(
            "/api/v1/outfits",
            headers={**headers_a, "Idempotency-Key": idem},
            json={
                "name": "Casual Oxford Look",
                "tryon_result_id": str(res1_id),
                "notes": "Clean collar drape",
            },
        )
        assert s1.status_code == 201, s1.text
        o1 = s1.json()
        o1_id = UUID(o1["id"])
        assert len(o1["garment_slots"]) == 1
        assert o1["garment_slots"][0]["slot"] == "upper_body"
        assert o1["person"]["person_profile_id"] == str(prof_a)

        # Idempotency replay -> 200 + X-Idempotency-Replayed
        s1_rep = await client.post(
            "/api/v1/outfits",
            headers={**headers_a, "Idempotency-Key": idem},
            json={
                "name": "Casual Oxford Look",
                "tryon_result_id": str(res1_id),
                "notes": "Clean collar drape",
            },
        )
        assert s1_rep.status_code == 200
        assert s1_rep.headers.get("X-Idempotency-Replayed") == "true"
        assert s1_rep.json()["id"] == str(o1_id)

        # Conflicting Idempotency-Key -> 409
        assert (
            await client.post(
                "/api/v1/outfits",
                headers={**headers_a, "Idempotency-Key": idem},
                json={"name": "Other Name", "tryon_result_id": str(res1_id)},
            )
        ).status_code == 409

        # Save outfits 2 & 3 + User B outfit
        o2_id = UUID(
            (
                await client.post(
                    "/api/v1/outfits",
                    headers=headers_a,
                    json={"name": "Look Two", "tryon_result_id": str(res2_id)},
                )
            ).json()["id"]
        )
        o3_id = UUID(
            (
                await client.post(
                    "/api/v1/outfits",
                    headers=headers_a,
                    json={"name": "Look Three", "tryon_result_id": str(res3_id)},
                )
            ).json()["id"]
        )
        ob_id = UUID(
            (
                await client.post(
                    "/api/v1/outfits",
                    headers=headers_b,
                    json={"name": "User B Look", "tryon_result_id": str(res_b_id)},
                )
            ).json()["id"]
        )

        # 3. DB failure AFTER S3 CopyObject rolls back orphaned S3 saved/ key!
        copied_keys: list[str] = []
        app_storage = app.state.storage
        orig_copy = app_storage.copy_object

        async def _capture_copy(src: str, dst: str, *, owner_user_id: UUID) -> object:
            copied_keys.append(dst)
            return await orig_copy(src, dst, owner_user_id=owner_user_id)

        app_storage.copy_object = _capture_copy  # type: ignore[method-assign]
        try:
            with patch(
                "app.modules.outfits.service.OutfitItem",
                side_effect=RuntimeError("Simulated DB flush error"),
            ):
                fail_save = await client.post(
                    "/api/v1/outfits",
                    headers=headers_a,
                    json={"name": "Should Rollback", "tryon_result_id": str(res2_id)},
                )
                assert fail_save.status_code == 503
        finally:
            app_storage.copy_object = orig_copy  # type: ignore[method-assign]

        assert len(copied_keys) == 1
        with pytest.raises(ObjectStorageError):
            await storage.head_object(copied_keys[0], owner_user_id=user_a)

        # 4. List cursor pagination, search & PATCH
        p_page = await client.get(
            "/api/v1/outfits",
            headers=headers_a,
            params={"limit": 2},
        )
        assert p_page.status_code == 200
        assert len(p_page.json()["items"]) == 2
        assert p_page.json()["page"]["has_more"] is True
        p_page2 = await client.get(
            "/api/v1/outfits",
            headers=headers_a,
            params={"limit": 2, "cursor": p_page.json()["page"]["next_cursor"]},
        )
        assert len(p_page2.json()["items"]) == 1
        assert p_page2.json()["page"]["has_more"] is False

        patch_r = await client.patch(
            f"/api/v1/outfits/{o1_id}",
            headers=headers_a,
            json={"name": "Renamed Oxford Look", "notes": "Updated notes"},
        )
        assert patch_r.status_code == 200
        assert patch_r.json()["name"] == "Renamed Oxford Look"

        # 5. Compare 1-3 outfits + cross-tenant protection + invalid counts
        cmp_resp = await client.get(
            "/api/v1/outfits/compare",
            headers=headers_a,
            params={"ids": f"{o1_id},{o3_id},{o2_id}"},
        )
        assert cmp_resp.status_code == 200
        assert [row["id"] for row in cmp_resp.json()["items"]] == [
            str(o1_id),
            str(o3_id),
            str(o2_id),
        ]

        # Including User B's outfit ID -> 404 ONE_OR_MORE_OUTFITS_NOT_FOUND
        cmp_cross = await client.get(
            "/api/v1/outfits/compare",
            headers=headers_a,
            params={"ids": f"{o1_id},{ob_id}"},
        )
        assert cmp_cross.status_code == 404
        assert cmp_cross.json()["error"]["code"] == "ONE_OR_MORE_OUTFITS_NOT_FOUND"

        # 4 IDs -> 422 INVALID_COMPARE_COUNT
        cmp_too_many = await client.get(
            "/api/v1/outfits/compare",
            headers=headers_a,
            params={"ids": f"{o1_id},{o2_id},{o3_id},{ob_id}"},
        )
        assert cmp_too_many.status_code == 422
        assert cmp_too_many.json()["error"]["code"] == "INVALID_COMPARE_COUNT"

        # 6. Composite FK protection: Outfit referencing other user's source_result fails check
        async with app.state.session_factory() as db:
            db.add(
                Outfit(
                    id=uuid4(),
                    user_id=user_a,
                    name="Cross Source",
                    person_profile_id=prof_a,
                    source_result_id=res_b_id,
                    saved_image_s3_key=f"saved/{user_a}/{uuid4()}/render.webp",
                )
            )
            with pytest.raises(IntegrityError):
                await db.commit()
            await db.rollback()

        # 7. Seven-day unsaved preview expiry removes unsaved preview WITHOUT deleting saved Outfit!
        async with app.state.session_factory() as db:
            await db.execute(
                update(TryOnResult)
                .where(TryOnResult.id == res1_id)
                .values(expires_at=datetime.now(UTC) - timedelta(hours=1))
            )
            await db.commit()
            sweep = await run_unsaved_preview_expiry_sweep(
                db=db, storage=storage, security=security
            )
            assert sweep.purged_count == 1

        # Unsaved result now 404s, yet saved Outfit o1 still exists & serves signed saved/ image!
        assert (
            await client.get(f"/api/v1/tryon/results/{res1_id}", headers=headers_a)
        ).status_code == 404
        o1_after = await client.get(f"/api/v1/outfits/{o1_id}", headers=headers_a)
        assert o1_after.status_code == 200
        assert o1_after.json()["source_result_id"] is None

        # 8. T=0 Outfit deletion & 72h purge deletes saved/ S3 object and Outfit row
        del_r = await client.delete(f"/api/v1/outfits/{o1_id}", headers=headers_a)
        assert del_r.status_code == 202
        del_id = UUID(del_r.json()["deletion_request_id"])
        app.state._test_del_ids.add(del_id)

        assert (await client.get(f"/api/v1/outfits/{o1_id}", headers=headers_a)).status_code == 404
        async with app.state.session_factory() as db:
            purge = await execute_deletion_purge(
                deletion_request_id=del_id, db=db, storage=storage
            )
            assert purge.status == "completed"
            assert purge.deleted_s3_count >= 1
            assert (
                await db.execute(select(Outfit).where(Outfit.id == o1_id))
            ).scalar_one_or_none() is None
        with pytest.raises(ObjectStorageError):
            await storage.head_object(f"saved/{user_a}/{o1_id}/render.webp", owner_user_id=user_a)
