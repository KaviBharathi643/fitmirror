"""REST endpoints for /api/v1/outfits saved combinations, comparison & deletion."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response, status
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
from app.modules.outfits.schemas import (
    CreateOutfitRequest,
    OutfitCompareResponse,
    OutfitDeletionReceiptResponse,
    OutfitListResponse,
    OutfitOut,
    UpdateOutfitRequest,
)
from app.modules.outfits.service import (
    compare_outfits,
    create_outfit,
    get_outfit,
    list_outfits,
    request_outfit_deletion,
    update_outfit,
)
from app.ports.job_dispatcher import JobDispatcher
from app.ports.object_storage import ObjectStoragePort

router = APIRouter(prefix="/outfits", tags=["outfits"])


@router.get(
    "",
    response_model=OutfitListResponse,
    status_code=status.HTTP_200_OK,
)
async def get_outfits(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    person_profile_id: UUID | None = None,
    q: str | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> OutfitListResponse:
    """List user's saved outfits with optional profile/search filtering and cursor pagination."""
    return await list_outfits(
        user_id=current_user.id,
        person_profile_id=person_profile_id,
        q=q,
        cursor=cursor,
        limit=limit,
        db=db,
        storage=storage,
        settings=settings,
    )


@router.post(
    "",
    response_model=OutfitOut,
    status_code=status.HTTP_201_CREATED,
)
async def post_outfit(
    payload: CreateOutfitRequest,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> OutfitOut:
    """Promote an unsaved try-on preview permanently to saved/ and create an outfit."""
    outfit_out, created, replayed = await create_outfit(
        user_id=current_user.id,
        payload=payload,
        idempotency_key=idempotency_key,
        db=db,
        security=security,
        storage=storage,
        settings=settings,
    )
    if replayed:
        response.headers["X-Idempotency-Replayed"] = "true"
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return outfit_out


@router.get(
    "/compare",
    response_model=OutfitCompareResponse,
    status_code=status.HTTP_200_OK,
)
async def get_outfits_compare(
    ids: Annotated[str, Query(min_length=1)],
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> OutfitCompareResponse:
    """Compare 1 to 3 owned saved outfits side by side."""
    return await compare_outfits(
        raw_ids=ids,
        user_id=current_user.id,
        db=db,
        storage=storage,
        settings=settings,
    )


@router.get(
    "/{outfit_id}",
    response_model=OutfitOut,
    status_code=status.HTTP_200_OK,
)
async def get_outfit_detail(
    outfit_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> OutfitOut:
    """Retrieve a single saved outfit."""
    return await get_outfit(
        outfit_id=outfit_id,
        user_id=current_user.id,
        db=db,
        storage=storage,
        settings=settings,
    )


@router.patch(
    "/{outfit_id}",
    response_model=OutfitOut,
    status_code=status.HTTP_200_OK,
)
async def patch_outfit(
    outfit_id: UUID,
    payload: UpdateOutfitRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> OutfitOut:
    """Rename or update notes on an owned saved outfit."""
    return await update_outfit(
        outfit_id=outfit_id,
        user_id=current_user.id,
        payload=payload,
        db=db,
        security=security,
        storage=storage,
        settings=settings,
    )


@router.delete(
    "/{outfit_id}",
    response_model=OutfitDeletionReceiptResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def delete_outfit(
    outfit_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    dispatcher: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> OutfitDeletionReceiptResponse:
    """Revoke saved outfit access at T=0 and enqueue 72-hour physical purge."""
    return await request_outfit_deletion(
        outfit_id=outfit_id,
        user_id=current_user.id,
        db=db,
        security=security,
        settings=settings,
        dispatcher=dispatcher,
    )
