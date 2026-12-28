"""REST endpoints for /api/v1/users/me and /api/v1/deletions/{deletion_id}."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import SecurityManager
from app.models.auth import User
from app.modules.auth.dependencies import (
    get_current_user,
    get_db_session,
    get_job_dispatcher,
    get_security_manager,
)
from app.modules.users.schemas import (
    DeletionReceiptResponse,
    DeletionStatusResponse,
    UpdateUserMeRequest,
    UserMeResponse,
)
from app.modules.users.service import (
    get_deletion_status,
    get_user_me,
    request_account_deletion,
    update_user_me,
)
from app.ports.job_dispatcher import JobDispatcher

router = APIRouter(tags=["users"])


@router.get(
    "/users/me",
    response_model=UserMeResponse,
    status_code=status.HTTP_200_OK,
)
async def read_users_me(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> UserMeResponse:
    """Retrieve authenticated user profile, UI preferences, and active entity counts."""
    return await get_user_me(user_id=current_user.id, db=db)


@router.patch(
    "/users/me",
    response_model=UserMeResponse,
    status_code=status.HTTP_200_OK,
)
async def patch_users_me(
    payload: UpdateUserMeRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
) -> UserMeResponse:
    """Update authenticated user's display name and preferences."""
    return await update_user_me(
        user_id=current_user.id,
        payload=payload,
        db=db,
        security=security,
    )


@router.delete(
    "/users/me",
    response_model=DeletionReceiptResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def delete_users_me(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    dispatcher: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
) -> DeletionReceiptResponse:
    """Trigger immediate token revocation and schedule 72-hour permanent account purge."""
    return await request_account_deletion(
        user_id=current_user.id,
        db=db,
        security=security,
        dispatcher=dispatcher,
    )


@router.get(
    "/deletions/{deletion_id}",
    response_model=DeletionStatusResponse,
    status_code=status.HTTP_200_OK,
)
async def read_deletion_status(
    deletion_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> DeletionStatusResponse:
    """Retrieve deletion SLA status scoped strictly to the owning user."""
    return await get_deletion_status(
        deletion_id=deletion_id,
        user_id=current_user.id,
        db=db,
    )
