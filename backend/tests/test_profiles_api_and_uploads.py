"""Live PostgreSQL 16, Redis 7 & LocalStack S3 tests for profile CRUD & upload tickets."""

from __future__ import annotations

import base64
import hashlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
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
from app.models import AuditLog, ConsentRecord, DeletionRequest, PersonProfile, User, UserIdentity
from app.modules.privacy.deletion_service import execute_deletion_purge
from app.ports.job_dispatcher import JobDispatchError, QueueNames
from app.ports.object_storage import (
    ObjectStorageError,
    profile_original_key,
    staging_upload_key,
)
from app.seeds.catalog_seed import deterministic_seed_uuid
from tests.test_auth_and_security import STRONG_PASSWORD, _make_ed25519_pems

VALID_CONSENTS = [
    {"consent_type": "portrait_storage_india", "policy_version": "v1-2026-12", "granted": True},
    {
        "consent_type": "ephemeral_inference_singapore",
        "policy_version": "v1-2026-12",
        "granted": True,
    },
    {"consent_type": "no_training_policy", "policy_version": "v1-2026-12", "granted": True},
]


@pytest.fixture
async def profiles_app() -> AsyncIterator[tuple[FastAPI, S3StorageAdapter, Settings]]:
    priv_pem, pub_pem = _make_ed25519_pems()
    bucket = f"fitmirror-prof-{uuid4().hex[:10]}"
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
                                    + list(prof_ids)
                                    + list(created_del_ids)
                                )
                            )
                        )
                        await conn.execute(
                            delete(DeletionRequest).where(DeletionRequest.user_id.in_(uids))
                        )
                        await conn.execute(delete(User).where(User.id.in_(uids)))
        finally:
            await engine.dispose()


async def _register(client: AsyncClient, app: FastAPI, email: str, name: str = "Prof User") -> dict:
    app.state._test_emails.add(email.lower())
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": STRONG_PASSWORD,
            "display_name": name,
            "is_adult_confirmed": True,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.mark.asyncio
async def test_profile_crud_consent_pagination_samples_and_tenant_isolation(
    profiles_app: tuple[FastAPI, S3StorageAdapter, Settings],
) -> None:
    app, storage, _ = profiles_app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        alice = await _register(client, app, f"alice_p_{uuid4().hex[:6]}@example.com", "Alice")
        bob = await _register(client, app, f"bob_p_{uuid4().hex[:6]}@example.com", "Bob")
        alice_h = {"Authorization": f"Bearer {alice['tokens']['access_token']}"}
        bob_h = {"Authorization": f"Bearer {bob['tokens']['access_token']}"}
        alice_id = UUID(alice["user"]["id"])

        # 1. Self-portrait attestation & itemized consent gates
        bad_attest = await client.post(
            "/api/v1/profiles",
            headers=alice_h,
            json={
                "name": "Partner Photo",
                "framing_type": "upper_body",
                "is_self_portrait_attested": False,
                "consents": VALID_CONSENTS,
            },
        )
        assert bad_attest.status_code == 422
        assert bad_attest.json()["error"]["code"] == "CONSENT_OR_SELF_ATTESTATION_REQUIRED"

        missing_consent = await client.post(
            "/api/v1/profiles",
            headers=alice_h,
            json={
                "name": "Missing Training Notice",
                "framing_type": "upper_body",
                "is_self_portrait_attested": True,
                "consents": VALID_CONSENTS[:2],
            },
        )
        assert missing_consent.status_code == 422
        assert missing_consent.json()["error"]["code"] == "CONSENT_OR_SELF_ATTESTATION_REQUIRED"

        # 2. Create 3 user profiles (2 upper_body, 1 full_body)
        created_ids: list[str] = []
        for pname, framing in (
            ("Studio Upper 1", "upper_body"),
            ("Studio Full 1", "full_body"),
            ("Studio Upper 2", "upper_body"),
        ):
            r = await client.post(
                "/api/v1/profiles",
                headers=alice_h,
                json={
                    "name": pname,
                    "framing_type": framing,
                    "is_self_portrait_attested": True,
                    "consents": VALID_CONSENTS,
                },
            )
            assert r.status_code == 201, r.text
            assert r.json()["validation_status"] == "pending_upload"
            created_ids.append(r.json()["id"])

        # Verify itemized consents persisted in PostgreSQL
        async with app.state.session_factory() as s:
            consent_types = (
                await s.scalars(
                    select(ConsentRecord.consent_type).where(ConsentRecord.user_id == alice_id)
                )
            ).all()
            assert {
                "portrait_storage_india",
                "ephemeral_inference_singapore",
                "no_training_policy",
            }.issubset(set(consent_types))

        # 3. Cursor pagination & framing/sample filters
        page1 = await client.get(
            "/api/v1/profiles?limit=2&include_samples=false",
            headers=alice_h,
        )
        assert page1.status_code == 200
        b1 = page1.json()
        assert len(b1["items"]) == 2
        assert b1["page"]["has_more"] is True
        assert b1["page"]["next_cursor"] is not None

        page2 = await client.get(
            f"/api/v1/profiles?limit=2&include_samples=false&cursor={b1['page']['next_cursor']}",
            headers=alice_h,
        )
        assert page2.status_code == 200
        b2 = page2.json()
        assert len(b2["items"]) == 1
        assert b2["page"]["has_more"] is False
        assert {i["id"] for i in b1["items"] + b2["items"]} == set(created_ids)

        full_only = await client.get(
            "/api/v1/profiles?framing_type=full_body&include_samples=true",
            headers=alice_h,
        )
        assert full_only.status_code == 200
        assert all(item["framing_type"] == "full_body" for item in full_only.json()["items"])
        assert any(item["is_sample_model"] is True for item in full_only.json()["items"])

        # 4. Sample model read-only protections (403)
        elena_id = deterministic_seed_uuid("p-elena")
        assert (await client.get(f"/api/v1/profiles/{elena_id}", headers=bob_h)).status_code == 200
        patch_sample = await client.patch(
            f"/api/v1/profiles/{elena_id}",
            headers=bob_h,
            json={"name": "Hijacked Elena"},
        )
        assert patch_sample.status_code == 403
        assert patch_sample.json()["error"]["code"] == "SAMPLE_MODEL_READ_ONLY"
        del_sample = await client.delete(f"/api/v1/profiles/{elena_id}", headers=bob_h)
        assert del_sample.status_code == 403

        # 5. Cross-tenant isolation: Bob cannot read, rename, delete, or upload Alice's profile
        target_pid = created_ids[0]
        assert (
            await client.get(f"/api/v1/profiles/{target_pid}", headers=bob_h)
        ).status_code == 404
        assert (
            await client.patch(
                f"/api/v1/profiles/{target_pid}",
                headers=bob_h,
                json={"name": "Bob Peek"},
            )
        ).status_code == 404
        assert (
            await client.delete(f"/api/v1/profiles/{target_pid}", headers=bob_h)
        ).status_code == 404
        assert (
            await client.post(
                f"/api/v1/profiles/{target_pid}/photo/upload-url",
                headers=bob_h,
                json={"content_type": "image/webp", "byte_size": 2048},
            )
        ).status_code == 404
        assert (
            await client.get(f"/api/v1/profiles/{target_pid}/validation-status", headers=bob_h)
        ).status_code == 404

        # 6. Owner GET with populated S3 key returns 5-min signed URL; PATCH renames; DELETE purges
        orig_key = profile_original_key(alice_id, UUID(target_pid))
        await storage.put_object_bytes(
            orig_key, b"sanitized-webp", content_type="image/webp", owner_user_id=alice_id
        )
        async with app.state.session_factory() as s:
            await s.execute(
                update(PersonProfile)
                .where(PersonProfile.id == UUID(target_pid))
                .values(original_s3_key=orig_key, validation_status="ready")
            )
            await s.commit()

        got = await client.get(f"/api/v1/profiles/{target_pid}", headers=alice_h)
        assert got.status_code == 200
        assert got.json()["preview_url"] is not None
        assert "X-Amz-Signature" in got.json()["preview_url"]["url"]

        renamed = await client.patch(
            f"/api/v1/profiles/{target_pid}",
            headers=alice_h,
            json={"name": "Renamed Studio 1"},
        )
        assert renamed.status_code == 200
        assert renamed.json()["name"] == "Renamed Studio 1"

        del_prof = await client.delete(f"/api/v1/profiles/{target_pid}", headers=alice_h)
        assert del_prof.status_code == 202
        del_id = UUID(del_prof.json()["deletion_request_id"])
        app.state._test_del_ids.add(del_id)

        # Immediately invisible after T=0 deletion
        assert (
            await client.get(f"/api/v1/profiles/{target_pid}", headers=alice_h)
        ).status_code == 404

        async with app.state.session_factory() as s:
            purge_res = await execute_deletion_purge(
                deletion_request_id=del_id, db=s, storage=storage
            )
            assert purge_res.status == "completed"
        with pytest.raises(ObjectStorageError) as exc_info:
            await storage.head_object(orig_key)
        assert exc_info.value.code == "OBJECT_NOT_FOUND"


@pytest.mark.asyncio
async def test_upload_ticket_confirm_checksum_expiry_duplicate_and_dispatch_fallback(
    profiles_app: tuple[FastAPI, S3StorageAdapter, Settings],
) -> None:
    app, storage, _ = profiles_app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        alice = await _register(client, app, f"up_{uuid4().hex[:6]}@example.com", "Upload User")
        alice_h = {"Authorization": f"Bearer {alice['tokens']['access_token']}"}
        alice_id = UUID(alice["user"]["id"])

        prof_resp = await client.post(
            "/api/v1/profiles",
            headers=alice_h,
            json={
                "name": "Upload Target",
                "framing_type": "upper_body",
                "is_self_portrait_attested": True,
                "consents": VALID_CONSENTS,
            },
        )
        assert prof_resp.status_code == 201
        profile_id = UUID(prof_resp.json()["id"])

        # 1. MIME and byte_size boundaries rejected cleanly
        bad_mime = await client.post(
            f"/api/v1/profiles/{profile_id}/photo/upload-url",
            headers=alice_h,
            json={"content_type": "image/gif", "byte_size": 4096},
        )
        assert bad_mime.status_code == 422

        too_small = await client.post(
            f"/api/v1/profiles/{profile_id}/photo/upload-url",
            headers=alice_h,
            json={"content_type": "image/png", "byte_size": 1023},
        )
        assert too_small.status_code == 422

        too_big = await client.post(
            f"/api/v1/profiles/{profile_id}/photo/upload-url",
            headers=alice_h,
            json={"content_type": "image/png", "byte_size": 15_728_641},
        )
        assert too_big.status_code == 422

        # 2. Confirm before upload -> 409 STAGING_OBJECT_NOT_FOUND
        valid_bytes = b"\x89PNG\r\n\x1a\n" + (b"\x00" * 2048)
        sha_b64 = base64.b64encode(hashlib.sha256(valid_bytes).digest()).decode("ascii")

        ticket1 = (
            await client.post(
                f"/api/v1/profiles/{profile_id}/photo/upload-url",
                headers=alice_h,
                json={
                    "content_type": "image/png",
                    "byte_size": len(valid_bytes),
                    "sha256_base64": sha_b64,
                },
            )
        ).json()

        missing_obj = await client.post(
            f"/api/v1/profiles/{profile_id}/photo/confirm",
            headers=alice_h,
            json={"upload_id": ticket1["upload_id"]},
        )
        assert missing_obj.status_code == 409
        assert missing_obj.json()["error"]["code"] == "STAGING_OBJECT_NOT_FOUND"

        # 3. Checksum mismatch rejected when staging object differs from pending_upload_sha256
        wrong_bytes = b"\x89PNG\r\n\x1a\n" + (b"\xff" * 2048)
        st_key1 = staging_upload_key(alice_id, UUID(ticket1["upload_id"]))
        await storage.put_object_bytes(
            st_key1, wrong_bytes, content_type="image/png", owner_user_id=alice_id
        )
        bad_checksum = await client.post(
            f"/api/v1/profiles/{profile_id}/photo/confirm",
            headers=alice_h,
            json={"upload_id": ticket1["upload_id"]},
        )
        assert bad_checksum.status_code == 409
        assert bad_checksum.json()["error"]["code"] == "UPLOAD_CHECKSUM_MISMATCH"

        # 4. Expired ticket rejected
        async with app.state.session_factory() as s:
            await s.execute(
                update(PersonProfile)
                .where(PersonProfile.id == profile_id)
                .values(pending_upload_expires_at=datetime.now(UTC) - timedelta(seconds=10))
            )
            await s.commit()
        expired_confirm = await client.post(
            f"/api/v1/profiles/{profile_id}/photo/confirm",
            headers=alice_h,
            json={"upload_id": ticket1["upload_id"]},
        )
        assert expired_confirm.status_code == 409
        assert expired_confirm.json()["error"]["code"] == "UPLOAD_TICKET_MISMATCH_OR_EXPIRED"

        # 5. Fresh presigned PUT -> HeadObject + SHA-256 confirm -> Taskiq + duplicate block
        ticket2 = (
            await client.post(
                f"/api/v1/profiles/{profile_id}/photo/upload-url",
                headers=alice_h,
                json={
                    "content_type": "image/png",
                    "byte_size": len(valid_bytes),
                    "sha256_base64": sha_b64,
                },
            )
        ).json()
        async with httpx.AsyncClient() as http_client:
            put_res = await http_client.put(
                ticket2["upload_url"],
                content=valid_bytes,
                headers=ticket2["required_headers"],
            )
            assert put_res.status_code in (200, 201)

        confirm_ok = await client.post(
            f"/api/v1/profiles/{profile_id}/photo/confirm",
            headers=alice_h,
            json={"upload_id": ticket2["upload_id"]},
        )
        assert confirm_ok.status_code == 202
        assert confirm_ok.json()["validation_status"] == "validating"
        assert await app.state.redis_client.llen(QueueNames.CPU_TASKS) == 1

        # Duplicate confirm rejected
        dup_confirm = await client.post(
            f"/api/v1/profiles/{profile_id}/photo/confirm",
            headers=alice_h,
            json={"upload_id": ticket2["upload_id"]},
        )
        assert dup_confirm.status_code == 409
        assert dup_confirm.json()["error"]["code"] == "UPLOAD_TICKET_MISMATCH_OR_EXPIRED"

        # Validation status polling returns validating
        status_resp = await client.get(
            f"/api/v1/profiles/{profile_id}/validation-status",
            headers=alice_h,
        )
        assert status_resp.status_code == 200
        assert status_resp.json()["validation_status"] == "validating"

        # Queue dispatch failure on confirm still commits safely without 500
        ticket3 = (
            await client.post(
                f"/api/v1/profiles/{profile_id}/photo/upload-url",
                headers=alice_h,
                json={"content_type": "image/png", "byte_size": len(valid_bytes)},
            )
        ).json()
        await storage.put_object_bytes(
            staging_upload_key(alice_id, UUID(ticket3["upload_id"])),
            valid_bytes,
            content_type="image/png",
            owner_user_id=alice_id,
        )

        class _BrokenDispatcher:
            async def enqueue_person_validation(self, pid: UUID, uid: str) -> str:
                raise JobDispatchError("Simulated broker outage")

        app.state.job_dispatcher = _BrokenDispatcher()
        fallback_confirm = await client.post(
            f"/api/v1/profiles/{profile_id}/photo/confirm",
            headers=alice_h,
            json={"upload_id": ticket3["upload_id"]},
        )
        assert fallback_confirm.status_code == 202
        assert fallback_confirm.json()["validation_status"] == "validating"
