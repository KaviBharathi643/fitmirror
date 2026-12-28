"""REST endpoints for /api/v1/wardrobe management."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import SecurityManager
from app.models.auth import User
from app.modules.auth.dependencies import (
    get_app_settings,
    get_current_user,
    get_db_session,
    get_security_manager,
    get_storage_port,
)
from app.modules.garments.schemas import GarmentCategory
from app.modules.wardrobe.schemas import WardrobeItemOut, WardrobeListResponse
from app.modules.wardrobe.service import (
    add_to_wardrobe,
    list_wardrobe_items,
    remove_from_wardrobe,
)
from app.ports.object_storage import ObjectStoragePort

router = APIRouter(prefix="/wardrobe", tags=["wardrobe"])


@router.get(
    "",
    response_model=WardrobeListResponse,
    status_code=status.HTTP_200_OK,
)
async def get_wardrobe(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    q: str | None = None,
    category: GarmentCategory | None = None,
    color: str | None = None,
    tryon_supported: bool | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> WardrobeListResponse:
    """List pinned catalog and user-owned garments in My Wardrobe."""
    return await list_wardrobe_items(
        user_id=current_user.id,
        q=q,
        category=category,
        color=color,
        tryon_supported=tryon_supported,
        cursor=cursor,
        limit=limit,
        db=db,
        storage=storage,
        settings=settings,
    )


@router.put(
    "/{garment_id}",
    response_model=WardrobeItemOut,
    status_code=status.HTTP_200_OK,
)
async def put_wardrobe_item(
    garment_id: UUID,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> WardrobeItemOut:
    """Idempotently pin a catalog or user-owned garment into My Wardrobe."""
    item, created = await add_to_wardrobe(
        user_id=current_user.id,
        garment_id=garment_id,
        db=db,
        security=security,
        storage=storage,
        settings=settings,
    )
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return item


@router.delete(
    "/{garment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_wardrobe_item(
    garment_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
) -> None:
    """Idempotently remove a garment pin from My Wardrobe."""
    await remove_from_wardrobe(
        user_id=current_user.id,
        garment_id=garment_id,
        db=db,
        security=security,
    )
