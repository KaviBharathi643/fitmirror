"""Live PG16, Redis 7 & LocalStack S3 integration tests for Garments API & SSRF URL import."""

from __future__ import annotations

import base64
import hashlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select, update

from app.adapters.s3_storage import S3StorageAdapter
from app.core.config import Settings
from app.core.database import build_async_engine
from app.core.redis import build_redis_client
from app.main import create_app
from app.models import (
    AuditLog,
    DeletionRequest,
    Garment,
    GarmentAsset,
    User,
    UserIdentity,
    WardrobeItem,
)
from app.modules.privacy.deletion_service import execute_deletion_purge
from app.ports.job_dispatcher import QueueNames
from app.ports.object_storage import ObjectStorageError, garment_asset_key, staging_upload_key
from tests.test_auth_and_security import STRONG_PASSWORD, _make_ed25519_pems
from tests.test_sanitization_validation_and_repr import _make_textured_rgb_bytes


@pytest.fixture
async def garments_app() -> AsyncIterator[tuple[FastAPI, S3StorageAdapter, Settings]]:
    priv_pem, pub_pem = _make_ed25519_pems()
    bucket = f"fitmirror-garm-{uuid4().hex[:10]}"
    settings = Settings(
        jwt_private_key_pem=priv_pem,
        jwt_public_key_pem=pub_pem,
        s3_bucket_name=bucket,
        register_rate_limit_requests=50,
        url_import_rate_limit_requests=15,
        url_import_rate_limit_window_seconds=60,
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
                        garm_ids = (
                            (
                                await conn.execute(
                                    select(Garment.id).where(Garment.owner_user_id.in_(uids))
                                )
                            )
                            .scalars()
                            .all()
                        )
                        await conn.execute(
                            delete(AuditLog).where(
                                AuditLog.resource_id.in_(
                                    list(uids)
                                    + list(del_ids)
                                    + list(garm_ids)
                                    + list(created_del_ids)
                                )
                            )
                        )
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
                        await conn.execute(delete(User).where(User.id.in_(uids)))
                if created_del_ids:
                    await conn.execute(
                        delete(DeletionRequest).where(DeletionRequest.id.in_(list(created_del_ids)))
                    )
        finally:
            await engine.dispose()


async def _register_user(client: AsyncClient, app: FastAPI, tag: str) -> tuple[str, UUID]:
    email = f"garment-{tag}-{uuid4().hex[:8]}@example.com"
    app.state._test_emails.add(email)
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": STRONG_PASSWORD,
            "display_name": f"Tester {tag}",
            "is_adult_confirmed": True,
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    return body["tokens"]["access_token"], UUID(body["user"]["id"])


@pytest.mark.asyncio
async def test_catalog_filters_search_sorting_and_cursor_pagination(
    garments_app: tuple[FastAPI, S3StorageAdapter, Settings],
) -> None:
    app, _storage, _settings = garments_app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        token, _uid = await _register_user(client, app, "cat")
        headers = {"Authorization": f"Bearer {token}"}

        # 31 system catalog items, paginated with limit=10
        seen_ids: list[str] = []
        cursor: str | None = None
        while True:
            params: dict[str, Any] = {"scope": "catalog", "limit": 10, "sort": "name_asc"}
            if cursor is not None:
                params["cursor"] = cursor
            page_resp = await client.get("/api/v1/garments", headers=headers, params=params)
            assert page_resp.status_code == 200
            payload = page_resp.json()
            seen_ids.extend(item["id"] for item in payload["items"])
            if not payload["page"]["has_more"]:
                break
            cursor = payload["page"]["next_cursor"]

        assert len(seen_ids) == 31
        assert len(set(seen_ids)) == 31

        # Verify V1-eligible filter returns 14 catalog items
        elig_resp = await client.get(
            "/api/v1/garments",
            headers=headers,
            params={"scope": "catalog", "tryon_supported": True, "limit": 50},
        )
        assert elig_resp.status_code == 200
        assert len(elig_resp.json()["items"]) == 14

        # Verify search + price_asc sorting
        shirt_resp = await client.get(
            "/api/v1/garments",
            headers=headers,
            params={"scope": "catalog", "q": "Shirt", "sort": "price_asc", "limit": 50},
        )
        assert shirt_resp.status_code == 200
        prices = [
            float(item["price_inr"])
            for item in shirt_resp.json()["items"]
            if item["price_inr"] is not None
        ]
        assert len(prices) >= 2
        assert prices == sorted(prices)


@pytest.mark.asyncio
async def test_garment_upload_ticket_checksum_expiry_crop_bbox_and_confirm(
    garments_app: tuple[FastAPI, S3StorageAdapter, Settings],
) -> None:
    app, storage, settings = garments_app
    img_bytes = _make_textured_rgb_bytes(width=640, height=840, fmt="JPEG")
    sha_b64 = base64.b64encode(hashlib.sha256(img_bytes).digest()).decode("ascii")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        token, user_id = await _register_user(client, app, "up")
        other_token, _other_uid = await _register_user(client, app, "up2")
        headers = {"Authorization": f"Bearer {token}"}
        other_headers = {"Authorization": f"Bearer {other_token}"}

        # 1. Request upload ticket + create draft garment
        ticket_resp = await client.post(
            "/api/v1/garments/upload-url",
            headers=headers,
            json={
                "name": "Indigo Oxford Shirt",
                "category": "upper_body",
                "subcategory": "Casual Shirts",
                "content_type": "image/jpeg",
                "byte_size": len(img_bytes),
                "sha256_base64": sha_b64,
            },
        )
        assert ticket_resp.status_code == 200, ticket_resp.text
        ticket = ticket_resp.json()
        garment_id = ticket["garment_id"]
        upload_id = ticket["upload_id"]

        # 2. Confirm before S3 upload -> 409 STAGING_OBJECT_NOT_FOUND
        missing_confirm = await client.post(
            f"/api/v1/garments/{garment_id}/confirm-upload",
            headers=headers,
            json={"upload_id": upload_id},
        )
        assert missing_confirm.status_code == 409
        assert missing_confirm.json()["error"]["code"] == "STAGING_OBJECT_NOT_FOUND"

        # 3. Put mismatched bytes -> 409 UPLOAD_CHECKSUM_MISMATCH
        wrong_bytes = _make_textured_rgb_bytes(width=640, height=840, brightness=110)
        staging_key = staging_upload_key(user_id, upload_id)
        async with storage._client() as s3:  # noqa: SLF001
            await s3.put_object(
                Bucket=settings.s3_bucket_name,
                Key=staging_key,
                Body=wrong_bytes,
                ContentType="image/jpeg",
            )
        mismatch_resp = await client.post(
            f"/api/v1/garments/{garment_id}/confirm-upload",
            headers=headers,
            json={"upload_id": upload_id},
        )
        assert mismatch_resp.status_code == 409
        assert mismatch_resp.json()["error"]["code"] == "UPLOAD_CHECKSUM_MISMATCH"

        # 4. Real presigned PUT with exact checksum & Content-Length -> LocalStack S3
        async with httpx.AsyncClient(timeout=15.0) as s3_http:
            put_res = await s3_http.put(
                ticket["upload_url"],
                content=img_bytes,
                headers=ticket["required_headers"],
            )
            assert put_res.status_code in (200, 204), put_res.text

        # 5. Cross-tenant confirmation attempt -> 404
        cross_resp = await client.post(
            f"/api/v1/garments/{garment_id}/confirm-upload",
            headers=other_headers,
            json={"upload_id": upload_id},
        )
        assert cross_resp.status_code == 404

        # 6. Invalid crop_bbox -> 422
        bad_crop = await client.post(
            f"/api/v1/garments/{garment_id}/confirm-upload",
            headers=headers,
            json={"upload_id": upload_id, "crop_bbox": [0.8, 0.2, 0.4, 0.9]},
        )
        assert bad_crop.status_code == 422

        # 7. Confirm cleanly with valid normalized crop_bbox -> 202 processing & Taskiq dispatch
        confirm_resp = await client.post(
            f"/api/v1/garments/{garment_id}/confirm-upload",
            headers=headers,
            json={"upload_id": upload_id, "crop_bbox": [0.1, 0.1, 0.9, 0.9]},
        )
        assert confirm_resp.status_code == 202, confirm_resp.text
        assert confirm_resp.json()["extraction_status"] == "processing"

        # Replay confirm -> 409 ticket already consumed
        replay_resp = await client.post(
            f"/api/v1/garments/{garment_id}/confirm-upload",
            headers=headers,
            json={"upload_id": upload_id},
        )
        assert replay_resp.status_code == 409
        assert replay_resp.json()["error"]["code"] == "UPLOAD_TICKET_MISMATCH_OR_EXPIRED"

        assert await app.state.job_dispatcher.get_queue_depth(QueueNames.CPU_TASKS) >= 1

        # Verify expired ticket check via direct DB timestamp update
        ticket2 = (
            await client.post(
                "/api/v1/garments/upload-url",
                headers=headers,
                json={
                    "draft_garment_id": garment_id,
                    "content_type": "image/jpeg",
                    "byte_size": len(img_bytes),
                },
            )
        ).json()
        async with app.state.session_factory() as db:
            await db.execute(
                update(Garment)
                .where(Garment.id == UUID(garment_id))
                .values(pending_upload_expires_at=datetime.now(UTC) - timedelta(minutes=1))
            )
            await db.commit()
        exp_resp = await client.post(
            f"/api/v1/garments/{garment_id}/confirm-upload",
            headers=headers,
            json={"upload_id": ticket2["upload_id"]},
        )
        assert exp_resp.status_code == 409


@pytest.mark.asyncio
async def test_ssrf_url_import_protections_redirects_and_manual_fallback(
    garments_app: tuple[FastAPI, S3StorageAdapter, Settings],
) -> None:
    app, _storage, _settings = garments_app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        token, _uid = await _register_user(client, app, "ssrf")
        headers = {"Authorization": f"Bearer {token}"}

        # 1. Syntax & protocol SSRF blocks (no outbound network calls even needed)
        for bad_url in [
            "http://www.myntra.com/shirt/123",
            "https://127.0.0.1/admin",
            "https://169.254.169.254/latest/meta-data/",
            "https://[::1]/internal",
            "https://user:pass@www.amazon.in/dp/B001",
            "https://localhost:8443/product",
            "https://www.amazon.in:8080/dp/B001",
        ]:
            resp = await client.post(
                "/api/v1/garments/import-url",
                headers=headers,
                json={"url": bad_url},
            )
            assert resp.status_code == 422, f"Expected 422 for {bad_url}, got {resp.status_code}"
            assert resp.json()["error"]["code"] == "INVALID_OR_DISALLOWED_URL"

        # Clear import rate limit buckets cleanly before DNS/redirect scenarios
        r_flush = build_redis_client(app.state.settings)
        await r_flush.flushdb()
        await r_flush.aclose()

        # 2. DNS resolutions to private/CG-NAT/IMDS/IPv6 ULA must fail cleanly (422)
        for private_ip in [
            "127.0.0.1",
            "10.0.0.4",
            "172.16.2.9",
            "192.168.1.10",
            "100.64.1.2",
            "169.254.169.254",
            "fd00::1",
        ]:

            async def _private_dns(_host: str, ip: str = private_ip) -> list[str]:
                return [ip]

            app.state.url_import_dns_resolver = _private_dns
            resp = await client.post(
                "/api/v1/garments/import-url",
                headers=headers,
                json={"url": "https://www.flipkart.com/shirt/p/itm123"},
            )
            assert resp.status_code == 422, f"Expected 422 for IP {private_ip}"
            assert resp.json()["error"]["code"] == "INVALID_OR_DISALLOWED_URL"
            r_loop = build_redis_client(app.state.settings)
            await r_loop.flushdb()
            await r_loop.aclose()

        # 3. Redirect hop pointing to private network -> SSRF trap must block!
        async def _rebinding_dns(host: str) -> list[str]:
            if host == "www.amazon.in":
                return ["93.184.216.34"]
            return ["10.1.2.3"]

        def _redirect_client_factory(
            *, hostname: str, pinned_ip: str, timeout: httpx.Timeout
        ) -> httpx.AsyncClient:
            assert pinned_ip == "93.184.216.34"

            def _handler(_request: httpx.Request) -> httpx.Response:
                return httpx.Response(
                    302,
                    headers={"location": "https://internal.vpc.local/secret"},
                )

            return httpx.AsyncClient(
                transport=httpx.MockTransport(_handler),
                timeout=timeout,
                follow_redirects=False,
            )

        app.state.url_import_dns_resolver = _rebinding_dns
        app.state.url_import_client_factory = _redirect_client_factory
        redir_resp = await client.post(
            "/api/v1/garments/import-url",
            headers=headers,
            json={"url": "https://www.amazon.in/dp/B09TEST"},
        )
        assert redir_resp.status_code == 422
        assert redir_resp.json()["error"]["code"] == "INVALID_OR_DISALLOWED_URL"

        # 4. Safe public Myntra URL with >1 MB / HTTP 403 block -> graceful manual_upload_required
        async def _public_dns(_host: str) -> list[str]:
            return ["93.184.216.34"]

        def _public_client_factory(
            *, hostname: str, pinned_ip: str, timeout: httpx.Timeout
        ) -> httpx.AsyncClient:
            def _handler(request: httpx.Request) -> httpx.Response:
                host_hdr = request.headers.get("host", hostname)
                if "myntra.com" in host_hdr:
                    html_body = (
                        b'<html><head><meta property="og:title" content="Classic Linen Shirt">'
                        b"</head></html>"
                    )
                    return httpx.Response(
                        200,
                        headers={"content-type": "text/html; charset=utf-8"},
                        content=html_body,
                    )
                if "flipkart.com" in host_hdr:
                    return httpx.Response(
                        403,
                        headers={"content-type": "text/html"},
                        content=b"Forbidden",
                    )
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html"},
                    content=b"x" * (1_048_576 + 10),
                )

            return httpx.AsyncClient(
                transport=httpx.MockTransport(_handler),
                timeout=timeout,
                follow_redirects=False,
            )

        app.state.url_import_dns_resolver = _public_dns
        app.state.url_import_client_factory = _public_client_factory

        myntra_resp = await client.post(
            "/api/v1/garments/import-url",
            headers=headers,
            json={"url": "https://www.myntra.com/shirts/roadster/12345/buy"},
        )
        assert myntra_resp.status_code == 200, myntra_resp.text
        m_data = myntra_resp.json()
        assert m_data["status"] == "manual_upload_required"
        assert m_data["platform"] == "Myntra"
        assert m_data["suggested_name"] == "Classic Linen Shirt"

        flipkart_resp = await client.post(
            "/api/v1/garments/import-url",
            headers=headers,
            json={"url": "https://www.flipkart.com/polo/p/itm999"},
        )
        assert flipkart_resp.status_code == 200
        f_data = flipkart_resp.json()
        assert f_data["status"] == "manual_upload_required"
        assert f_data["platform"] == "Flipkart"

        oversized_resp = await client.post(
            "/api/v1/garments/import-url",
            headers=headers,
            json={"url": "https://shop.example.org/huge-page"},
        )
        assert oversized_resp.status_code == 200
        assert oversized_resp.json()["status"] == "manual_upload_required"
        assert oversized_resp.json()["platform"] == "Other"

        # Clear import rate limit buckets cleanly before rate-limit exhaustion test
        r_rl = build_redis_client(app.state.settings)
        await r_rl.flushdb()
        await r_rl.aclose()

        # 5. Rate limit enforcement on /garments/import-url (configured to 15 per 60s in fixture)
        for _ in range(15):
            ok_more = await client.post(
                "/api/v1/garments/import-url",
                headers=headers,
                json={"url": "https://www.myntra.com/shirts/1"},
            )
            assert ok_more.status_code == 200
        limited = await client.post(
            "/api/v1/garments/import-url",
            headers=headers,
            json={"url": "https://www.myntra.com/shirts/2"},
        )
        assert limited.status_code == 429
        assert "Retry-After" in limited.headers


@pytest.mark.asyncio
async def test_garment_patch_catalog_protection_and_t0_deletion_purge(
    garments_app: tuple[FastAPI, S3StorageAdapter, Settings],
) -> None:
    app, storage, settings = garments_app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        token, user_id = await _register_user(client, app, "del")
        other_token, _other_uid = await _register_user(client, app, "del2")
        headers = {"Authorization": f"Bearer {token}"}
        other_headers = {"Authorization": f"Bearer {other_token}"}

        # 1. System catalog protection -> 403 SYSTEM_CATALOG_READ_ONLY
        catalog_item = (
            await client.get(
                "/api/v1/garments", headers=headers, params={"scope": "catalog", "limit": 1}
            )
        ).json()["items"][0]
        cat_id = catalog_item["id"]
        assert (
            await client.patch(f"/api/v1/garments/{cat_id}", headers=headers, json={"name": "Hack"})
        ).status_code == 403
        assert (
            await client.delete(f"/api/v1/garments/{cat_id}", headers=headers)
        ).status_code == 403

        # 2. Create user garment + S3 asset
        img_bytes = _make_textured_rgb_bytes(width=512, height=512)
        ticket = (
            await client.post(
                "/api/v1/garments/upload-url",
                headers=headers,
                json={
                    "name": "Olive Overshirt",
                    "content_type": "image/jpeg",
                    "byte_size": len(img_bytes),
                },
            )
        ).json()
        garment_id = UUID(ticket["garment_id"])
        asset_key = garment_asset_key(user_id, garment_id, "sanitized_original.jpg")

        async with storage._client() as s3:  # noqa: SLF001
            await s3.put_object(
                Bucket=settings.s3_bucket_name,
                Key=asset_key,
                Body=img_bytes,
                ContentType="image/jpeg",
            )
        async with app.state.session_factory() as db:
            db.add(
                GarmentAsset(
                    garment_id=garment_id,
                    asset_role="sanitized_original",
                    s3_key=asset_key,
                    mime_type="image/jpeg",
                    width_px=512,
                    height_px=512,
                )
            )
            await db.execute(
                update(Garment)
                .where(Garment.id == garment_id)
                .values(extraction_status="needs_confirmation")
            )
            await db.commit()

        # Cross-tenant PATCH / DELETE -> 404
        assert (
            await client.patch(
                f"/api/v1/garments/{garment_id}", headers=other_headers, json={"name": "Steal"}
            )
        ).status_code == 404
        assert (
            await client.delete(f"/api/v1/garments/{garment_id}", headers=other_headers)
        ).status_code == 404

        # Owner PATCH updates name & bumps garment_version
        patch_resp = await client.patch(
            f"/api/v1/garments/{garment_id}",
            headers=headers,
            json={"name": "Olive Linen Overshirt", "color": "Olive", "color_hex": "#556B2F"},
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["name"] == "Olive Linen Overshirt"
        assert patch_resp.json()["garment_version"] == 2

        # Owner DELETE -> 202 + T=0 access revocation + 72h purge execution
        del_resp = await client.delete(f"/api/v1/garments/{garment_id}", headers=headers)
        assert del_resp.status_code == 202
        del_id = UUID(del_resp.json()["deletion_request_id"])
        app.state._test_del_ids.add(del_id)

        assert (
            await client.get(f"/api/v1/garments/{garment_id}", headers=headers)
        ).status_code == 404

        async with app.state.session_factory() as db:
            purge = await execute_deletion_purge(
                deletion_request_id=del_id,
                db=db,
                storage=storage,
            )
            assert purge.status == "completed"
            assert purge.deleted_s3_count >= 1
            remaining_row = (
                await db.execute(select(Garment).where(Garment.id == garment_id))
            ).scalar_one_or_none()
            assert remaining_row is None

        with pytest.raises(ObjectStorageError):
            await storage.head_object(asset_key, owner_user_id=user_id)
