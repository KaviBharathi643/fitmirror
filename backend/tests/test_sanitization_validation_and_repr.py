"""Live integration tests for image sanitization, validation gates, and person repr."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from io import BytesIO
from typing import Any, Literal
from uuid import UUID, uuid4

import cv2
import numpy as np
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from PIL import ExifTags, Image
from sqlalchemy import delete, func, select, update

from app.adapters.s3_storage import S3StorageAdapter
from app.core.config import Settings
from app.core.database import build_async_engine
from app.core.redis import build_redis_client
from app.core.security import SecurityManager
from app.main import create_app
from app.models import AuditLog, DeletionRequest, PersonProfile, User, UserIdentity
from app.models.profiles import PersonRepresentation
from app.modules.profiles.representation_pipeline import (
    process_confirmed_profile_upload,
    recover_pending_profile_validations,
)
from app.modules.profiles.sanitizer import SanitizationError, sanitize_uploaded_image
from app.modules.profiles.validation import DefaultOpenCVValidationBackend
from app.ports.object_storage import ObjectStorageError, staging_upload_key
from app.ports.person_preprocessing import (
    ExtractedRepresentationArtifacts,
    PersonValidationOutcome,
)
from app.workers.broker import build_redis_broker, shutdown_worker_state, startup_worker_state
from tests.test_auth_and_security import STRONG_PASSWORD, _make_ed25519_pems
from tests.test_profiles_api_and_uploads import VALID_CONSENTS


def _make_textured_rgb_bytes(
    *,
    width: int = 800,
    height: int = 1000,
    fmt: str = "JPEG",
    include_exif_gps: bool = False,
    brightness: int = 140,
    blur: bool = False,
) -> bytes:
    """Synthesize a crisp >1KB image with rich high-frequency detail (passes blur & size)."""
    rng = np.random.default_rng(42)
    base = np.full((height, width, 3), brightness, dtype=np.int16)
    noise = rng.integers(-35, 36, size=(height, width, 3), dtype=np.int16)
    arr = np.clip(base + noise, 0, 255).astype(np.uint8)
    # Add geometric grid edges for deterministic Laplacian sharpness
    arr[::24, :, :] = 30
    arr[:, ::24, :] = 220

    if blur:
        arr = cv2.GaussianBlur(arr, (35, 35), 15.0)

    img = Image.fromarray(arr)
    buf = BytesIO()
    if include_exif_gps and fmt == "JPEG":
        exif = img.getexif()
        orientation_tag = next(k for k, v in ExifTags.TAGS.items() if v == "Orientation")
        gps_tag = next(k for k, v in ExifTags.TAGS.items() if v == "GPSInfo")
        software_tag = next(k for k, v in ExifTags.TAGS.items() if v == "Software")
        exif[orientation_tag] = 6  # Rotate 90 CW -> after transpose, width/height swap!
        exif[software_tag] = "FitMirrorPhoneTest"
        exif[gps_tag] = {1: "N", 2: (12.0, 58.0, 18.0)}
        img.save(buf, format="JPEG", quality=92, exif=exif.tobytes())
    else:
        img.save(buf, format=fmt, quality=92)
    return buf.getvalue()


class _StubPassValidationBackend:
    async def evaluate(
        self,
        *,
        rgb_image: Any,
        framing_type: Literal["upper_body", "full_body"],
    ) -> PersonValidationOutcome:
        return PersonValidationOutcome(
            passed=True,
            face_count=1,
            person_count=1,
            is_front_facing=True,
            required_body_visible=True,
            arms_clear=True,
            blur_score=150.0,
            brightness_mean=135.0,
            details={"detector": "test_stub"},
        )


class _StubReprExtractor:
    async def extract(
        self,
        *,
        rgb_image: Any,
        canonical_webp_bytes: bytes,
        framing_type: Literal["upper_body", "full_body"],
    ) -> ExtractedRepresentationArtifacts:
        mask_img = Image.new("L", (768, 1024), 255)
        mask_buf = BytesIO()
        mask_img.save(mask_buf, format="PNG")
        return ExtractedRepresentationArtifacts(
            canonical_webp_bytes=canonical_webp_bytes,
            pose_keypoints_json={"nose": [384, 150], "shoulders": [[280, 260], [488, 260]]},
            silhouette_mask_png_bytes=mask_buf.getvalue(),
            face_mask_png_bytes=mask_buf.getvalue(),
            torso_bbox_json={"x": 220, "y": 240, "w": 328, "h": 420},
        )


@pytest.fixture
async def repr_env() -> AsyncIterator[tuple[FastAPI, S3StorageAdapter, Settings]]:
    priv_pem, pub_pem = _make_ed25519_pems()
    bucket = f"fitmirror-repr-{uuid4().hex[:10]}"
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
                        await conn.execute(
                            select(UserIdentity.user_id).where(
                                UserIdentity.identifier.in_(list(created_emails))
                            )
                        )
                    ).scalars().all()
                    if uids:
                        prof_ids = (
                            await conn.execute(
                                select(PersonProfile.id).where(PersonProfile.user_id.in_(uids))
                            )
                        ).scalars().all()
                        await conn.execute(
                            delete(AuditLog).where(
                                AuditLog.resource_id.in_(list(uids) + list(prof_ids))
                            )
                        )
                        await conn.execute(
                            delete(DeletionRequest).where(DeletionRequest.user_id.in_(uids))
                        )
                        await conn.execute(delete(User).where(User.id.in_(uids)))
        finally:
            await engine.dispose()


async def _register_and_create_profile(
    client: AsyncClient, app: FastAPI, *, email: str
) -> tuple[UUID, UUID, dict[str, str]]:
    app.state._test_emails.add(email.lower())
    reg = (
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": STRONG_PASSWORD,
                "display_name": "Sanitizer User",
                "is_adult_confirmed": True,
            },
        )
    ).json()
    headers = {"Authorization": f"Bearer {reg['tokens']['access_token']}"}
    prof = (
        await client.post(
            "/api/v1/profiles",
            headers=headers,
            json={
                "name": "Front Standing",
                "framing_type": "upper_body",
                "is_self_portrait_attested": True,
                "consents": VALID_CONSENTS,
            },
        )
    ).json()
    return UUID(reg["user"]["id"]), UUID(prof["id"]), headers


def test_magic_bytes_decompression_bomb_and_exif_gps_removal() -> None:
    settings = Settings(image_max_pixels=1_500_000, profile_upload_max_bytes=20_000_000)

    # 1. Fake GIF / polyglot rejected by magic bytes
    fake_gif = b"GIF89a" + (b"\x00" * 2048)
    with pytest.raises(SanitizationError) as gif_exc:
        sanitize_uploaded_image(fake_gif, settings=settings)
    assert gif_exc.value.code == "UNSUPPORTED_IMAGE_FORMAT"

    # 2. Corrupted JPEG header rejected as malformed
    bad_jpg = b"\xff\xd8\xff\xe0" + (b"\x12\x34" * 800)
    with pytest.raises(SanitizationError) as bad_exc:
        sanitize_uploaded_image(bad_jpg, settings=settings)
    assert bad_exc.value.code == "MALFORMED_IMAGE_FILE"

    # 3. Decompression bomb exceeding image_max_pixels (2000x2000 = 4M > 1.5M) rejected
    bomb_img = Image.new("RGB", (2000, 2000), (120, 120, 120))
    bomb_buf = BytesIO()
    bomb_img.save(bomb_buf, format="PNG")
    # Pad PNG > 1KB if highly compressible solid color
    bomb_raw = bomb_buf.getvalue()
    if len(bomb_raw) < 1024:
        bomb_raw = bomb_raw + (b"\x00" * (1024 - len(bomb_raw)))
    with pytest.raises(SanitizationError) as bomb_exc:
        sanitize_uploaded_image(bomb_raw, settings=settings)
    assert bomb_exc.value.code == "IMAGE_DECOMPRESSION_BOMB"

    # 4. Small dimensions (< 512 px) rejected
    small_bytes = _make_textured_rgb_bytes(width=400, height=600, fmt="PNG")
    with pytest.raises(SanitizationError) as small_exc:
        sanitize_uploaded_image(small_bytes, settings=settings)
    assert small_exc.value.code == "IMAGE_DIMENSIONS_TOO_SMALL"

    # 5. JPEG with EXIF Orientation=6 and GPS tags -> transposed upright, 100% metadata stripped
    exif_jpg = _make_textured_rgb_bytes(
        width=800, height=600, fmt="JPEG", include_exif_gps=True
    )
    sanitized = sanitize_uploaded_image(exif_jpg, settings=settings)
    assert sanitized.detected_format == "JPEG"
    # Orientation 6 swaps 800x600 -> 600x800 cleanly
    assert (sanitized.width_px, sanitized.height_px) == (600, 800)

    with Image.open(BytesIO(sanitized.sanitized_original_bytes)) as clean_orig:
        assert clean_orig.format == "WEBP"
        assert len(clean_orig.getexif()) == 0
        assert "exif" not in clean_orig.info
        assert "icc_profile" not in clean_orig.info

    with Image.open(BytesIO(sanitized.canonical_768x1024_bytes)) as clean_canon:
        assert clean_canon.format == "WEBP"
        assert clean_canon.size == (768, 1024)
        assert len(clean_canon.getexif()) == 0


@pytest.mark.asyncio
async def test_opencv_baseline_validation_rejects_blur_dark_bright_and_faceless() -> None:
    settings = Settings()
    validator = DefaultOpenCVValidationBackend(settings)

    # Dark image rejected
    dark = np.full((800, 600, 3), 8, dtype=np.uint8)
    res_dark = await validator.evaluate(rgb_image=dark, framing_type="upper_body")
    assert res_dark.passed is False
    assert res_dark.rejection_code == "IMAGE_TOO_DARK"

    # Overexposed image rejected
    bright = np.full((800, 600, 3), 252, dtype=np.uint8)
    res_bright = await validator.evaluate(rgb_image=bright, framing_type="upper_body")
    assert res_bright.passed is False
    assert res_bright.rejection_code == "IMAGE_OVEREXPOSED"

    # Blurry image rejected
    blur_bytes = _make_textured_rgb_bytes(width=600, height=800, fmt="PNG", blur=True)
    blur_arr = np.asarray(Image.open(BytesIO(blur_bytes)).convert("RGB"), dtype=np.uint8)
    res_blur = await validator.evaluate(rgb_image=blur_arr, framing_type="upper_body")
    assert res_blur.passed is False
    assert res_blur.rejection_code == "IMAGE_TOO_BLURRY"

    # Sharp abstract noise without face rejected cleanly
    sharp_bytes = _make_textured_rgb_bytes(width=600, height=800, fmt="PNG", blur=False)
    sharp_arr = np.asarray(Image.open(BytesIO(sharp_bytes)).convert("RGB"), dtype=np.uint8)
    res_noface = await validator.evaluate(rgb_image=sharp_arr, framing_type="upper_body")
    assert res_noface.passed is False
    assert res_noface.rejection_code == "NO_FACE_DETECTED"


@pytest.mark.asyncio
async def test_worker_pipeline_unconfigured_models_rejection_versioning_and_antidrift(
    repr_env: tuple[FastAPI, S3StorageAdapter, Settings],
) -> None:
    app, storage, settings = repr_env
    security: SecurityManager = app.state.security_manager

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        user_id, profile_id, _ = await _register_and_create_profile(
            client, app, email=f"pipe_{uuid4().hex[:6]}@example.com"
        )

    valid_img = _make_textured_rgb_bytes(width=600, height=800, fmt="JPEG", include_exif_gps=True)

    # 1. Default extractor with unconfigured DWPose/BiRefNet weights must NOT fabricate repr rows
    up_unconf = uuid4()
    st_key_unconf = staging_upload_key(user_id, up_unconf)
    await storage.put_object_bytes(
        st_key_unconf, valid_img, content_type="image/jpeg", owner_user_id=user_id
    )
    async with app.state.session_factory() as s:
        out_unconf = await process_confirmed_profile_upload(
            profile_id=profile_id,
            upload_id=str(up_unconf),
            db=s,
            storage=storage,
            security=security,
            settings=settings,
            validation_backend=_StubPassValidationBackend(),
        )
        assert out_unconf.validation_status == "failed"
        assert out_unconf.rejection_code == "REPR_MODEL_UNAVAILABLE"
        assert (
            await s.scalar(
                select(func.count())
                .select_from(PersonRepresentation)
                .where(PersonRepresentation.person_profile_id == profile_id)
            )
        ) == 0

    # Staging object must be removed even after REPR_MODEL_UNAVAILABLE failure
    with pytest.raises(ObjectStorageError) as exc_st:
        await storage.head_object(st_key_unconf)
    assert exc_st.value.code == "OBJECT_NOT_FOUND"

    # 2. With valid injected backend + extractor: v1 created, staging cleaned, duplicate idempotent
    up_v1 = uuid4()
    await storage.put_object_bytes(
        staging_upload_key(user_id, up_v1),
        valid_img,
        content_type="image/jpeg",
        owner_user_id=user_id,
    )
    async with app.state.session_factory() as s:
        out_v1 = await process_confirmed_profile_upload(
            profile_id=profile_id,
            upload_id=str(up_v1),
            db=s,
            storage=storage,
            security=security,
            settings=settings,
            validation_backend=_StubPassValidationBackend(),
            repr_extractor=_StubReprExtractor(),
        )
        assert out_v1.validation_status == "ready"
        assert out_v1.repr_version == 1
        assert out_v1.active_repr_id is not None

        # Duplicate Taskiq delivery of identical upload_id returns idempotent_skip=True
        dup_v1 = await process_confirmed_profile_upload(
            profile_id=profile_id,
            upload_id=str(up_v1),
            db=s,
            storage=storage,
            security=security,
            settings=settings,
            validation_backend=_StubPassValidationBackend(),
            repr_extractor=_StubReprExtractor(),
        )
        assert dup_v1.idempotent_skip is True
        assert dup_v1.repr_version == 1

    # 3. Re-upload new photo -> supersedes v1 and activates v2 cleanly under uq_active_person_repr
    up_v2 = uuid4()
    await storage.put_object_bytes(
        staging_upload_key(user_id, up_v2),
        valid_img,
        content_type="image/jpeg",
        owner_user_id=user_id,
    )
    async with app.state.session_factory() as s:
        out_v2 = await process_confirmed_profile_upload(
            profile_id=profile_id,
            upload_id=str(up_v2),
            db=s,
            storage=storage,
            security=security,
            settings=settings,
            validation_backend=_StubPassValidationBackend(),
            repr_extractor=_StubReprExtractor(),
        )
        assert out_v2.validation_status == "ready"
        assert out_v2.repr_version == 2

        reprs = (
            await s.scalars(
                select(PersonRepresentation)
                .where(PersonRepresentation.person_profile_id == profile_id)
                .order_by(PersonRepresentation.repr_version.asc())
            )
        ).all()
        assert len(reprs) == 2
        assert reprs[0].status == "superseded" and reprs[0].is_active is False
        assert reprs[1].status == "ready" and reprs[1].is_active is True

    # 4. Anti-drift guard rejects source_kind='generated_tryon'
    async with app.state.session_factory() as s:
        await s.execute(
            update(PersonProfile)
            .where(PersonProfile.id == profile_id)
            .values(
                validation_status="validating",
                metadata_json={"source_kind": "generated_tryon"},
            )
        )
        await s.commit()
        drift_out = await process_confirmed_profile_upload(
            profile_id=profile_id,
            upload_id=str(uuid4()),
            db=s,
            storage=storage,
            security=security,
            settings=settings,
            validation_backend=_StubPassValidationBackend(),
            repr_extractor=_StubReprExtractor(),
        )
        assert drift_out.validation_status == "rejected"
        assert drift_out.rejection_code == "ANTI_DRIFT_SOURCE_VIOLATION"


@pytest.mark.asyncio
async def test_cpu_taskiq_receiver_and_stuck_validating_recovery(
    repr_env: tuple[FastAPI, S3StorageAdapter, Settings],
) -> None:
    app, storage, settings = repr_env
    security: SecurityManager = app.state.security_manager

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        user_id, profile_id, headers = await _register_and_create_profile(
            client, app, email=f"task_cpu_{uuid4().hex[:6]}@example.com"
        )
        # Upload corrupted image bytes via confirmed ticket -> real Taskiq Receiver runs and rejects
        bad_bytes = b"not-an-image-" + (b"x" * 2048)
        ticket = (
            await client.post(
                f"/api/v1/profiles/{profile_id}/photo/upload-url",
                headers=headers,
                json={"content_type": "image/jpeg", "byte_size": len(bad_bytes)},
            )
        ).json()
        st_key = staging_upload_key(user_id, UUID(ticket["upload_id"]))
        await storage.put_object_bytes(
            st_key, bad_bytes, content_type="image/jpeg", owner_user_id=user_id
        )
        conf = await client.post(
            f"/api/v1/profiles/{profile_id}/photo/confirm",
            headers=headers,
            json={"upload_id": ticket["upload_id"]},
        )
        assert conf.status_code == 202

        from taskiq.receiver import Receiver

        from app.ports.job_dispatcher import QueueNames

        cpu_worker = build_redis_broker(queue_name=QueueNames.CPU_TASKS, settings=settings)
        cpu_worker.is_worker_process = True

        @cpu_worker.task(task_name="cpu.validate_person_profile")
        async def _scoped_validate(pid: str, uid: str) -> dict[str, object]:
            async with cpu_worker.state.session_factory() as db:
                out = await process_confirmed_profile_upload(
                    profile_id=UUID(pid),
                    upload_id=uid,
                    db=db,
                    storage=cpu_worker.state.storage,
                    security=cpu_worker.state.security_manager,
                    settings=cpu_worker.state.settings,
                )
            return {"status": out.validation_status}

        await startup_worker_state(
            cpu_worker.state, settings=settings, queue_name=QueueNames.CPU_TASKS
        )
        try:
            receiver = Receiver(broker=cpu_worker)
            raw_msg = await app.state.redis_client.rpop(QueueNames.CPU_TASKS)
            assert raw_msg is not None
            msg_bytes = raw_msg.encode("utf-8") if isinstance(raw_msg, str) else raw_msg
            await asyncio.wait_for(receiver.callback(msg_bytes, raise_err=True), timeout=10.0)
        finally:
            await shutdown_worker_state(cpu_worker.state, queue_name=QueueNames.CPU_TASKS)

        status_res = (
            await client.get(f"/api/v1/profiles/{profile_id}/validation-status", headers=headers)
        ).json()
        assert status_res["validation_status"] == "rejected"
        assert status_res["rejection_code"] == "UNSUPPORTED_IMAGE_FORMAT"

        # Verify staging object deleted
        with pytest.raises(ObjectStorageError) as exc_st:
            await storage.head_object(st_key)
        assert exc_st.value.code == "OBJECT_NOT_FOUND"

    # Stuck validating recovery sweep recovers missed queue dispatches
    stuck_upload = uuid4()
    valid_img = _make_textured_rgb_bytes(width=600, height=800, fmt="JPEG")
    await storage.put_object_bytes(
        staging_upload_key(user_id, stuck_upload),
        valid_img,
        content_type="image/jpeg",
        owner_user_id=user_id,
    )
    async with app.state.session_factory() as s:
        await s.execute(
            update(PersonProfile)
            .where(PersonProfile.id == profile_id)
            .values(
                validation_status="validating",
                metadata_json={"last_confirmed_upload_id": str(stuck_upload)},
            )
        )
        await s.commit()

        recovered = await recover_pending_profile_validations(
            db=s,
            storage=storage,
            security=security,
            settings=settings,
            min_age_seconds=0,
            validation_backend=_StubPassValidationBackend(),
            repr_extractor=_StubReprExtractor(),
        )
        assert recovered == 1
        refreshed = await s.get(PersonProfile, profile_id)
        assert refreshed is not None
        assert refreshed.validation_status == "ready"
