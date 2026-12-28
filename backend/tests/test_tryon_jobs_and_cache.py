"""Live PG16, Redis 7 & LocalStack S3 tests for Try-On jobs, cache, workers & safety."""

from __future__ import annotations

import asyncio
import base64
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit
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
from app.core.security import SecurityManager
from app.main import create_app
from app.models import (
    AuditLog,
    Garment,
    GarmentAsset,
    GenerationCache,
    PersonProfile,
    PersonRepresentation,
    TryOnJob,
    TryOnResult,
    User,
    UserIdentity,
)
from app.modules.tryon.providers import VertexAITryOnProvider
from app.modules.tryon.safety_provenance import DefaultOutputModerationBackend
from app.modules.tryon.worker_pipeline import execute_tryon_job
from app.ports.job_dispatcher import QueueNames
from app.ports.object_storage import (
    ObjectStorageError,
    garment_asset_key,
    profile_repr_key,
)
from app.ports.tryon_provider import (
    ModerationOutcome,
    ProviderTransientError,
    ProviderUnconfiguredError,
    TryOnGenerationRequest,
    TryOnGenerationResponse,
)
from app.workers.broker import build_redis_broker, shutdown_worker_state, startup_worker_state
from app.workers.cpu_tasks import run_tryon_job_task
from tests.test_auth_and_security import STRONG_PASSWORD, _make_ed25519_pems
from tests.test_sanitization_validation_and_repr import _make_textured_rgb_bytes


@pytest.fixture
async def tryon_app() -> AsyncIterator[tuple[FastAPI, S3StorageAdapter, Settings]]:
    priv_pem, pub_pem = _make_ed25519_pems()
    bucket = f"fitmirror-tryon-{uuid4().hex[:10]}"
    settings = Settings(
        jwt_private_key_pem=priv_pem,
        jwt_public_key_pem=pub_pem,
        s3_bucket_name=bucket,
        register_rate_limit_requests=50,
        tryon_queue_backpressure_threshold=50,
        tryon_job_timeout_seconds=5.0,
        tryon_transient_max_retries=1,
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
                        await conn.execute(
                            select(UserIdentity.user_id).where(
                                UserIdentity.identifier.in_(list(created_emails))
                            )
                        )
                    ).scalars().all()
                    if uids:
                        job_ids = (
                            await conn.execute(
                                select(TryOnJob.id).where(TryOnJob.user_id.in_(uids))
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
                                    list(uids) + list(job_ids) + list(garm_ids) + list(prof_ids)
                                )
                            )
                        )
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
                        await conn.execute(delete(Garment).where(Garment.owner_user_id.in_(uids)))
                        await conn.execute(
                            delete(PersonProfile).where(PersonProfile.user_id.in_(uids))
                        )
                        await conn.execute(delete(User).where(User.id.in_(uids)))
        finally:
            await engine.dispose()


async def _register_user(client: AsyncClient, app: FastAPI, tag: str) -> tuple[str, UUID]:
    email = f"tryon-{tag}-{uuid4().hex[:8]}@example.com"
    app.state._test_emails.add(email)
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": STRONG_PASSWORD,
            "display_name": f"TryOn {tag}",
            "is_adult_confirmed": True,
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    return body["tokens"]["access_token"], UUID(body["user"]["id"])


async def _seed_ready_inputs(
    app: FastAPI,
    storage: S3StorageAdapter,
    *,
    user_id: UUID,
    person_seed_brightness: int = 135,
    garment_seed_brightness: int = 190,
) -> tuple[UUID, UUID, UUID, bytes]:
    """Create ready PersonProfile+PersonRepresentation and ready supported Garment in PG+S3."""
    profile_id = uuid4()
    repr_id = uuid4()
    garment_id = uuid4()

    person_bytes = _make_textured_rgb_bytes(
        width=768, height=1024, fmt="WEBP", brightness=person_seed_brightness
    )
    garment_bytes = _make_textured_rgb_bytes(
        width=600, height=800, fmt="WEBP", brightness=garment_seed_brightness
    )

    p_key = profile_repr_key(user_id, profile_id, 1, "canonical.webp")
    kp_key = profile_repr_key(user_id, profile_id, 1, "keypoints.json")
    sil_key = profile_repr_key(user_id, profile_id, 1, "silhouette.png")
    g_key = garment_asset_key(user_id, garment_id, "isolated_clean.webp")

    await storage.put_object_bytes(
        p_key, person_bytes, content_type="image/webp", owner_user_id=user_id
    )
    await storage.put_object_bytes(
        g_key, garment_bytes, content_type="image/webp", owner_user_id=user_id
    )

    async with app.state.session_factory() as db:
        db.add(
            PersonProfile(
                id=profile_id,
                user_id=user_id,
                is_sample_model=False,
                name="Primary Studio Selfie",
                framing_type="upper_body",
                is_self_portrait_attested=True,
                validation_status="ready",
            )
        )
        await db.flush()
        db.add(
            PersonRepresentation(
                id=repr_id,
                person_profile_id=profile_id,
                repr_version=1,
                status="ready",
                canonical_s3_key=p_key,
                pose_keypoints_s3_key=kp_key,
                silhouette_mask_s3_key=sil_key,
                torso_bbox_json={"x": 0.2, "y": 0.2, "w": 0.6, "h": 0.6},
                is_active=True,
            )
        )
        db.add(
            Garment(
                id=garment_id,
                owner_user_id=user_id,
                is_system_catalog=False,
                name="Cotton Oxford Shirt",
                category="upper_body",
                subcategory="Casual Shirts",
                is_tryon_supported=True,
                extraction_status="ready",
                garment_version=1,
                user_confirmed_at=datetime.now(UTC),
            )
        )
        await db.flush()
        db.add(
            GarmentAsset(
                garment_id=garment_id,
                asset_role="isolated_clean",
                s3_key=g_key,
                mime_type="image/webp",
                width_px=600,
                height_px=800,
                mask_iou_or_conf=0.96,
            )
        )
        await db.commit()

    return profile_id, repr_id, garment_id, person_bytes


class _StubTryOnProvider:
    def __init__(
        self,
        *,
        fail_first_transient: bool = False,
        always_fail: bool = False,
        sleep_sec: float = 0.0,
        output_brightness: int = 160,
        output_blur: bool = False,
    ) -> None:
        self.fail_first_transient = fail_first_transient
        self.always_fail = always_fail
        self.sleep_sec = sleep_sec
        self.output_brightness = output_brightness
        self.output_blur = output_blur
        self.calls: list[TryOnGenerationRequest] = []

    @property
    def provider_id(self) -> str:
        return "vertex_ai"

    @property
    def model_version(self) -> str:
        return "virtual-try-on-001"

    async def generate(self, request: TryOnGenerationRequest) -> TryOnGenerationResponse:
        self.calls.append(request)
        if self.sleep_sec > 0:
            await asyncio.sleep(self.sleep_sec)
        if self.always_fail:
            raise ProviderTransientError("Upstream GPU pool saturated.")
        if self.fail_first_transient and len(self.calls) == 1:
            raise ProviderTransientError("Transient HTTP 503 from Vertex AI.")
        out_bytes = _make_textured_rgb_bytes(
            width=768,
            height=1024,
            fmt="PNG",
            brightness=self.output_brightness,
            blur=self.output_blur,
        )
        return TryOnGenerationResponse(
            image_bytes=out_bytes,
            mime_type="image/png",
            width_px=768,
            height_px=1024,
            provider_id=self.provider_id,
            model_version=self.model_version,
            estimated_cost_usd=Decimal("0.06000"),
        )


@pytest.mark.asyncio
async def test_tryon_validation_idempotency_cache_invalidation_and_export(
    tryon_app: tuple[FastAPI, S3StorageAdapter, Settings],
) -> None:
    app, storage, settings = tryon_app
    security = SecurityManager(settings)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        token_a, user_a = await _register_user(client, app, "a")
        token_b, user_b = await _register_user(client, app, "b")
        headers_a = {"Authorization": f"Bearer {token_a}"}
        headers_b = {"Authorization": f"Bearer {token_b}"}

        prof_a, repr_a, garm_a, expected_person_bytes = await _seed_ready_inputs(
            app, storage, user_id=user_a
        )

        # 1. Seed unready profile & unsupported blazer to verify 422 eligibility gates
        pending_prof_id = uuid4()
        blazer_id = uuid4()
        async with app.state.session_factory() as db:
            db.add(
                PersonProfile(
                    id=pending_prof_id,
                    user_id=user_a,
                    is_sample_model=False,
                    name="Unvalidated Selfie",
                    framing_type="upper_body",
                    validation_status="pending_upload",
                )
            )
            db.add(
                Garment(
                    id=blazer_id,
                    owner_user_id=user_a,
                    is_system_catalog=False,
                    name="Wool Blazer",
                    category="outerwear",
                    subcategory="Blazers",
                    is_tryon_supported=False,
                    extraction_status="ready",
                )
            )
            await db.commit()

        r_unready = await client.post(
            "/api/v1/tryon/jobs",
            headers=headers_a,
            json={"person_profile_id": str(pending_prof_id), "garment_id": str(garm_a)},
        )
        assert r_unready.status_code == 422
        assert r_unready.json()["error"]["code"] == "PROFILE_NOT_READY"

        r_unsupp = await client.post(
            "/api/v1/tryon/jobs",
            headers=headers_a,
            json={"person_profile_id": str(prof_a), "garment_id": str(blazer_id)},
        )
        assert r_unsupp.status_code == 422
        assert r_unsupp.json()["error"]["code"] == "GARMENT_NOT_TRYON_SUPPORTED"

        # 2. Cross-tenant job creation attempt -> 404
        assert (
            await client.post(
                "/api/v1/tryon/jobs",
                headers=headers_b,
                json={"person_profile_id": str(prof_a), "garment_id": str(garm_a)},
            )
        ).status_code == 404

        # 3. Idempotency-Key create + replay + conflict
        idem_key = f"req-{uuid4().hex}"
        r_miss = await client.post(
            "/api/v1/tryon/jobs",
            headers={**headers_a, "Idempotency-Key": idem_key},
            json={"person_profile_id": str(prof_a), "garment_id": str(garm_a)},
        )
        assert r_miss.status_code == 202, r_miss.text
        job1_data = r_miss.json()
        job1_id = UUID(job1_data["job_id"])
        assert job1_data["status"] == "queued"
        assert job1_data["cache_hit"] is False

        r_replay = await client.post(
            "/api/v1/tryon/jobs",
            headers={**headers_a, "Idempotency-Key": idem_key},
            json={"person_profile_id": str(prof_a), "garment_id": str(garm_a)},
        )
        assert r_replay.status_code == 202
        assert r_replay.headers.get("X-Idempotency-Replayed") == "true"
        assert r_replay.json()["job_id"] == str(job1_id)

        r_conflict = await client.post(
            "/api/v1/tryon/jobs",
            headers={**headers_a, "Idempotency-Key": idem_key},
            json={
                "person_profile_id": str(prof_a),
                "garment_id": str(garm_a),
                "force_regenerate": True,
            },
        )
        assert r_conflict.status_code == 409
        assert r_conflict.json()["error"]["code"] == "IDEMPOTENCY_KEY_CONFLICT"

        # 4. Concurrent job creation succeeds with zero quota blocks
        c1, c2 = await asyncio.gather(
            client.post(
                "/api/v1/tryon/jobs",
                headers=headers_a,
                json={"person_profile_id": str(prof_a), "garment_id": str(garm_a)},
            ),
            client.post(
                "/api/v1/tryon/jobs",
                headers=headers_a,
                json={"person_profile_id": str(prof_a), "garment_id": str(garm_a)},
            ),
        )
        assert c1.status_code == 202
        assert c2.status_code == 202
        assert c1.json()["job_id"] != c2.json()["job_id"]

        # 5. Execute job1 via worker pipeline with stubbed provider -> succeeded + iptc_only + S3
        stub = _StubTryOnProvider()
        async with app.state.session_factory() as db:
            out1 = await execute_tryon_job(
                job_id=job1_id,
                db=db,
                storage=storage,
                security=security,
                settings=settings,
                provider=stub,
            )
            assert out1.status == "succeeded"
            assert out1.result_id is not None
            assert len(stub.calls) == 1
            # Original PersonRepresentation bytes passed verbatim
            assert stub.calls[0].person_image_bytes == expected_person_bytes

        # Poll job1 + inspect result + export-url attachment
        poll1 = await client.get(f"/api/v1/tryon/jobs/{job1_id}", headers=headers_a)
        assert poll1.status_code == 200
        p1_json = poll1.json()
        assert p1_json["status"] == "succeeded"
        assert p1_json["result"]["provenance_status"] == "iptc_only"
        assert p1_json["result"]["ai_disclosure_badge"] == "AI-Generated Preview"
        result1_id = p1_json["result"]["id"]

        # Verify S3 object exists and has embedded IPTC XMP DigitalSourceType
        async with app.state.session_factory() as db:
            res_key = (
                await db.execute(
                    select(TryOnResult.preview_s3_key).where(TryOnResult.id == UUID(result1_id))
                )
            ).scalar_one()
        stored_webp = await storage.get_object_bytes(res_key, owner_user_id=user_a)
        assert b"trainedAlgorithmicMedia" in stored_webp

        # Cross-tenant result/export isolation -> 404
        assert (
            await client.get(f"/api/v1/tryon/results/{result1_id}", headers=headers_b)
        ).status_code == 404
        export_resp = await client.get(
            f"/api/v1/tryon/results/{result1_id}/export-url",
            headers=headers_a,
        )
        assert export_resp.status_code == 200
        exp_url = export_resp.json()["url"]
        qs = parse_qs(urlsplit(exp_url).query)
        assert "attachment" in qs.get("response-content-disposition", [""])[0]

        # 6. Deterministic Cache Hit creates auditable TryOnJob row + increments hit_count
        r_hit = await client.post(
            "/api/v1/tryon/jobs",
            headers=headers_a,
            json={"person_profile_id": str(prof_a), "garment_id": str(garm_a)},
        )
        assert r_hit.status_code == 200
        hit_json = r_hit.json()
        assert hit_json["cache_hit"] is True
        assert hit_json["status"] == "succeeded"
        assert hit_json["result"]["id"] == result1_id
        assert hit_json["job_id"] != str(job1_id)

        async with app.state.session_factory() as db:
            hit_job_row = (
                await db.execute(select(TryOnJob).where(TryOnJob.id == UUID(hit_json["job_id"])))
            ).scalar_one()
            assert hit_job_row.cache_hit is True
            assert hit_job_row.cached_result_id == UUID(result1_id)
            cache_row = (
                await db.execute(
                    select(GenerationCache).where(GenerationCache.result_id == UUID(result1_id))
                )
            ).scalar_one()
            assert cache_row.hit_count == 1

        # 7. Manual Regenerate & force_regenerate=True bypasses cache and uses original repr!
        regen_resp = await client.post(
            f"/api/v1/tryon/jobs/{job1_id}/regenerate",
            headers=headers_a,
        )
        assert regen_resp.status_code == 202
        regen_job_id = UUID(regen_resp.json()["job_id"])
        assert regen_resp.json()["force_regenerate"] is True
        assert regen_resp.json()["cache_hit"] is False

        async with app.state.session_factory() as db:
            out_regen = await execute_tryon_job(
                job_id=regen_job_id,
                db=db,
                storage=storage,
                security=security,
                settings=settings,
                provider=stub,
            )
            assert out_regen.status == "succeeded"
            assert len(stub.calls) == 2
            assert stub.calls[1].person_image_bytes == expected_person_bytes

        # 8. Cache invalidation when settings, garment_version, or repr_version changes
        r_diff_res = await client.post(
            "/api/v1/tryon/jobs",
            headers=headers_a,
            json={
                "person_profile_id": str(prof_a),
                "garment_id": str(garm_a),
                "generation_settings": {"target_resolution": "576x864"},
            },
        )
        assert r_diff_res.status_code == 202
        assert r_diff_res.json()["cache_hit"] is False

        async with app.state.session_factory() as db:
            await db.execute(
                update(Garment).where(Garment.id == garm_a).values(garment_version=2)
            )
            await db.commit()
        r_gver = await client.post(
            "/api/v1/tryon/jobs",
            headers=headers_a,
            json={"person_profile_id": str(prof_a), "garment_id": str(garm_a)},
        )
        assert r_gver.status_code == 202
        assert r_gver.json()["cache_hit"] is False

        async with app.state.session_factory() as db:
            await db.execute(
                update(Garment).where(Garment.id == garm_a).values(garment_version=1)
            )
            await db.execute(
                update(PersonRepresentation)
                .where(PersonRepresentation.id == repr_a)
                .values(repr_version=2)
            )
            await db.commit()
        r_rver = await client.post(
            "/api/v1/tryon/jobs",
            headers=headers_a,
            json={"person_profile_id": str(prof_a), "garment_id": str(garm_a)},
        )
        assert r_rver.status_code == 202
        assert r_rver.json()["cache_hit"] is False

        # Re-check User B isolated from User A cache (different user_id, even with own assets)
        prof_b, _rb, garm_b, _ = await _seed_ready_inputs(app, storage, user_id=user_b)
        r_user_b = await client.post(
            "/api/v1/tryon/jobs",
            headers=headers_b,
            json={"person_profile_id": str(prof_b), "garment_id": str(garm_b)},
        )
        assert r_user_b.status_code == 202
        assert r_user_b.json()["cache_hit"] is False


@pytest.mark.asyncio
async def test_tryon_worker_retry_timeout_cancel_moderation_backpressure_and_vertex_guard(
    tryon_app: tuple[FastAPI, S3StorageAdapter, Settings],
) -> None:
    app, storage, settings = tryon_app
    security = SecurityManager(settings)

    # 1. Verify VertexAITryOnProvider raises honest PROVIDER_UNCONFIGURED without credentials
    unconf = VertexAITryOnProvider(settings)
    with pytest.raises(ProviderUnconfiguredError):
        await unconf.generate(
            TryOnGenerationRequest(
                person_image_bytes=b"p",
                garment_image_bytes=b"g",
                garment_category="upper_body",
                garment_subcategory="T-Shirts",
                framing_type="upper_body",
            )
        )

    # Verify VertexAITryOnProvider HTTP MockTransport maps 503->transient & 200->image cleanly
    sample_png = _make_textured_rgb_bytes(width=512, height=640, fmt="PNG")
    live_cfg = settings.model_copy(
        update={
            "vertex_ai_project_id": "test-project",
            "vertex_ai_access_token": "tok-test",
        }
    )

    def _vertex_503(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "overloaded"})

    p_503 = VertexAITryOnProvider(live_cfg, http_transport=httpx.MockTransport(_vertex_503))
    with pytest.raises(ProviderTransientError):
        await p_503.generate(
            TryOnGenerationRequest(
                person_image_bytes=b"p",
                garment_image_bytes=b"g",
                garment_category="upper_body",
                garment_subcategory="T-Shirts",
                framing_type="upper_body",
            )
        )

    def _vertex_200(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"predictions": [{"bytesBase64Encoded": base64.b64encode(sample_png).decode()}]},
        )

    p_200 = VertexAITryOnProvider(live_cfg, http_transport=httpx.MockTransport(_vertex_200))
    v_res = await p_200.generate(
        TryOnGenerationRequest(
            person_image_bytes=b"p",
            garment_image_bytes=b"g",
            garment_category="upper_body",
            garment_subcategory="T-Shirts",
            framing_type="upper_body",
        )
    )
    assert v_res.width_px == 512 and v_res.height_px == 640

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        token, user_id = await _register_user(client, app, "wk")
        headers = {"Authorization": f"Bearer {token}"}
        prof_id, _rid, garm_id, _ = await _seed_ready_inputs(app, storage, user_id=user_id)

        # 2. Transient retry recovers on attempt 2 (attempt_count=2)
        j_retry_id = UUID(
            (
                await client.post(
                    "/api/v1/tryon/jobs",
                    headers=headers,
                    json={"person_profile_id": str(prof_id), "garment_id": str(garm_id)},
                )
            ).json()["job_id"]
        )
        async with app.state.session_factory() as db:
            out_r = await execute_tryon_job(
                job_id=j_retry_id,
                db=db,
                storage=storage,
                security=security,
                settings=settings,
                provider=_StubTryOnProvider(fail_first_transient=True),
            )
            assert out_r.status == "succeeded"
            assert out_r.attempt_count == 2

        # Duplicate execution on succeeded job -> idempotent_skip=True
        async with app.state.session_factory() as db:
            dup_r = await execute_tryon_job(
                job_id=j_retry_id,
                db=db,
                storage=storage,
                security=security,
                settings=settings,
            )
            assert dup_r.idempotent_skip is True

        # 3. Moderation block rejects unmoderated output BEFORE S3 or TryOnResult write
        j_mod_id = UUID(
            (
                await client.post(
                    "/api/v1/tryon/jobs",
                    headers=headers,
                    json={
                        "person_profile_id": str(prof_id),
                        "garment_id": str(garm_id),
                        "force_regenerate": True,
                    },
                )
            ).json()["job_id"]
        )

        class _BlockModeration:
            async def check_output(self, _image_bytes: bytes) -> ModerationOutcome:
                return ModerationOutcome(
                    passed=False,
                    reason_code="MODERATION_BLOCKED",
                    reason_message="Unsafe generated content blocked.",
                )

        async with app.state.session_factory() as db:
            out_m = await execute_tryon_job(
                job_id=j_mod_id,
                db=db,
                storage=storage,
                security=security,
                settings=settings,
                provider=_StubTryOnProvider(),
                moderation=_BlockModeration(),
            )
            assert out_m.status == "failed"
            assert out_m.error_code == "MODERATION_BLOCKED"
            res_row = (
                await db.execute(select(TryOnResult).where(TryOnResult.job_id == j_mod_id))
            ).scalar_one_or_none()
            assert res_row is None

        with pytest.raises(ObjectStorageError):
            await storage.head_object(
                f"previews/unsaved/{user_id}/{j_mod_id}.webp", owner_user_id=user_id
            )

        # Also check DefaultOutputModerationBackend fails closed if nsfw_model_enabled=True
        strict_mod = DefaultOutputModerationBackend(
            settings.model_copy(update={"nsfw_model_enabled": True})
        )
        mod_fc = await strict_mod.check_output(sample_png)
        assert mod_fc.passed is False
        assert mod_fc.reason_code == "MODERATION_MODEL_UNAVAILABLE"

        # 4. Timeout enforcement after retry -> status='timed_out'
        j_to_id = UUID(
            (
                await client.post(
                    "/api/v1/tryon/jobs",
                    headers=headers,
                    json={
                        "person_profile_id": str(prof_id),
                        "garment_id": str(garm_id),
                        "force_regenerate": True,
                    },
                )
            ).json()["job_id"]
        )
        short_timeout_settings = settings.model_copy(update={"tryon_job_timeout_seconds": 0.05})
        async with app.state.session_factory() as db:
            out_t = await execute_tryon_job(
                job_id=j_to_id,
                db=db,
                storage=storage,
                security=security,
                settings=short_timeout_settings,
                provider=_StubTryOnProvider(sleep_sec=0.3),
            )
            assert out_t.status == "timed_out"
            assert out_t.error_code == "PROVIDER_TIMEOUT"
            assert out_t.attempt_count == 2

        # 5. Cancellation flow & terminal conflict
        j_cancel_id = UUID(
            (
                await client.post(
                    "/api/v1/tryon/jobs",
                    headers=headers,
                    json={
                        "person_profile_id": str(prof_id),
                        "garment_id": str(garm_id),
                        "force_regenerate": True,
                    },
                )
            ).json()["job_id"]
        )
        c_resp = await client.post(f"/api/v1/tryon/jobs/{j_cancel_id}/cancel", headers=headers)
        assert c_resp.status_code == 200
        assert c_resp.json()["status"] == "cancelled"
        assert (
            await client.post(f"/api/v1/tryon/jobs/{j_cancel_id}/cancel", headers=headers)
        ).status_code == 409

        # Taskiq cpu.run_tryon_job skips cancelled job cleanly against live worker state
        broker = build_redis_broker(queue_name=QueueNames.CPU_TASKS, settings=settings)
        await startup_worker_state(
            broker.state, settings=settings, queue_name=QueueNames.CPU_TASKS
        )
        try:
            task_out = await run_tryon_job_task.original_func(
                str(j_cancel_id),
                type("_Ctx", (), {"state": broker.state})(),
            )
            assert task_out["status"] == "cancelled"
            assert task_out["idempotent_skip"] is True
        finally:
            await shutdown_worker_state(broker.state, queue_name=QueueNames.CPU_TASKS)

        # 6. Configurable Queue Backpressure -> 503 QUEUE_BACKPRESSURE
        class _LoadedDispatcher:
            async def get_tryon_queue_depth(self) -> int:
                return settings.tryon_queue_backpressure_threshold

        orig_disp = app.state.job_dispatcher
        app.state.job_dispatcher = _LoadedDispatcher()
        try:
            bp_resp = await client.post(
                "/api/v1/tryon/jobs",
                headers=headers,
                json={
                    "person_profile_id": str(prof_id),
                    "garment_id": str(garm_id),
                    "force_regenerate": True,
                },
            )
            assert bp_resp.status_code == 503
            assert bp_resp.json()["error"]["code"] == "QUEUE_BACKPRESSURE"
            assert bp_resp.headers.get("Retry-After") == "5"
        finally:
            app.state.job_dispatcher = orig_disp
