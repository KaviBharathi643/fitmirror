"""Domain services for personal profiles, consents, upload tickets, and T=0 deletion."""

from __future__ import annotations

import base64
import binascii
import json
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

import structlog
from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ErrorDetail, FitMirrorAPIError
from app.core.security import SecurityManager
from app.models.privacy import AuditLog, ConsentRecord, DeletionRequest
from app.models.profiles import PersonProfile, PersonRepresentation
from app.modules.auth.service import run_with_deadlock_retry
from app.modules.profiles.schemas import (
    ConfirmUploadRequest,
    ConfirmUploadResponse,
    CreateProfileRequest,
    PageMetaOut,
    ProfileDeletionReceiptResponse,
    ProfileListResponse,
    ProfileSummaryOut,
    SignedPreviewOut,
    UpdateProfileRequest,
    UploadUrlRequest,
    UploadUrlResponse,
    ValidationStatusResponse,
)
from app.ports.job_dispatcher import JobDispatcher, JobDispatchError
from app.ports.object_storage import (
    ObjectStorageError,
    ObjectStoragePort,
    staging_upload_key,
)

logger = structlog.get_logger(__name__)

REQUIRED_PROFILE_CONSENT_TYPES: frozenset[str] = frozenset(
    {
        "portrait_storage_india",
        "ephemeral_inference_singapore",
        "no_training_policy",
    }
)


def _encode_cursor(created_at: datetime, profile_id: UUID) -> str:
    payload = json.dumps({"c": created_at.isoformat(), "i": str(profile_id)}).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii")


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        return datetime.fromisoformat(str(data["c"])), UUID(str(data["i"]))
    except (binascii.Error, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise FitMirrorAPIError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Invalid pagination cursor.",
            details=[ErrorDetail(field="cursor", issue="Malformed pagination cursor token.")],
        ) from exc


async def _serialize_profile(
    profile: PersonProfile,
    *,
    active_repr: PersonRepresentation | None,
    storage: ObjectStoragePort,
    settings: Settings,
) -> ProfileSummaryOut:
    preview_url: SignedPreviewOut | None = None
    asset_key: str | None = None
    if profile.user_id is not None and profile.deleted_at is None:
        if active_repr is not None and active_repr.canonical_s3_key:
            asset_key = active_repr.canonical_s3_key
        elif profile.original_s3_key:
            asset_key = profile.original_s3_key

    if asset_key is not None and profile.user_id is not None:
        try:
            signed = await storage.create_presigned_get(
                asset_key,
                owner_user_id=profile.user_id,
                expires_seconds=settings.s3_presign_portrait_get_ttl_seconds,
            )
            preview_url = SignedPreviewOut(url=signed.url, expires_at=signed.expires_at)
        except ObjectStorageError as exc:
            if exc.retryable:
                raise FitMirrorAPIError(
                    status_code=503,
                    code="SERVICE_UNAVAILABLE",
                    message="Object storage unavailable while signing preview URL.",
                    retryable=True,
                ) from exc

    return ProfileSummaryOut(
        id=profile.id,
        is_sample_model=profile.is_sample_model,
        name=profile.name,
        framing_type=profile.framing_type,
        validation_status=profile.validation_status,
        active_repr_id=active_repr.id if active_repr is not None else None,
        preview_url=preview_url,
        rejection_code=profile.rejection_code,
        rejection_message=profile.rejection_message,
        created_at=profile.created_at,
    )


async def _fetch_active_repr_map(
    db: AsyncSession, profile_ids: list[UUID]
) -> dict[UUID, PersonRepresentation]:
    if not profile_ids:
        return {}
    rows = (
        await db.scalars(
            select(PersonRepresentation).where(
                PersonRepresentation.person_profile_id.in_(profile_ids),
                PersonRepresentation.is_active.is_(True),
            )
        )
    ).all()
    return {r.person_profile_id: r for r in rows}


async def list_profiles(
    *,
    user_id: UUID,
    cursor: str | None,
    limit: int,
    framing_type: Literal["upper_body", "full_body"] | None,
    include_samples: bool,
    db: AsyncSession,
    storage: ObjectStoragePort,
    settings: Settings,
) -> ProfileListResponse:
    """List user's non-deleted profiles (plus built-in sample models) via cursor pagination."""
    cursor_pair = _decode_cursor(cursor) if cursor else None

    try:
        owner_filter = (
            or_(PersonProfile.user_id == user_id, PersonProfile.is_sample_model.is_(True))
            if include_samples
            else and_(PersonProfile.user_id == user_id, PersonProfile.is_sample_model.is_(False))
        )
        stmt = select(PersonProfile).where(PersonProfile.deleted_at.is_(None), owner_filter)
        if framing_type is not None:
            stmt = stmt.where(PersonProfile.framing_type == framing_type)
        if cursor_pair is not None:
            c_ts, c_id = cursor_pair
            stmt = stmt.where(
                or_(
                    PersonProfile.created_at < c_ts,
                    and_(PersonProfile.created_at == c_ts, PersonProfile.id < c_id),
                )
            )
        stmt = stmt.order_by(PersonProfile.created_at.desc(), PersonProfile.id.desc()).limit(
            limit + 1
        )
        rows = list((await db.scalars(stmt)).all())
        has_more = len(rows) > limit
        page_rows = rows[:limit]
        repr_map = await _fetch_active_repr_map(db, [p.id for p in page_rows])

        for p in page_rows:
            db.expunge(p)
        for r in repr_map.values():
            db.expunge(r)
        await db.rollback()
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("profiles_list_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Profile database unavailable.",
            retryable=True,
        ) from exc

    items = [
        await _serialize_profile(
            p,
            active_repr=repr_map.get(p.id),
            storage=storage,
            settings=settings,
        )
        for p in page_rows
    ]
    next_cursor = (
        _encode_cursor(page_rows[-1].created_at, page_rows[-1].id)
        if has_more and page_rows
        else None
    )
    return ProfileListResponse(
        items=items,
        page=PageMetaOut(next_cursor=next_cursor, has_more=has_more, limit=limit),
    )


async def create_profile(
    *,
    user_id: UUID,
    payload: CreateProfileRequest,
    db: AsyncSession,
    security: SecurityManager,
    storage: ObjectStoragePort,
    settings: Settings,
) -> ProfileSummaryOut:
    """Create a named self-portrait profile after recording all mandatory itemized consents."""
    granted_types = {c.consent_type for c in payload.consents if c.granted}
    missing = sorted(REQUIRED_PROFILE_CONSENT_TYPES - granted_types)
    if not payload.is_self_portrait_attested or missing:
        details: list[ErrorDetail] = []
        if not payload.is_self_portrait_attested:
            details.append(
                ErrorDetail(
                    field="is_self_portrait_attested",
                    issue="Self-portrait attestation must be true in V1.",
                )
            )
        if missing:
            details.append(
                ErrorDetail(
                    field="consents",
                    issue=f"Required consents must be granted: {', '.join(missing)}.",
                )
            )
        raise FitMirrorAPIError(
            status_code=422,
            code="CONSENT_OR_SELF_ATTESTATION_REQUIRED",
            message="Self-portrait attestation and all required consents are mandatory.",
            details=details,
        )

    now = datetime.now(UTC)
    try:
        profile = PersonProfile(
            user_id=user_id,
            is_sample_model=False,
            name=payload.name,
            framing_type=payload.framing_type,
            is_self_portrait_attested=True,
            validation_status="pending_upload",
            metadata_json={"source_kind": "user_original_upload"},
        )
        db.add(profile)
        await db.flush()

        for c in payload.consents:
            db.add(
                ConsentRecord(
                    user_id=user_id,
                    consent_type=c.consent_type,
                    policy_version=c.policy_version,
                    granted=c.granted,
                    granted_at=now,
                )
            )

        db.add(
            AuditLog(
                actor_user_hash=security.hash_actor_id(user_id),
                event_type="profile.created",
                resource_type="person_profile",
                resource_id=profile.id,
                outcome="success",
                metadata_json={"framing_type": payload.framing_type},
            )
        )
        await db.commit()
        await db.refresh(profile)
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("profile_create_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Profile database unavailable.",
            retryable=True,
        ) from exc

    return await _serialize_profile(
        profile, active_repr=None, storage=storage, settings=settings
    )


async def get_profile(
    *,
    profile_id: UUID,
    user_id: UUID,
    db: AsyncSession,
    storage: ObjectStoragePort,
    settings: Settings,
) -> ProfileSummaryOut:
    """Fetch a user-owned profile or built-in sample model (404 on unowned)."""
    try:
        profile = (
            await db.execute(
                select(PersonProfile).where(
                    PersonProfile.id == profile_id,
                    PersonProfile.deleted_at.is_(None),
                    or_(
                        PersonProfile.user_id == user_id,
                        PersonProfile.is_sample_model.is_(True),
                    ),
                )
            )
        ).scalar_one_or_none()
        if profile is None:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="NOT_FOUND",
                message="Profile was not found.",
            )
        repr_map = await _fetch_active_repr_map(db, [profile.id])
        active_repr = repr_map.get(profile.id)
        db.expunge(profile)
        if active_repr is not None:
            db.expunge(active_repr)
        await db.rollback()
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("profile_get_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Profile database unavailable.",
            retryable=True,
        ) from exc

    return await _serialize_profile(
        profile, active_repr=active_repr, storage=storage, settings=settings
    )


async def update_profile(
    *,
    profile_id: UUID,
    user_id: UUID,
    payload: UpdateProfileRequest,
    db: AsyncSession,
    security: SecurityManager,
    storage: ObjectStoragePort,
    settings: Settings,
) -> ProfileSummaryOut:
    """Rename a user-owned profile (403 on sample models, 404 on unowned)."""
    now = datetime.now(UTC)
    try:
        profile = (
            await db.execute(
                select(PersonProfile)
                .where(PersonProfile.id == profile_id, PersonProfile.deleted_at.is_(None))
                .with_for_update()
            )
        ).scalar_one_or_none()

        if profile is None or (not profile.is_sample_model and profile.user_id != user_id):
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="NOT_FOUND",
                message="Profile was not found.",
            )
        if profile.is_sample_model:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=403,
                code="SAMPLE_MODEL_READ_ONLY",
                message="Built-in studio sample models cannot be modified.",
            )

        profile.name = payload.name
        profile.updated_at = now
        db.add(
            AuditLog(
                actor_user_hash=security.hash_actor_id(user_id),
                event_type="profile.updated",
                resource_type="person_profile",
                resource_id=profile.id,
                outcome="success",
            )
        )
        await db.commit()
        await db.refresh(profile)
        repr_map = await _fetch_active_repr_map(db, [profile.id])
        active_repr = repr_map.get(profile.id)
        db.expunge(profile)
        if active_repr is not None:
            db.expunge(active_repr)
        await db.rollback()
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("profile_update_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Profile database unavailable.",
            retryable=True,
        ) from exc

    return await _serialize_profile(
        profile, active_repr=active_repr, storage=storage, settings=settings
    )


async def create_profile_upload_ticket(
    *,
    profile_id: UUID,
    user_id: UUID,
    payload: UploadUrlRequest,
    db: AsyncSession,
    storage: ObjectStoragePort,
    settings: Settings,
) -> UploadUrlResponse:
    """Bind a 5-min staging upload ticket and issue SigV4 pre-signed PUT URL."""
    if (
        payload.byte_size < settings.profile_upload_min_bytes
        or payload.byte_size > settings.profile_upload_max_bytes
    ):
        raise FitMirrorAPIError(
            status_code=422,
            code="INVALID_UPLOAD_PARAMS",
            message="Upload byte_size must be between 1 KB and 15 MB.",
        )

    upload_id = uuid4()
    staging_key = staging_upload_key(user_id, upload_id)

    try:
        profile = (
            await db.execute(
                select(PersonProfile)
                .where(PersonProfile.id == profile_id, PersonProfile.deleted_at.is_(None))
                .with_for_update()
            )
        ).scalar_one_or_none()

        if profile is None or (not profile.is_sample_model and profile.user_id != user_id):
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="NOT_FOUND",
                message="Profile was not found.",
            )
        if profile.is_sample_model:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=403,
                code="SAMPLE_MODEL_READ_ONLY",
                message="Built-in studio sample models cannot accept photo uploads.",
            )

        presign = await storage.create_presigned_put(
            staging_key,
            owner_user_id=user_id,
            content_type=payload.content_type,
            content_length=payload.byte_size,
            sha256_base64=payload.sha256_base64,
            expires_seconds=settings.profile_upload_ticket_ttl_seconds,
        )

        profile.pending_upload_id = upload_id
        profile.pending_upload_sha256 = payload.sha256_base64
        profile.pending_upload_expires_at = presign.expires_at
        profile.updated_at = datetime.now(UTC)
        await db.commit()
    except FitMirrorAPIError:
        raise
    except ObjectStorageError as exc:
        await db.rollback()
        raise FitMirrorAPIError(
            status_code=503 if exc.retryable else 422,
            code="SERVICE_UNAVAILABLE" if exc.retryable else "INVALID_UPLOAD_PARAMS",
            message=exc.message,
            retryable=exc.retryable,
        ) from exc
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("profile_upload_ticket_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Profile upload service unavailable.",
            retryable=True,
        ) from exc

    return UploadUrlResponse(
        upload_id=upload_id,
        upload_url=presign.url,
        required_headers=presign.required_headers,
        expires_at=presign.expires_at,
    )


async def confirm_profile_upload(
    *,
    profile_id: UUID,
    user_id: UUID,
    payload: ConfirmUploadRequest,
    db: AsyncSession,
    storage: ObjectStoragePort,
    dispatcher: JobDispatcher,
    security: SecurityManager,
    settings: Settings,
) -> ConfirmUploadResponse:
    """Verify ticket ownership/expiry and S3 HeadObject, clear ticket, and dispatch Taskiq."""
    now = datetime.now(UTC)
    staging_key = staging_upload_key(user_id, payload.upload_id)

    try:
        profile = (
            await db.execute(
                select(PersonProfile)
                .where(PersonProfile.id == profile_id, PersonProfile.deleted_at.is_(None))
                .with_for_update()
            )
        ).scalar_one_or_none()

        if profile is None or (not profile.is_sample_model and profile.user_id != user_id):
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="NOT_FOUND",
                message="Profile was not found.",
            )
        if profile.is_sample_model:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=403,
                code="SAMPLE_MODEL_READ_ONLY",
                message="Built-in studio sample models cannot accept photo uploads.",
            )

        if (
            profile.pending_upload_id is None
            or profile.pending_upload_id != payload.upload_id
            or profile.pending_upload_expires_at is None
            or profile.pending_upload_expires_at <= now
        ):
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=409,
                code="UPLOAD_TICKET_MISMATCH_OR_EXPIRED",
                message="Upload ticket is invalid, expired, or already consumed.",
            )

        expected_sha256 = profile.pending_upload_sha256

        # Synchronous S3 HeadObject verification
        try:
            head = await storage.head_object(staging_key, owner_user_id=user_id)
        except ObjectStorageError as exc:
            await db.rollback()
            if exc.code == "OBJECT_NOT_FOUND":
                raise FitMirrorAPIError(
                    status_code=409,
                    code="STAGING_OBJECT_NOT_FOUND",
                    message="Uploaded file was not found in staging storage.",
                ) from exc
            raise FitMirrorAPIError(
                status_code=503 if exc.retryable else 409,
                code="SERVICE_UNAVAILABLE" if exc.retryable else exc.code,
                message=exc.message,
                retryable=exc.retryable,
            ) from exc

        if (
            head.content_length < settings.profile_upload_min_bytes
            or head.content_length > settings.profile_upload_max_bytes
        ):
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=413,
                code="PAYLOAD_TOO_LARGE",
                message="Uploaded file size falls outside allowed 1 KB - 15 MB bounds.",
            )

        if expected_sha256 is not None and head.sha256_base64 != expected_sha256:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=409,
                code="UPLOAD_CHECKSUM_MISMATCH",
                message="Uploaded object SHA-256 checksum does not match registered digest.",
            )

        # Atomically consume ticket and transition status -> 'validating'
        profile.pending_upload_id = None
        profile.pending_upload_sha256 = None
        profile.pending_upload_expires_at = None
        profile.validation_status = "validating"
        profile.rejection_code = None
        profile.rejection_message = None
        profile.metadata_json = {
            **(profile.metadata_json or {}),
            "source_kind": "user_original_upload",
            "last_confirmed_upload_id": str(payload.upload_id),
            "last_confirmed_at": now.isoformat(),
        }
        profile.updated_at = now

        db.add(
            AuditLog(
                actor_user_hash=security.hash_actor_id(user_id),
                event_type="profile.upload.confirmed",
                resource_type="person_profile",
                resource_id=profile.id,
                outcome="success",
                metadata_json={"byte_size": head.content_length},
            )
        )
        await db.commit()
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("profile_confirm_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Profile confirmation service unavailable.",
            retryable=True,
        ) from exc

    # Enqueue Taskiq validation job AFTER ACID commit; defer cleanly on broker failure
    try:
        await dispatcher.enqueue_person_validation(profile_id, str(payload.upload_id))
    except (JobDispatchError, Exception) as exc:
        logger.warning(
            "profile_validation_dispatch_deferred",
            profile_id=str(profile_id),
            error_type=type(exc).__name__,
        )

    return ConfirmUploadResponse(
        profile_id=profile_id,
        validation_status="validating",
        poll_url=f"{settings.api_v1_prefix}/profiles/{profile_id}/validation-status",
    )


async def get_profile_validation_status(
    *,
    profile_id: UUID,
    user_id: UUID,
    db: AsyncSession,
) -> ValidationStatusResponse:
    """Poll validation gate outcome for owner profile or sample model."""
    try:
        profile = (
            await db.execute(
                select(PersonProfile).where(
                    PersonProfile.id == profile_id,
                    PersonProfile.deleted_at.is_(None),
                    or_(
                        PersonProfile.user_id == user_id,
                        PersonProfile.is_sample_model.is_(True),
                    ),
                )
            )
        ).scalar_one_or_none()
        if profile is None:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="NOT_FOUND",
                message="Profile was not found.",
            )
        repr_map = await _fetch_active_repr_map(db, [profile.id])
        active_repr = repr_map.get(profile.id)
        res = ValidationStatusResponse(
            profile_id=profile.id,
            validation_status=profile.validation_status,
            active_repr_id=active_repr.id if active_repr is not None else None,
            rejection_code=profile.rejection_code,
            rejection_message=profile.rejection_message,
        )
        await db.rollback()
        return res
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("profile_status_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Profile status service unavailable.",
            retryable=True,
        ) from exc


async def request_profile_deletion(
    *,
    profile_id: UUID,
    user_id: UUID,
    db: AsyncSession,
    security: SecurityManager,
    dispatcher: JobDispatcher | None,
    settings: Settings,
) -> ProfileDeletionReceiptResponse:
    """Execute T=0 immediate revocation on profile and enqueue 72h purge worker."""

    async def _t0_profile_del(_: int) -> ProfileDeletionReceiptResponse:
        now = datetime.now(UTC)
        sla_deadline = now + timedelta(hours=settings.deletion_sla_hours)

        profile = (
            await db.execute(
                select(PersonProfile)
                .where(PersonProfile.id == profile_id, PersonProfile.deleted_at.is_(None))
                .with_for_update()
            )
        ).scalar_one_or_none()

        if profile is None or (not profile.is_sample_model and profile.user_id != user_id):
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=404,
                code="NOT_FOUND",
                message="Profile was not found.",
            )
        if profile.is_sample_model:
            await db.rollback()
            raise FitMirrorAPIError(
                status_code=403,
                code="SAMPLE_MODEL_READ_ONLY",
                message="Built-in studio sample models cannot be deleted.",
            )

        keys: list[str] = []
        if profile.original_s3_key:
            keys.append(profile.original_s3_key)
        if profile.pending_upload_id:
            keys.append(staging_upload_key(user_id, profile.pending_upload_id))

        repr_rows = (
            await db.execute(
                select(
                    PersonRepresentation.canonical_s3_key,
                    PersonRepresentation.canonical_alt_s3_key,
                    PersonRepresentation.pose_keypoints_s3_key,
                    PersonRepresentation.silhouette_mask_s3_key,
                    PersonRepresentation.face_mask_s3_key,
                ).where(PersonRepresentation.person_profile_id == profile_id)
            )
        ).all()
        for row in repr_rows:
            keys.extend(str(col) for col in row if col)

        await db.execute(
            update(PersonProfile)
            .where(PersonProfile.id == profile_id)
            .values(
                deleted_at=now,
                pending_upload_id=None,
                pending_upload_sha256=None,
                pending_upload_expires_at=None,
                updated_at=now,
            )
        )

        actor_hash = security.hash_actor_id(user_id)
        del_req = DeletionRequest(
            user_id=user_id,
            actor_user_hash=actor_hash,
            target_type="person_profile",
            target_id=profile_id,
            s3_keys_to_purge=sorted(set(keys)),
            status="pending",
            requested_at=now,
            sla_deadline_at=sla_deadline,
        )
        db.add(del_req)
        await db.flush()

        db.add(
            AuditLog(
                actor_user_hash=actor_hash,
                event_type="profile.deletion.requested",
                resource_type="deletion_request",
                resource_id=del_req.id,
                outcome="success",
                metadata_json={"profile_id": str(profile_id), "s3_key_count": len(set(keys))},
            )
        )
        await db.commit()
        return ProfileDeletionReceiptResponse(
            deletion_request_id=del_req.id,
            target_type=del_req.target_type,
            status=del_req.status,
            sla_deadline_at=del_req.sla_deadline_at,
        )

    try:
        receipt = await run_with_deadlock_retry(db, _t0_profile_del)
    except FitMirrorAPIError:
        raise
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        await db.rollback()
        logger.error("profile_deletion_postgres_unavailable", error_type=type(exc).__name__)
        raise FitMirrorAPIError(
            status_code=503,
            code="SERVICE_UNAVAILABLE",
            message="Profile deletion database unavailable.",
            retryable=True,
        ) from exc

    if dispatcher is not None:
        try:
            await dispatcher.enqueue_deletion_purge(receipt.deletion_request_id)
        except (JobDispatchError, Exception) as exc:
            logger.warning(
                "profile_deletion_dispatch_deferred_to_sweep",
                deletion_request_id=str(receipt.deletion_request_id),
                error_type=type(exc).__name__,
            )

    return receipt
