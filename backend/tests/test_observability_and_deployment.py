"""Tests for M1.7 Prometheus /metrics observability, S3 KMS/lifecycle config, and scheduler."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.adapters.s3_storage import S3StorageAdapter
from app.core.config import Settings
from app.main import create_app
from app.models import (
    Garment,
    PersonProfile,
    PersonRepresentation,
    TryOnJob,
    User,
)
from app.models.privacy import AuditLog, DeletionRequest
from app.workers.scheduler import run_scheduler_loop
from tests.test_auth_and_security import STRONG_PASSWORD, _make_ed25519_pems


@pytest.mark.asyncio
async def test_metrics_endpoint_exposes_slo_queue_dlq_sla_and_cost_telemetry() -> None:
    priv_pem, pub_pem = _make_ed25519_pems()
    settings = Settings(
        app_env="testing",
        jwt_private_key_pem=priv_pem,
        jwt_public_key_pem=pub_pem,
        register_rate_limit_requests=50,
    )
    app = create_app(settings)
    user_id: UUID | None = None

    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            email = f"metrics-{uuid4().hex[:8]}@example.com"
            reg_res = await client.post(
                "/api/v1/auth/register",
                json={
                    "email": email,
                    "password": STRONG_PASSWORD,
                    "display_name": "Metrics Tester",
                    "is_adult_confirmed": True,
                },
            )
            assert reg_res.status_code == 201
            user_id = UUID(reg_res.json()["user"]["id"])

        try:
            async with app.state.session_factory() as db:
                now = datetime.now(UTC)
                profile = PersonProfile(
                    user_id=user_id,
                    is_sample_model=False,
                    name="Metrics Profile",
                    framing_type="upper_body",
                    is_self_portrait_attested=True,
                    validation_status="ready",
                )
                db.add(profile)
                await db.flush()

                repr_row = PersonRepresentation(
                    person_profile_id=profile.id,
                    repr_version=1,
                    status="ready",
                    canonical_s3_key=f"repr/{user_id}/{profile.id}/canonical.png",
                    pose_keypoints_s3_key=f"repr/{user_id}/{profile.id}/pose.json",
                    silhouette_mask_s3_key=f"repr/{user_id}/{profile.id}/silhouette.png",
                    torso_bbox_json={"x": 0.2, "y": 0.2, "w": 0.6, "h": 0.6},
                    is_active=True,
                )
                garment = Garment(
                    owner_user_id=user_id,
                    is_system_catalog=False,
                    name="Metrics Shirt",
                    category="upper_body",
                    subcategory="Casual Shirts",
                    is_tryon_supported=True,
                    extraction_status="ready",
                )
                db.add_all([repr_row, garment])
                await db.flush()

                db.add_all(
                    [
                        TryOnJob(
                            user_id=user_id,
                            person_profile_id=profile.id,
                            person_repr_id=repr_row.id,
                            garment_id=garment.id,
                            status="succeeded",
                            cache_hit=False,
                            cache_key=uuid4().hex + uuid4().hex,
                            provider="vertex_ai",
                            model_version="virtual-try-on-001",
                            duration_ms=4200,
                            estimated_cost_usd=0.04,
                        ),
                        TryOnJob(
                            user_id=user_id,
                            person_profile_id=profile.id,
                            person_repr_id=repr_row.id,
                            garment_id=garment.id,
                            status="failed",
                            cache_hit=False,
                            cache_key=uuid4().hex + uuid4().hex,
                            provider="vertex_ai",
                            model_version="virtual-try-on-001",
                            error_code="PROVIDER_UNAVAILABLE",
                            duration_ms=1500,
                            estimated_cost_usd=0.0,
                        ),
                        TryOnJob(
                            user_id=user_id,
                            person_profile_id=profile.id,
                            person_repr_id=repr_row.id,
                            garment_id=garment.id,
                            status="queued",
                            cache_hit=False,
                            cache_key=uuid4().hex + uuid4().hex,
                            provider="vertex_ai",
                            model_version="virtual-try-on-001",
                            queued_at=now - timedelta(hours=1),
                        ),
                        DeletionRequest(
                            user_id=user_id,
                            actor_user_hash=app.state.security_manager.hash_actor_id(user_id),
                            target_type="person_profile",
                            target_id=profile.id,
                            status="pending",
                            requested_at=now - timedelta(hours=73),
                            sla_deadline_at=now - timedelta(hours=1),
                        ),
                    ]
                )
                await db.commit()

            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
                health_res = await c.get("/api/v1/healthz")
                assert health_res.status_code == 200

                metrics_res = await c.get("/metrics")
                assert metrics_res.status_code == 200
                assert "text/plain" in metrics_res.headers["content-type"]

                body = metrics_res.text
                assert "fitmirror_http_requests_total" in body
                assert "fitmirror_http_request_duration_seconds_bucket" in body
                assert 'fitmirror_metrics_collector_up{source="postgres"} 1.0' in body
                assert 'fitmirror_metrics_collector_up{source="redis"} 1.0' in body
                assert 'fitmirror_queue_depth{queue="cpu_tasks"}' in body
                assert 'fitmirror_dlq_jobs{queue="cpu_tasks"}' in body
                assert "fitmirror_tryon_jobs_total" in body
                assert "fitmirror_tryon_provider_duration_seconds_bucket" in body
                assert (
                    'fitmirror_tryon_provider_failures_total{'
                    'error_code="PROVIDER_UNAVAILABLE",provider="vertex_ai"}'
                    in body
                )
                assert "fitmirror_tryon_successful_generation_ratio" in body
                assert 'fitmirror_stuck_jobs{kind="tryon_jobs"}' in body
                assert "fitmirror_deletion_sla_breached" in body
                assert 'fitmirror_estimated_ai_cost_usd_total{provider="vertex_ai"}' in body

            # Verify fail-safe metrics scrape when Redis is unavailable
            original_redis = app.state.redis_client
            pipe_cm = MagicMock()
            pipe_cm.__aenter__ = AsyncMock(side_effect=OSError("redis down"))
            pipe_cm.__aexit__ = AsyncMock(return_value=False)
            broken_redis = MagicMock()
            broken_redis.pipeline.return_value = pipe_cm
            app.state.redis_client = broken_redis
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as c:
                    degraded = await c.get("/metrics")
                    assert degraded.status_code == 200
                    assert 'fitmirror_metrics_collector_up{source="redis"} 0.0' in degraded.text
            finally:
                app.state.redis_client = original_redis
        finally:
            if user_id is not None:
                actor_hash = app.state.security_manager.hash_actor_id(user_id)
                async with app.state.session_factory() as cleanup_db:
                    await cleanup_db.execute(
                        delete(DeletionRequest).where(DeletionRequest.actor_user_hash == actor_hash)
                    )
                    await cleanup_db.execute(
                        delete(AuditLog).where(AuditLog.actor_user_hash == actor_hash)
                    )
                    await cleanup_db.execute(delete(User).where(User.id == user_id))
                    await cleanup_db.commit()


@pytest.mark.asyncio
async def test_s3_storage_supports_configurable_kms_and_aes256_headers() -> None:
    kms_settings = Settings(
        s3_bucket_name="fitmirror-kms-unit",
        s3_sse_mode="aws:kms",
        s3_kms_key_id="arn:aws:kms:ap-south-1:111122223333:key/demo-cmk",
    )
    adapter = S3StorageAdapter(kms_settings)
    enc_kwargs = adapter._encryption_kwargs()
    assert enc_kwargs["ServerSideEncryption"] == "aws:kms"
    assert enc_kwargs["SSEKMSKeyId"] == "arn:aws:kms:ap-south-1:111122223333:key/demo-cmk"

    aes_adapter = S3StorageAdapter(
        Settings(s3_bucket_name="fitmirror-aes-unit", s3_sse_mode="AES256")
    )
    assert aes_adapter._encryption_kwargs() == {"ServerSideEncryption": "AES256"}


@pytest.mark.asyncio
async def test_s3_presigned_put_includes_kms_headers_when_enabled() -> None:
    user_id = uuid4()
    kms_settings = Settings(
        s3_bucket_name="fitmirror-kms-presign",
        s3_sse_mode="aws:kms",
        s3_kms_key_id="alias/fitmirror-dev-cmk",
    )
    adapter = S3StorageAdapter(kms_settings)
    res = await adapter.create_presigned_put(
        f"staging/{user_id}/upload-1",
        owner_user_id=user_id,
        content_type="image/png",
        content_length=2048,
    )
    assert res.required_headers["x-amz-server-side-encryption"] == "aws:kms"
    assert res.required_headers["x-amz-server-side-encryption-aws-kms-key-id"] == (
        "alias/fitmirror-dev-cmk"
    )


@pytest.mark.asyncio
async def test_maintenance_scheduler_dispatches_sweeps_and_exits_cleanly() -> None:
    from app.core.redis import build_redis_client
    from app.ports.job_dispatcher import QueueNames

    settings = Settings()
    redis_client = build_redis_client(settings)
    await redis_client.delete(QueueNames.MAINTENANCE)

    stop_event = asyncio.Event()

    async def stop_soon() -> None:
        await asyncio.sleep(0.35)
        stop_event.set()

    try:
        stopper = asyncio.create_task(stop_soon())
        await run_scheduler_loop(stop_event)
        await stopper
        enqueued = int(await redis_client.llen(QueueNames.MAINTENANCE))
        assert enqueued >= 2
    finally:
        await redis_client.delete(QueueNames.MAINTENANCE)
        await redis_client.aclose()
