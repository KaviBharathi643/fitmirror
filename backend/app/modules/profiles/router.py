"""REST endpoints for /api/v1/profiles management and quarantine upload flow."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import SecurityManager
from app.models.auth import User
from app.modules.auth.dependencies import (
    get_app_settings,
    get_current_user,
    get_db_session,
    get_job_dispatcher,
    get_security_manager,
    get_storage_port,
)
from app.modules.profiles.schemas import (
    ConfirmUploadRequest,
    ConfirmUploadResponse,
    CreateProfileRequest,
    ProfileDeletionReceiptResponse,
    ProfileListResponse,
    ProfileSummaryOut,
    UpdateProfileRequest,
    UploadUrlRequest,
    UploadUrlResponse,
    ValidationStatusResponse,
)
from app.modules.profiles.service import (
    confirm_profile_upload,
    create_profile,
    create_profile_upload_ticket,
    get_profile,
    get_profile_validation_status,
    list_profiles,
    request_profile_deletion,
    update_profile,
)
from app.ports.job_dispatcher import JobDispatcher
from app.ports.object_storage import ObjectStoragePort

router = APIRouter(prefix="/profiles", tags=["profiles"])


@router.get(
    "",
    response_model=ProfileListResponse,
    status_code=status.HTTP_200_OK,
)
async def get_profiles(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    framing_type: Literal["upper_body", "full_body"] | None = None,
    include_samples: bool = True,
) -> ProfileListResponse:
    """List user personal profiles and optional built-in sample models."""
    return await list_profiles(
        user_id=current_user.id,
        cursor=cursor,
        limit=limit,
        framing_type=framing_type,
        include_samples=include_samples,
        db=db,
        storage=storage,
        settings=settings,
    )


@router.post(
    "",
    response_model=ProfileSummaryOut,
    status_code=status.HTTP_201_CREATED,
)
async def post_profile(
    payload: CreateProfileRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> ProfileSummaryOut:
    """Create a named personal profile after recording mandatory consents."""
    return await create_profile(
        user_id=current_user.id,
        payload=payload,
        db=db,
        security=security,
        storage=storage,
        settings=settings,
    )


@router.get(
    "/{profile_id}",
    response_model=ProfileSummaryOut,
    status_code=status.HTTP_200_OK,
)
async def read_profile(
    profile_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> ProfileSummaryOut:
    """Fetch a single owner profile or built-in sample model."""
    return await get_profile(
        profile_id=profile_id,
        user_id=current_user.id,
        db=db,
        storage=storage,
        settings=settings,
    )


@router.patch(
    "/{profile_id}",
    response_model=ProfileSummaryOut,
    status_code=status.HTTP_200_OK,
)
async def patch_profile(
    profile_id: UUID,
    payload: UpdateProfileRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> ProfileSummaryOut:
    """Rename a user-owned profile."""
    return await update_profile(
        profile_id=profile_id,
        user_id=current_user.id,
        payload=payload,
        db=db,
        security=security,
        storage=storage,
        settings=settings,
    )


@router.delete(
    "/{profile_id}",
    response_model=ProfileDeletionReceiptResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def delete_profile(
    profile_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    dispatcher: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> ProfileDeletionReceiptResponse:
    """Trigger immediate T=0 revocation and enqueue 72-hour permanent purge for one profile."""
    return await request_profile_deletion(
        profile_id=profile_id,
        user_id=current_user.id,
        db=db,
        security=security,
        dispatcher=dispatcher,
        settings=settings,
    )


@router.post(
    "/{profile_id}/photo/upload-url",
    response_model=UploadUrlResponse,
    status_code=status.HTTP_200_OK,
)
async def request_photo_upload_url(
    profile_id: UUID,
    payload: UploadUrlRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> UploadUrlResponse:
    """Issue a 5-minute staging pre-signed PUT ticket for direct browser upload."""
    return await create_profile_upload_ticket(
        profile_id=profile_id,
        user_id=current_user.id,
        payload=payload,
        db=db,
        storage=storage,
        settings=settings,
    )


@router.post(
    "/{profile_id}/photo/confirm",
    response_model=ConfirmUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def confirm_photo_upload(
    profile_id: UUID,
    payload: ConfirmUploadRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    dispatcher: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> ConfirmUploadResponse:
    """Verify S3 HeadObject and checksum, consume ticket, and enqueue CPU validation."""
    return await confirm_profile_upload(
        profile_id=profile_id,
        user_id=current_user.id,
        payload=payload,
        db=db,
        storage=storage,
        dispatcher=dispatcher,
        security=security,
        settings=settings,
    )


@router.get(
    "/{profile_id}/validation-status",
    response_model=ValidationStatusResponse,
    status_code=status.HTTP_200_OK,
)
async def read_validation_status(
    profile_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> ValidationStatusResponse:
    """Poll asynchronous sanitization, validation, and representation extraction status."""
    return await get_profile_validation_status(
        profile_id=profile_id,
        user_id=current_user.id,
        db=db,
    )
