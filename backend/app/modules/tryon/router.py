"""REST endpoints for /api/v1/tryon asynchronous generation, cache, cancel & export."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response, status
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
from app.modules.tryon.schemas import (
    CreateTryOnJobRequest,
    TryOnExportUrlOut,
    TryOnJobOut,
    TryOnResultOut,
)
from app.modules.tryon.service import (
    cancel_tryon_job,
    create_tryon_job,
    get_tryon_job,
    get_tryon_result,
    get_tryon_result_export_url,
    regenerate_tryon_job,
)
from app.ports.job_dispatcher import JobDispatcher
from app.ports.object_storage import ObjectStoragePort

router = APIRouter(prefix="/tryon", tags=["tryon"])


@router.post(
    "/jobs",
    response_model=TryOnJobOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def post_tryon_job(
    payload: CreateTryOnJobRequest,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    dispatcher: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> TryOnJobOut:
    """Create or replay a single upper-body virtual try-on generation job."""
    job_out, replayed = await create_tryon_job(
        user_id=current_user.id,
        payload=payload,
        idempotency_key=idempotency_key,
        db=db,
        security=security,
        storage=storage,
        dispatcher=dispatcher,
        settings=settings,
    )
    if replayed:
        response.headers["X-Idempotency-Replayed"] = "true"
    if job_out.cache_hit or job_out.status in ("succeeded", "failed", "timed_out", "cancelled"):
        response.status_code = status.HTTP_200_OK
    else:
        response.status_code = status.HTTP_202_ACCEPTED
    return job_out


@router.get(
    "/jobs/{job_id}",
    response_model=TryOnJobOut,
    status_code=status.HTTP_200_OK,
)
async def get_tryon_job_detail(
    job_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> TryOnJobOut:
    """Poll status and signed preview URL for a try-on job."""
    return await get_tryon_job(
        job_id=job_id,
        user_id=current_user.id,
        db=db,
        storage=storage,
        settings=settings,
    )


@router.post(
    "/jobs/{job_id}/regenerate",
    response_model=TryOnJobOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def post_regenerate_tryon_job(
    job_id: UUID,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    dispatcher: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> TryOnJobOut:
    """Manually regenerate an existing try-on job bypassing the cache."""
    job_out, replayed = await regenerate_tryon_job(
        source_job_id=job_id,
        user_id=current_user.id,
        idempotency_key=idempotency_key,
        db=db,
        security=security,
        storage=storage,
        dispatcher=dispatcher,
        settings=settings,
    )
    if replayed:
        response.headers["X-Idempotency-Replayed"] = "true"
        if job_out.status in ("succeeded", "failed", "timed_out", "cancelled"):
            response.status_code = status.HTTP_200_OK
    return job_out


@router.post(
    "/jobs/{job_id}/cancel",
    response_model=TryOnJobOut,
    status_code=status.HTTP_200_OK,
)
async def post_cancel_tryon_job(
    job_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> TryOnJobOut:
    """Cancel a queued try-on job before worker execution begins."""
    return await cancel_tryon_job(
        job_id=job_id,
        user_id=current_user.id,
        db=db,
        security=security,
        storage=storage,
        settings=settings,
    )


@router.get(
    "/results/{result_id}",
    response_model=TryOnResultOut,
    status_code=status.HTTP_200_OK,
)
async def get_tryon_result_detail(
    result_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> TryOnResultOut:
    """Fetch signed preview metadata for a non-expired try-on result."""
    return await get_tryon_result(
        result_id=result_id,
        user_id=current_user.id,
        db=db,
        storage=storage,
        settings=settings,
    )


@router.get(
    "/results/{result_id}/export-url",
    response_model=TryOnExportUrlOut,
    status_code=status.HTTP_200_OK,
)
async def get_tryon_result_export(
    result_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> TryOnExportUrlOut:
    """Issue short-lived download attachment URL for a try-on result."""
    return await get_tryon_result_export_url(
        result_id=result_id,
        user_id=current_user.id,
        db=db,
        storage=storage,
        settings=settings,
    )
