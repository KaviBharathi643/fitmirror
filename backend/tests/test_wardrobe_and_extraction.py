"""Live PG16, Redis 7 & LocalStack S3 tests for Wardrobe, Classification & Garment Extraction."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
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
    Outfit,
    OutfitItem,
    PersonProfile,
    User,
    UserIdentity,
    WardrobeItem,
)
from app.modules.garments.extraction_pipeline import (
    process_confirmed_garment_upload,
)
from app.modules.garments.service import recover_pending_garment_extractions
from app.ports.garment_preprocessing import ExtractedGarmentArtifacts
from app.ports.job_dispatcher import QueueNames
from app.ports.object_storage import (
    ObjectStorageError,
    staging_upload_key,
)
from app.workers.broker import build_redis_broker, shutdown_worker_state, startup_worker_state
from app.workers.cpu_tasks import extract_garment_task
from tests.test_auth_and_security import STRONG_PASSWORD, _make_ed25519_pems
from tests.test_sanitization_validation_and_repr import _make_textured_rgb_bytes


@pytest.fixture
async def wardrobe_app() -> AsyncIterator[tuple[FastAPI, S3StorageAdapter, Settings]]:
    priv_pem, pub_pem = _make_ed25519_pems()
    bucket = f"fitmirror-ward-{uuid4().hex[:10]}"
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
    app.state._test_emails = created_emails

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
                        (
                            await conn.execute(
                                select(UserIdentity.user_id).where(
                                    UserIdentity.identifier.in_(list(created_emails))
                                )
                            )
                        )
                        .scalars()
                        .all()
                    )
                    if uids:
                        garm_ids = (
                            (
                                await conn.execute(
                                    select(Garment.id).where(Garment.owner_user_id.in_(uids))
                                )
                            )
                            .scalars()
                            .all()
                        )
                        del_ids = (
                            (
                                await conn.execute(
                                    select(DeletionRequest.id).where(
                                        DeletionRequest.user_id.in_(uids)
                                    )
                                )
                            )
                            .scalars()
                            .all()
                        )
                        await conn.execute(
                            delete(AuditLog).where(
                                AuditLog.resource_id.in_(
                                    list(uids) + list(garm_ids) + list(del_ids)
                                )
                            )
                        )
                        await conn.execute(delete(OutfitItem).where(OutfitItem.user_id.in_(uids)))
                        await conn.execute(delete(Outfit).where(Outfit.user_id.in_(uids)))
                        if garm_ids:
                            await conn.execute(
                                delete(GarmentAsset).where(GarmentAsset.garment_id.in_(garm_ids))
                            )
                        await conn.execute(
                            delete(WardrobeItem).where(WardrobeItem.user_id.in_(uids))
                        )
                        await conn.execute(
                            delete(DeletionRequest).where(DeletionRequest.user_id.in_(uids))
                        )
                        await conn.execute(delete(Garment).where(Garment.owner_user_id.in_(uids)))
                        await conn.execute(
                            delete(PersonProfile).where(PersonProfile.user_id.in_(uids))
                        )
                        await conn.execute(delete(User).where(User.id.in_(uids)))
        finally:
            await engine.dispose()


async def _register_user(client: AsyncClient, app: FastAPI, tag: str) -> tuple[str, UUID]:
    email = f"ward-{tag}-{uuid4().hex[:8]}@example.com"
    app.state._test_emails.add(email)
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": STRONG_PASSWORD,
            "display_name": f"Wardrobe {tag}",
            "is_adult_confirmed": True,
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    return body["tokens"]["access_token"], UUID(body["user"]["id"])


@pytest.mark.asyncio
async def test_classification_confirmation_authoritative_server_eligibility(
    wardrobe_app: tuple[FastAPI, S3StorageAdapter, Settings],
) -> None:
    app, storage, settings = wardrobe_app
    img_bytes = _make_textured_rgb_bytes(width=640, height=840, include_exif_gps=True)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        token, user_id = await _register_user(client, app, "cls")
        headers = {"Authorization": f"Bearer {token}"}

        # Upload valid garment image through real pipeline (honest needs_confirmation)
        ticket = (
            await client.post(
                "/api/v1/garments/upload-url",
                headers=headers,
                json={
                    "name": "Client Item",
                    "content_type": "image/jpeg",
                    "byte_size": len(img_bytes),
                },
            )
        ).json()
        garment_id = UUID(ticket["garment_id"])
        upload_id = ticket["upload_id"]
        staging_key = staging_upload_key(user_id, upload_id)
        async with storage._client() as s3:  # noqa: SLF001
            await s3.put_object(
                Bucket=settings.s3_bucket_name,
                Key=staging_key,
                Body=img_bytes,
                ContentType="image/jpeg",
            )
        confirm = await client.post(
            f"/api/v1/garments/{garment_id}/confirm-upload",
            headers=headers,
            json={"upload_id": upload_id},
        )
        assert confirm.status_code == 202

        security = SecurityManager(settings)
        async with app.state.session_factory() as db:
            outcome = await process_confirmed_garment_upload(
                garment_id=garment_id,
                upload_id=upload_id,
                crop_bbox=None,
                db=db,
                storage=storage,
                security=security,
                settings=settings,
            )
            assert outcome.extraction_status == "needs_confirmation"
            assert outcome.model_unavailable is True

        # Staging object must be cleaned up!
        with pytest.raises(ObjectStorageError):
            await storage.head_object(staging_key, owner_user_id=user_id)

        # Verify honest state before user confirmation
        detail_before = (await client.get(f"/api/v1/garments/{garment_id}", headers=headers)).json()
        assert detail_before["extraction_status"] == "needs_confirmation"
        assert (
            detail_before["predicted_attrs"]["extraction_status_detail"]
            == "EXTRACTION_MODEL_UNAVAILABLE"
        )
        assert detail_before["predicted_attrs"]["mask_generated"] is False
        assert detail_before["image_url"] is not None
        assert detail_before["image_url"]["role"] == "sanitized_original"

        # 1. Confirm unsupported category while spoofing is_tryon_supported=true -> False
        spoof_resp = await client.post(
            f"/api/v1/garments/{garment_id}/confirm-classification",
            headers=headers,
            json={
                "name": "Wool Tailored Blazer",
                "category": "outerwear",
                "subcategory": "Blazers",
                "is_tryon_supported": True,
                "add_to_wardrobe": True,
            },
        )
        assert spoof_resp.status_code == 200, spoof_resp.text
        spoof_data = spoof_resp.json()
        assert spoof_data["is_tryon_supported"] is False
        assert spoof_data["extraction_status"] == "ready"
        assert spoof_data["in_wardrobe"] is True

        # 2. Confirm eligible V1 upper-body Polo Shirts -> MUST become True
        polo_resp = await client.post(
            f"/api/v1/garments/{garment_id}/confirm-classification",
            headers=headers,
            json={
                "name": "Pique Polo",
                "category": "upper_body",
                "subcategory": "Polo Shirts",
                "is_tryon_supported": False,
                "color": "Navy",
            },
        )
        assert polo_resp.status_code == 200
        assert polo_resp.json()["is_tryon_supported"] is True


@pytest.mark.asyncio
async def test_wardrobe_idempotency_filters_rejected_blocking_and_db_isolation(
    wardrobe_app: tuple[FastAPI, S3StorageAdapter, Settings],
) -> None:
    app, _storage, _settings = wardrobe_app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        token_a, user_a = await _register_user(client, app, "wa")
        token_b, user_b = await _register_user(client, app, "wb")
        headers_a = {"Authorization": f"Bearer {token_a}"}
        headers_b = {"Authorization": f"Bearer {token_b}"}

        # 1. Fetch 1 eligible catalog top + 1 unsupported catalog item (trousers/blazer)
        all_cat = (
            await client.get(
                "/api/v1/garments", headers=headers_a, params={"scope": "catalog", "limit": 50}
            )
        ).json()["items"]
        supported_cat = next(item for item in all_cat if item["is_tryon_supported"])
        unsupported_cat = next(item for item in all_cat if not item["is_tryon_supported"])

        # Idempotent PUT (201 then 200)
        put1 = await client.put(f"/api/v1/wardrobe/{supported_cat['id']}", headers=headers_a)
        assert put1.status_code == 201
        put2 = await client.put(f"/api/v1/wardrobe/{supported_cat['id']}", headers=headers_a)
        assert put2.status_code == 200

        # Usable unsupported catalog item is allowed in wardrobe & clearly labeled unavailable
        put_unsupp = await client.put(
            f"/api/v1/wardrobe/{unsupported_cat['id']}", headers=headers_a
        )
        assert put_unsupp.status_code == 201
        assert put_unsupp.json()["tryon_status_label"] == "Unavailable for virtual try-on"
        assert put_unsupp.json()["garment"]["is_tryon_supported"] is False

        # Wardrobe filter tryon_supported=false returns only unsupported item
        ward_unsupp = await client.get(
            "/api/v1/wardrobe",
            headers=headers_a,
            params={"tryon_supported": False},
        )
        assert ward_unsupp.status_code == 200
        assert [row["garment_id"] for row in ward_unsupp.json()["items"]] == [unsupported_cat["id"]]

        # Idempotent unpin
        assert (
            await client.delete(f"/api/v1/wardrobe/{supported_cat['id']}", headers=headers_a)
        ).status_code == 204
        assert (
            await client.delete(f"/api/v1/wardrobe/{supported_cat['id']}", headers=headers_a)
        ).status_code == 204

        # Rejected garment cannot be added to wardrobe (409 GARMENT_REJECTED), and User B sees 404
        rej_id = uuid4()
        async with app.state.session_factory() as db:
            db.add(
                Garment(
                    id=rej_id,
                    owner_user_id=user_a,
                    is_system_catalog=False,
                    name="Corrupted Photo",
                    category="upper_body",
                    subcategory="T-Shirts",
                    is_tryon_supported=False,
                    extraction_status="rejected",
                    rejection_reason="Corrupt JPEG",
                )
            )
            await db.commit()

        rej_put = await client.put(f"/api/v1/wardrobe/{rej_id}", headers=headers_a)
        assert rej_put.status_code == 409
        assert rej_put.json()["error"]["code"] == "GARMENT_REJECTED"
        assert (
            await client.put(f"/api/v1/wardrobe/{rej_id}", headers=headers_b)
        ).status_code == 404

        # DB fn_guard_cross_tenant_refs blocks User B outfit_item pointing to User A's garment
        async with app.state.session_factory() as db:
            sample_profile_id = (
                await db.execute(
                    select(PersonProfile.id).where(PersonProfile.is_sample_model.is_(True)).limit(1)
                )
            ).scalar_one()
            outfit_b_id = uuid4()
            db.add(
                Outfit(
                    id=outfit_b_id,
                    user_id=user_b,
                    person_profile_id=sample_profile_id,
                    name="User B Outfit",
                    saved_image_s3_key=f"saved/{user_b}/{outfit_b_id}/outfit.jpg",
                )
            )
            await db.flush()
            db.add(
                OutfitItem(
                    outfit_id=outfit_b_id,
                    user_id=user_b,
                    garment_id=rej_id,
                    slot="top",
                )
            )
            with pytest.raises(IntegrityError):
                await db.commit()
            await db.rollback()


@pytest.mark.asyncio
async def test_garment_extraction_injected_backend_corrupt_rejection_idempotency_and_sweep(
    wardrobe_app: tuple[FastAPI, S3StorageAdapter, Settings],
) -> None:
    app, storage, settings = wardrobe_app
    security = SecurityManager(settings)
    good_bytes = _make_textured_rgb_bytes(width=700, height=900, fmt="PNG")
    bad_bytes = b"not-a-valid-image-payload" * 80

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        token, user_id = await _register_user(client, app, "ext")
        headers = {"Authorization": f"Bearer {token}"}

        # 1. Corrupt bytes -> extraction_status='rejected', staging purged
        t_bad = (
            await client.post(
                "/api/v1/garments/upload-url",
                headers=headers,
                json={
                    "name": "Bad Upload",
                    "content_type": "image/jpeg",
                    "byte_size": len(bad_bytes),
                },
            )
        ).json()
        bad_gid = UUID(t_bad["garment_id"])
        bad_uid = t_bad["upload_id"]
        async with storage._client() as s3:  # noqa: SLF001
            await s3.put_object(
                Bucket=settings.s3_bucket_name,
                Key=staging_upload_key(user_id, bad_uid),
                Body=bad_bytes,
                ContentType="image/jpeg",
            )
        assert (
            await client.post(
                f"/api/v1/garments/{bad_gid}/confirm-upload",
                headers=headers,
                json={"upload_id": bad_uid},
            )
        ).status_code == 202
        async with app.state.session_factory() as db:
            bad_out = await process_confirmed_garment_upload(
                garment_id=bad_gid,
                upload_id=bad_uid,
                crop_bbox=None,
                db=db,
                storage=storage,
                security=security,
                settings=settings,
            )
            assert bad_out.extraction_status == "rejected"

        with pytest.raises(ObjectStorageError):
            await storage.head_object(staging_upload_key(user_id, bad_uid), owner_user_id=user_id)

        # 2. Custom GarmentExtractionPort + Taskiq worker + duplicate idempotency + recovery sweep
        class _FakeMlBackend:
            async def extract(
                self,
                *,
                rgb_image: Any,
                sanitized_original_bytes: bytes,
                crop_bbox: list[float] | None,
            ) -> ExtractedGarmentArtifacts:
                return ExtractedGarmentArtifacts(
                    isolated_clean_webp_bytes=sanitized_original_bytes,
                    segmentation_mask_png_bytes=sanitized_original_bytes,
                    thumbnail_webp_bytes=sanitized_original_bytes,
                    mask_iou_or_conf=0.94,
                    predicted_category="upper_body",
                    predicted_subcategory="Formal Shirts",
                    predicted_attrs={
                        "color": "Ice Blue",
                        "color_hex": "#D0E4F5",
                        "pattern": "Solid",
                        "sleeve_type": "full",
                        "style_type": "formal",
                        "detector": "fake-florence2",
                        "crop_applied": crop_bbox is not None,
                    },
                )

        t_good = (
            await client.post(
                "/api/v1/garments/upload-url",
                headers=headers,
                json={
                    "name": "Blue Shirt",
                    "content_type": "image/png",
                    "byte_size": len(good_bytes),
                },
            )
        ).json()
        good_gid = UUID(t_good["garment_id"])
        good_uid = t_good["upload_id"]
        async with storage._client() as s3:  # noqa: SLF001
            await s3.put_object(
                Bucket=settings.s3_bucket_name,
                Key=staging_upload_key(user_id, good_uid),
                Body=good_bytes,
                ContentType="image/png",
            )
        assert (
            await client.post(
                f"/api/v1/garments/{good_gid}/confirm-upload",
                headers=headers,
                json={"upload_id": good_uid, "crop_bbox": [0.05, 0.05, 0.95, 0.95]},
            )
        ).status_code == 202

        async with app.state.session_factory() as db:
            out1 = await process_confirmed_garment_upload(
                garment_id=good_gid,
                upload_id=good_uid,
                crop_bbox=[0.05, 0.05, 0.95, 0.95],
                db=db,
                storage=storage,
                security=security,
                settings=settings,
                extraction_backend=_FakeMlBackend(),
            )
            assert out1.extraction_status == "needs_confirmation"
            assert out1.mask_generated is True

            # Duplicate replay with same upload_id is idempotent
            out_dup = await process_confirmed_garment_upload(
                garment_id=good_gid,
                upload_id=good_uid,
                crop_bbox=[0.05, 0.05, 0.95, 0.95],
                db=db,
                storage=storage,
                security=security,
                settings=settings,
                extraction_backend=_FakeMlBackend(),
            )
            assert out_dup.idempotent_skip is True

        # Verify signed image URL prefers isolated_clean
        g_detail = (await client.get(f"/api/v1/garments/{good_gid}", headers=headers)).json()
        assert g_detail["image_url"]["role"] == "isolated_clean"
        assert len(g_detail["assets"]) == 4
        assert g_detail["predicted_attrs"]["color"] == "Ice Blue"
        assert g_detail["subcategory"] == "Formal Shirts"

        # Verify Taskiq cpu.extract_garment task executes idempotently against live worker state
        broker = build_redis_broker(queue_name=QueueNames.CPU_TASKS, settings=settings)
        await startup_worker_state(
            broker.state, settings=settings, queue_name=QueueNames.CPU_TASKS
        )
        try:
            await asyncio.sleep(0)
            result = await extract_garment_task.original_func(
                str(good_gid),
                good_uid,
                None,
                type("_Ctx", (), {"state": broker.state})(),
            )
            assert result["idempotent_skip"] is True
        finally:
            await shutdown_worker_state(broker.state, queue_name=QueueNames.CPU_TASKS)

        # Verify stale recovery sweep picks up deferred 'processing' garments
        t_sweep = (
            await client.post(
                "/api/v1/garments/upload-url",
                headers=headers,
                json={
                    "name": "Sweep Shirt",
                    "content_type": "image/jpeg",
                    "byte_size": len(good_bytes),
                },
            )
        ).json()
        sweep_gid = UUID(t_sweep["garment_id"])
        sweep_uid = t_sweep["upload_id"]
        async with storage._client() as s3:  # noqa: SLF001
            await s3.put_object(
                Bucket=settings.s3_bucket_name,
                Key=staging_upload_key(user_id, sweep_uid),
                Body=good_bytes,
                ContentType="image/jpeg",
            )
        async with app.state.session_factory() as db:
            await db.execute(
                update(Garment)
                .where(Garment.id == sweep_gid)
                .values(
                    extraction_status="processing",
                    pending_upload_id=None,
                    pending_upload_expires_at=None,
                    predicted_attrs_json={"last_confirmed_upload_id": sweep_uid},
                    updated_at=datetime.now(UTC) - timedelta(minutes=5),
                )
            )
            await db.commit()
            recovered = await recover_pending_garment_extractions(
                db=db,
                storage=storage,
                security=security,
                settings=settings,
            )
            assert recovered == 1
