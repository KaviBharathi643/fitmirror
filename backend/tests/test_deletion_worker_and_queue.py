"""End-to-end tests for M1.2 Taskiq queues, 72h deletion worker, and 7d preview expiry.

Exercises real PostgreSQL 16, Redis 7, and LocalStack S3 containers cleanly.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select

from app.adapters.s3_storage import S3StorageAdapter
from app.adapters.taskiq_dispatcher import TaskiqJobDispatcher
from app.core.config import Settings
from app.core.database import build_async_engine
from app.core.redis import build_redis_client
from app.core.security import SecurityManager
from app.main import create_app
from app.models import (
    AuditLog,
    ConsentRecord,
    DeletionRequest,
    Garment,
    GarmentAsset,
    GenerationCache,
    Outfit,
    OutfitItem,
    PersonProfile,
    TryOnJob,
    TryOnResult,
    User,
    UserIdentity,
    WardrobeItem,
)
from app.models.profiles import PersonRepresentation
from app.modules.privacy.deletion_service import (
    check_deletion_sla_breaches,
    execute_deletion_purge,
    run_hourly_deletion_recovery_sweep,
    run_unsaved_preview_expiry_sweep,
)
from app.ports.job_dispatcher import JobDispatchError, QueueNames
from app.ports.object_storage import (
    BatchDeleteResult,
    DeleteFailureItem,
    ObjectStorageError,
    garment_asset_key,
    profile_original_key,
    profile_repr_key,
    saved_outfit_key,
    unsaved_preview_key,
)
from app.workers.broker import build_redis_broker, shutdown_worker_state, startup_worker_state
from app.workers.middleware import FitMirrorTaskiqMiddleware
from tests.test_auth_and_security import STRONG_PASSWORD, _make_ed25519_pems


@pytest.fixture
async def m12_env() -> AsyncIterator[tuple[FastAPI, S3StorageAdapter, Settings]]:
    """Spin up live FastAPI + LocalStack S3 bucket + PostgreSQL 16 + Redis 7."""
    priv_pem, pub_pem = _make_ed25519_pems()
    bucket = f"fitmirror-m12-{uuid4().hex[:10]}"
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
    created_deletion_ids: set[UUID] = set()
    app.state._test_emails = created_emails
    app.state._test_del_ids = created_deletion_ids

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
                        all_res_ids = list(uids) + list(del_ids) + list(created_deletion_ids)
                        await conn.execute(
                            delete(AuditLog).where(AuditLog.resource_id.in_(all_res_ids))
                        )
                        await conn.execute(
                            delete(DeletionRequest).where(DeletionRequest.user_id.in_(uids))
                        )
                        await conn.execute(delete(User).where(User.id.in_(uids)))
                if created_deletion_ids:
                    await conn.execute(
                        delete(AuditLog).where(
                            AuditLog.resource_id.in_(list(created_deletion_ids))
                        )
                    )
                    await conn.execute(
                        delete(DeletionRequest).where(
                            DeletionRequest.id.in_(list(created_deletion_ids))
                        )
                    )
                await conn.execute(
                    delete(AuditLog).where(AuditLog.event_type == "preview.expired_purged")
                )
        finally:
            await engine.dispose()


async def _register(client: AsyncClient, app: FastAPI, email: str, name: str = "M12 User") -> dict:
    app.state._test_emails.add(email.lower())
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


class _PartialFailureStorageProxy:
    """Wraps real S3StorageAdapter to fail deletion of 1 specific key cleanly once."""

    def __init__(self, inner: S3StorageAdapter, fail_key: str) -> None:
        self._inner = inner
        self._fail_key = fail_key
        self.fail_active = True

    async def delete_objects(self, object_keys: list[str]) -> BatchDeleteResult:
        if not self.fail_active or self._fail_key not in object_keys:
            return await self._inner.delete_objects(object_keys)

        allowed = [k for k in object_keys if k != self._fail_key]
        res = await self._inner.delete_objects(allowed)
        return BatchDeleteResult(
            deleted_keys=res.deleted_keys,
            failed_items=[
                *res.failed_items,
                DeleteFailureItem(
                    object_key=self._fail_key,
                    error_code="SimulatedTransientS3Error",
                    message="Transient failure on single key.",
                ),
            ],
        )


@pytest.mark.asyncio
async def test_taskiq_queue_dispatch_depth_lifecycle_and_dlq(
    m12_env: tuple[FastAPI, S3StorageAdapter, Settings],
) -> None:
    app, _, settings = m12_env
    dispatcher: TaskiqJobDispatcher = app.state.job_dispatcher

    # Verify real Redis queues begin empty
    assert await dispatcher.get_queue_depth(QueueNames.MAINTENANCE) == 0
    assert await dispatcher.get_tryon_queue_depth() == 0

    # Enqueue real Taskiq jobs across both isolated queues
    del_id = uuid4()
    job_id = uuid4()
    prof_id = uuid4()
    garm_id = uuid4()

    t_del = await dispatcher.enqueue_deletion_purge(del_id)
    t_sweep = await dispatcher.enqueue_hourly_recovery_sweep()
    t_exp = await dispatcher.enqueue_preview_expiry_sweep()
    t_prof = await dispatcher.enqueue_person_validation(prof_id, "up-1")
    t_garm = await dispatcher.enqueue_garment_extraction(garm_id, "up-2", [0.1, 0.1, 0.9, 0.9])
    t_tryon = await dispatcher.enqueue_tryon_job(job_id)

    assert all(
        isinstance(tid, str) and len(tid) > 0
        for tid in (t_del, t_sweep, t_exp, t_prof, t_garm, t_tryon)
    )
    assert await dispatcher.get_queue_depth(QueueNames.MAINTENANCE) == 3
    assert await dispatcher.get_tryon_queue_depth() == 3

    # Verify worker broker startup/shutdown lifecycle & DLQ middleware hook
    worker_broker = build_redis_broker(queue_name=QueueNames.MAINTENANCE, settings=settings)
    await startup_worker_state(
        worker_broker.state, settings=settings, queue_name=QueueNames.MAINTENANCE
    )
    try:
        assert hasattr(worker_broker.state, "session_factory")
        assert hasattr(worker_broker.state, "storage")
        mw = FitMirrorTaskiqMiddleware(queue_name=QueueNames.MAINTENANCE)
        mw.set_broker(worker_broker)

        from taskiq import TaskiqMessage, TaskiqResult

        fake_msg = TaskiqMessage(
            task_id="dlq-test-1",
            task_name="privacy.purge_deletion_request",
            labels={},
            args=["00000000-0000-0000-0000-000000000000"],
            kwargs={},
        )
        fake_res = TaskiqResult(is_err=True, return_value=None, execution_time=0.05)
        await mw.on_error(fake_msg, fake_res, RuntimeError("boom"))

        dlq_len = await app.state.redis_client.llen(f"dlq:{QueueNames.MAINTENANCE}")
        assert dlq_len == 1
    finally:
        await shutdown_worker_state(worker_broker.state, queue_name=QueueNames.MAINTENANCE)


@pytest.mark.asyncio
async def test_t0_deletion_worker_e2e_and_taskiq_receiver(
    m12_env: tuple[FastAPI, S3StorageAdapter, Settings],
) -> None:
    app, storage, settings = m12_env

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        email = f"del_e2e_{uuid4().hex[:6]}@example.com"
        reg = await _register(client, app, email=email, name="Rohan Verma")
        user_id = UUID(reg["user"]["id"])
        headers = {"Authorization": f"Bearer {reg['tokens']['access_token']}"}

        # Populate user objects in live LocalStack S3 + PostgreSQL 16
        prof_key = profile_original_key(user_id, uuid4())
        canon_key = profile_repr_key(user_id, uuid4(), 1, "canonical.webp")
        pose_key = profile_repr_key(user_id, uuid4(), 1, "pose.json")
        mask_key = profile_repr_key(user_id, uuid4(), 1, "mask.png")
        garm_key = garment_asset_key(user_id, uuid4(), "clean.webp")
        prev_key = unsaved_preview_key(user_id, uuid4())
        saved_key = saved_outfit_key(user_id, uuid4(), uuid4())

        for key in (prof_key, canon_key, pose_key, mask_key, garm_key, prev_key, saved_key):
            await storage.put_object_bytes(
                key, b"sensitive-image-data", content_type="image/webp", owner_user_id=user_id
            )

        async with app.state.session_factory() as s:
            prof = PersonProfile(
                user_id=user_id,
                is_sample_model=False,
                name="Rohan Studio",
                framing_type="upper_body",
                original_s3_key=prof_key,
            )
            garm = Garment(
                owner_user_id=user_id,
                is_system_catalog=False,
                name="Rohan Henley",
                category="upper_body",
                subcategory="T-Shirts",
                is_tryon_supported=True,
                extraction_status="ready",
            )
            s.add_all([prof, garm])
            await s.flush()

            repr_row = PersonRepresentation(
                person_profile_id=prof.id,
                repr_version=1,
                status="ready",
                canonical_s3_key=canon_key,
                pose_keypoints_s3_key=pose_key,
                silhouette_mask_s3_key=mask_key,
                torso_bbox_json={"x": 0, "y": 0, "w": 100, "h": 100},
                is_active=True,
            )
            g_asset = GarmentAsset(
                garment_id=garm.id,
                asset_role="isolated_clean",
                s3_key=garm_key,
                mime_type="image/webp",
                width_px=768,
                height_px=1024,
            )
            s.add_all([repr_row, g_asset])
            await s.flush()

            job = TryOnJob(
                user_id=user_id,
                person_profile_id=prof.id,
                person_repr_id=repr_row.id,
                garment_id=garm.id,
                cache_key="a" * 64,
                provider="vertex_ai",
                model_version="virtual-try-on-001",
                status="succeeded",
            )
            s.add(job)
            await s.flush()

            res = TryOnResult(
                job_id=job.id,
                user_id=user_id,
                person_profile_id=prof.id,
                garment_id=garm.id,
                preview_s3_key=prev_key,
                width_px=768,
                height_px=1024,
                expires_at=datetime.now(UTC) + timedelta(days=7),
            )
            s.add(res)
            await s.flush()

            cache_row = GenerationCache(
                cache_key="b" * 64,
                user_id=user_id,
                result_id=res.id,
                expires_at=datetime.now(UTC) + timedelta(days=7),
            )
            outfit = Outfit(
                user_id=user_id,
                name="Weekend Look",
                person_profile_id=prof.id,
                source_result_id=res.id,
                saved_image_s3_key=saved_key,
            )
            s.add_all([cache_row, outfit])
            await s.flush()

            s.add_all(
                [
                    OutfitItem(
                        outfit_id=outfit.id, user_id=user_id, slot="upper_body", garment_id=garm.id
                    ),
                    WardrobeItem(user_id=user_id, garment_id=garm.id),
                ]
            )
            await s.commit()

        # Trigger T=0 deletion endpoint -> enqueues message on Redis maintenance queue
        del_resp = await client.delete("/api/v1/users/me", headers=headers)
        assert del_resp.status_code == 202
        deletion_id = UUID(del_resp.json()["deletion_request_id"])
        app.state._test_del_ids.add(deletion_id)

        assert await app.state.job_dispatcher.get_queue_depth(QueueNames.MAINTENANCE) >= 1

        # Verify exact 72h SLA window from requested_at
        async with app.state.session_factory() as s:
            dr = await s.get(DeletionRequest, deletion_id)
            assert dr is not None
            assert (
                abs((dr.sla_deadline_at - dr.requested_at) - timedelta(hours=72))
                < timedelta(seconds=2)
            )

        # Execute real Taskiq task payload pushed into Redis broker using Taskiq Receiver
        from taskiq.receiver import Receiver

        worker_broker = build_redis_broker(queue_name=QueueNames.MAINTENANCE, settings=settings)
        worker_broker.is_worker_process = True

        # Register maintenance task module onto fresh test broker pointing at test S3 bucket
        from app.workers.maintenance_tasks import purge_deletion_request_task

        @worker_broker.task(task_name="privacy.purge_deletion_request")
        async def _scoped_purge(deletion_request_id: str) -> dict[str, object]:
            async with worker_broker.state.session_factory() as db:
                summary = await execute_deletion_purge(
                    deletion_request_id=UUID(deletion_request_id),
                    db=db,
                    storage=worker_broker.state.storage,
                )
            return {"status": summary.status}

        _ = purge_deletion_request_task
        await startup_worker_state(
            worker_broker.state, settings=settings, queue_name=QueueNames.MAINTENANCE
        )
        try:
            receiver = Receiver(broker=worker_broker)
            raw_msg = await app.state.redis_client.rpop(QueueNames.MAINTENANCE)
            assert raw_msg is not None
            msg_bytes = raw_msg.encode("utf-8") if isinstance(raw_msg, str) else raw_msg
            await asyncio.wait_for(receiver.callback(msg_bytes, raise_err=True), timeout=10.0)
        finally:
            await shutdown_worker_state(worker_broker.state, queue_name=QueueNames.MAINTENANCE)

    # Confirm all S3 objects are gone, PostgreSQL PII rows purged, and non-PII tombstones kept
    for deleted_key in (prof_key, canon_key, pose_key, mask_key, garm_key, prev_key, saved_key):
        with pytest.raises(ObjectStorageError) as exc_info:
            await storage.head_object(deleted_key)
        assert exc_info.value.code == "OBJECT_NOT_FOUND"

    async with app.state.session_factory() as s:
        assert await s.get(User, user_id) is None
        assert (
            await s.scalar(
                select(func.count())
                .select_from(UserIdentity)
                .where(UserIdentity.user_id == user_id)
            )
        ) == 0
        assert (
            await s.scalar(
                select(func.count())
                .select_from(ConsentRecord)
                .where(ConsentRecord.user_id == user_id)
            )
        ) == 0
        assert (
            await s.scalar(
                select(func.count())
                .select_from(PersonProfile)
                .where(PersonProfile.user_id == user_id)
            )
        ) == 0
        assert (
            await s.scalar(
                select(func.count())
                .select_from(Garment)
                .where(Garment.owner_user_id == user_id)
            )
        ) == 0
        assert (
            await s.scalar(
                select(func.count()).select_from(Outfit).where(Outfit.user_id == user_id)
            )
        ) == 0
        assert (
            await s.scalar(
                select(func.count())
                .select_from(TryOnResult)
                .where(TryOnResult.user_id == user_id)
            )
        ) == 0
        # Seeded catalog preserved
        assert (
            await s.scalar(
                select(func.count()).select_from(PersonProfile).where(PersonProfile.is_sample_model.is_(True))
            )
        ) == 4
        assert (
            await s.scalar(
                select(func.count()).select_from(Garment).where(Garment.is_system_catalog.is_(True))
            )
        ) == 31

        # Tombstone check: zero PII, s3_keys cleared, kms_shredded_at honestly NULL
        dr_done = await s.get(DeletionRequest, deletion_id)
        assert dr_done is not None
        assert dr_done.user_id is None
        assert dr_done.status == "completed"
        assert dr_done.s3_purged_at is not None
        assert dr_done.completed_at is not None
        assert dr_done.kms_shredded_at is None
        assert dr_done.s3_keys_to_purge == []

        # Duplicate task delivery is idempotent
        dup_summary = await execute_deletion_purge(
            deletion_request_id=deletion_id,
            db=s,
            storage=storage,
        )
        assert dup_summary.status == "completed"
        assert dup_summary.already_completed is True


@pytest.mark.asyncio
async def test_partial_s3_failure_crash_recovery_and_deferred_queue_sweep(
    m12_env: tuple[FastAPI, S3StorageAdapter, Settings],
) -> None:
    app, storage, settings = m12_env

    # 1. Partial S3 failure must NOT mark s3_purged or completed, and keeps failed keys for retry
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        email1 = f"partial_{uuid4().hex[:6]}@example.com"
        reg1 = await _register(client, app, email=email1, name="Partial User")
        uid1 = UUID(reg1["user"]["id"])

        k_ok = profile_original_key(uid1, uuid4())
        k_fail = unsaved_preview_key(uid1, uuid4())
        await storage.put_object_bytes(
            k_ok, b"ok-bytes", content_type="image/webp", owner_user_id=uid1
        )
        await storage.put_object_bytes(
            k_fail, b"fail-bytes", content_type="image/webp", owner_user_id=uid1
        )

        # Persist DB rows referencing k_ok and k_fail so T=0 inventories both S3 keys
        async with app.state.session_factory() as s:
            prof = PersonProfile(
                user_id=uid1,
                is_sample_model=False,
                name="Partial Profile",
                framing_type="upper_body",
                original_s3_key=k_ok,
            )
            garm = Garment(
                owner_user_id=uid1,
                is_system_catalog=False,
                name="Partial Tee",
                category="upper_body",
                subcategory="T-Shirts",
            )
            s.add_all([prof, garm])
            await s.flush()
            repr_row = PersonRepresentation(
                person_profile_id=prof.id,
                repr_version=1,
                status="ready",
                canonical_s3_key=k_ok,
                pose_keypoints_s3_key=k_ok,
                silhouette_mask_s3_key=k_ok,
                torso_bbox_json={},
                is_active=True,
            )
            s.add(repr_row)
            await s.flush()
            job = TryOnJob(
                user_id=uid1,
                person_profile_id=prof.id,
                person_repr_id=repr_row.id,
                garment_id=garm.id,
                cache_key="f" * 64,
                provider="vertex_ai",
                model_version="v1",
                status="succeeded",
            )
            s.add(job)
            await s.flush()
            s.add(
                TryOnResult(
                    job_id=job.id,
                    user_id=uid1,
                    person_profile_id=prof.id,
                    garment_id=garm.id,
                    preview_s3_key=k_fail,
                    width_px=768,
                    height_px=1024,
                    expires_at=datetime.now(UTC) + timedelta(days=7),
                )
            )
            await s.commit()

        # Simulate dispatch outage on DELETE /users/me -> API still commits & returns 202
        class _BrokenDispatcher:
            async def enqueue_deletion_purge(self, deletion_request_id: UUID) -> str:
                raise JobDispatchError("Simulated Redis outage during T=0 dispatch")

        app.state.job_dispatcher = _BrokenDispatcher()
        del1 = await client.delete(
            "/api/v1/users/me",
            headers={"Authorization": f"Bearer {reg1['tokens']['access_token']}"},
        )
        assert del1.status_code == 202
        del1_id = UUID(del1.json()["deletion_request_id"])
        app.state._test_del_ids.add(del1_id)

    async with app.state.session_factory() as s:
        proxy = _PartialFailureStorageProxy(storage, fail_key=k_fail)
        res1 = await execute_deletion_purge(
            deletion_request_id=del1_id,
            db=s,
            storage=proxy,  # type: ignore[arg-type]
        )
        assert res1.status == "failed_retry"
        assert res1.failed_s3_count == 1
        assert res1.deleted_s3_count == 1

        dr1 = await s.get(DeletionRequest, del1_id)
        assert dr1 is not None
        assert dr1.status == "failed_retry"
        assert dr1.s3_purged_at is None
        assert dr1.completed_at is None
        assert dr1.s3_keys_to_purge == [k_fail]
        assert await s.get(User, uid1) is not None

        # Simulate crash recovery after s3_purged -> hourly sweep cleans failed_retry & finishes!
        sweep = await run_hourly_deletion_recovery_sweep(
            db=s,
            storage=storage,
            settings=settings,
        )
        assert sweep.processed_count >= 1
        assert sweep.completed_count >= 1

        dr1_after = await s.get(DeletionRequest, del1_id)
        assert dr1_after is not None
        assert dr1_after.status == "completed"
        assert await s.get(User, uid1) is None

    # 2. Worker crash checkpointed at 's3_purged' resumes directly to PG purge
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        email2 = f"crash_{uuid4().hex[:6]}@example.com"
        reg2 = await _register(client, app, email=email2, name="Crash User")
        uid2 = UUID(reg2["user"]["id"])

    async with app.state.session_factory() as s:
        crash_del = DeletionRequest(
            user_id=uid2,
            actor_user_hash="c" * 64,
            target_type="account",
            target_id=uid2,
            s3_keys_to_purge=[],
            status="s3_purged",
            s3_purged_at=datetime.now(UTC),
            sla_deadline_at=datetime.now(UTC) + timedelta(hours=71),
        )
        s.add(crash_del)
        await s.commit()
        crash_del_id = crash_del.id
        app.state._test_del_ids.add(crash_del_id)

        crash_res = await execute_deletion_purge(
            deletion_request_id=crash_del_id,
            db=s,
            storage=storage,
        )
        assert crash_res.status == "completed"
        assert await s.get(User, uid2) is None


@pytest.mark.asyncio
async def test_seven_day_unsaved_preview_expiry_and_sla_breach_detection(
    m12_env: tuple[FastAPI, S3StorageAdapter, Settings],
) -> None:
    app, storage, settings = m12_env
    security: SecurityManager = app.state.security_manager

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        email = f"preview_sla_{uuid4().hex[:6]}@example.com"
        reg = await _register(client, app, email=email, name="Preview SLA User")
        user_id = UUID(reg["user"]["id"])

    expired_key = unsaved_preview_key(user_id, uuid4())
    fresh_key = unsaved_preview_key(user_id, uuid4())
    await storage.put_object_bytes(
        expired_key, b"old-preview", content_type="image/webp", owner_user_id=user_id
    )
    await storage.put_object_bytes(
        fresh_key, b"new-preview", content_type="image/webp", owner_user_id=user_id
    )

    now = datetime.now(UTC)
    async with app.state.session_factory() as s:
        prof = PersonProfile(
            user_id=user_id,
            is_sample_model=False,
            name="Studio",
            framing_type="upper_body",
        )
        garm = Garment(
            owner_user_id=user_id,
            is_system_catalog=False,
            name="Tee",
            category="upper_body",
            subcategory="T-Shirts",
        )
        s.add_all([prof, garm])
        await s.flush()
        repr_row = PersonRepresentation(
            person_profile_id=prof.id,
            repr_version=1,
            status="ready",
            canonical_s3_key=profile_repr_key(user_id, prof.id, 1, "c.webp"),
            pose_keypoints_s3_key=profile_repr_key(user_id, prof.id, 1, "p.json"),
            silhouette_mask_s3_key=profile_repr_key(user_id, prof.id, 1, "m.png"),
            torso_bbox_json={},
            is_active=True,
        )
        s.add(repr_row)
        await s.flush()

        job_old = TryOnJob(
            user_id=user_id,
            person_profile_id=prof.id,
            person_repr_id=repr_row.id,
            garment_id=garm.id,
            cache_key="1" * 64,
            provider="vertex_ai",
            model_version="v1",
            status="succeeded",
        )
        job_new = TryOnJob(
            user_id=user_id,
            person_profile_id=prof.id,
            person_repr_id=repr_row.id,
            garment_id=garm.id,
            cache_key="2" * 64,
            provider="vertex_ai",
            model_version="v1",
            status="succeeded",
        )
        s.add_all([job_old, job_new])
        await s.flush()

        old_res = TryOnResult(
            job_id=job_old.id,
            user_id=user_id,
            person_profile_id=prof.id,
            garment_id=garm.id,
            preview_s3_key=expired_key,
            width_px=768,
            height_px=1024,
            expires_at=now - timedelta(hours=2),
        )
        new_res = TryOnResult(
            job_id=job_new.id,
            user_id=user_id,
            person_profile_id=prof.id,
            garment_id=garm.id,
            preview_s3_key=fresh_key,
            width_px=768,
            height_px=1024,
            expires_at=now + timedelta(days=6),
        )
        s.add_all([old_res, new_res])
        await s.flush()

        cached_ref_job = TryOnJob(
            user_id=user_id,
            person_profile_id=prof.id,
            person_repr_id=repr_row.id,
            garment_id=garm.id,
            cache_key="3" * 64,
            cache_hit=True,
            cached_result_id=old_res.id,
            provider="vertex_ai",
            model_version="v1",
            status="succeeded",
        )
        s.add(cached_ref_job)

        # SLA monitoring rows: breached, approaching (<12h), healthy, completed (ignored)
        breached_dr = DeletionRequest(
            user_id=user_id,
            actor_user_hash="x" * 64,
            target_type="person_profile",
            target_id=uuid4(),
            status="pending",
            sla_deadline_at=now - timedelta(minutes=30),
        )
        approaching_dr = DeletionRequest(
            user_id=user_id,
            actor_user_hash="x" * 64,
            target_type="garment",
            target_id=uuid4(),
            status="failed_retry",
            sla_deadline_at=now + timedelta(hours=6),
        )
        healthy_dr = DeletionRequest(
            user_id=user_id,
            actor_user_hash="x" * 64,
            target_type="outfit",
            target_id=uuid4(),
            status="pending",
            sla_deadline_at=now + timedelta(hours=48),
        )
        done_past_dr = DeletionRequest(
            user_id=user_id,
            actor_user_hash="x" * 64,
            target_type="outfit",
            target_id=uuid4(),
            status="completed",
            sla_deadline_at=now - timedelta(days=1),
            completed_at=now - timedelta(days=2),
        )
        s.add_all([breached_dr, approaching_dr, healthy_dr, done_past_dr])
        await s.commit()

        old_res_id = old_res.id
        new_res_id = new_res.id
        cached_job_id = cached_ref_job.id
        b_id, a_id, h_id, d_id = breached_dr.id, approaching_dr.id, healthy_dr.id, done_past_dr.id
        app.state._test_del_ids.update({b_id, a_id, h_id, d_id})

        # Run 7-day preview expiry sweep
        sweep_res = await run_unsaved_preview_expiry_sweep(
            db=s,
            storage=storage,
            security=security,
        )
        assert sweep_res.scanned_count >= 1
        assert sweep_res.purged_count >= 1
        assert sweep_res.failed_s3_count == 0

        s.expire_all()
        assert await s.get(TryOnResult, old_res_id) is None
        assert await s.get(TryOnResult, new_res_id) is not None
        refreshed_cache_job = await s.get(TryOnJob, cached_job_id)
        assert refreshed_cache_job is not None
        assert refreshed_cache_job.cached_result_id is None

        # Verify SLA monitoring accuracy
        alerts = await check_deletion_sla_breaches(db=s, settings=settings, now=now)
        assert b_id in alerts.breached_ids
        assert a_id in alerts.approaching_ids
        assert h_id not in alerts.breached_ids and h_id not in alerts.approaching_ids
        assert d_id not in alerts.breached_ids and d_id not in alerts.approaching_ids

    with pytest.raises(ObjectStorageError) as exc_old:
        await storage.head_object(expired_key)
    assert exc_old.value.code == "OBJECT_NOT_FOUND"
    assert (await storage.head_object(fresh_key)).content_length == len(b"new-preview")
