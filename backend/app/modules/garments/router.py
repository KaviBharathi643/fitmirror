"""REST endpoints for /api/v1/garments catalog, uploads, SSRF-safe URL import, and CRUD."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.rate_limit import extract_client_ip
from app.core.security import SecurityManager
from app.models.auth import User
from app.modules.auth.dependencies import (
    get_app_settings,
    get_current_user,
    get_db_session,
    get_job_dispatcher,
    get_redis_client,
    get_security_manager,
    get_storage_port,
)
from app.modules.garments.schemas import (
    ConfirmClassificationRequest,
    ConfirmGarmentUploadRequest,
    ConfirmGarmentUploadResponse,
    GarmentCategory,
    GarmentDeletionReceiptResponse,
    GarmentListResponse,
    GarmentScope,
    GarmentSort,
    GarmentSummaryOut,
    GarmentUploadUrlRequest,
    GarmentUploadUrlResponse,
    ImportGarmentUrlRequest,
    ImportGarmentUrlResponse,
    UpdateGarmentRequest,
)
from app.modules.garments.service import (
    confirm_garment_classification,
    confirm_garment_upload,
    create_garment_upload_ticket,
    get_garment,
    import_garment_url,
    list_garments,
    request_garment_deletion,
    update_garment,
)
from app.modules.garments.ssrf import DnsResolver, SafeHttpClientFactory
from app.ports.job_dispatcher import JobDispatcher
from app.ports.object_storage import ObjectStoragePort

router = APIRouter(prefix="/garments", tags=["garments"])


def get_url_import_dns_resolver(request: Request) -> DnsResolver | None:
    """Resolve optional app-state DNS resolver hook (used for deterministic SSRF tests)."""
    return getattr(request.app.state, "url_import_dns_resolver", None)


def get_url_import_client_factory(request: Request) -> SafeHttpClientFactory | None:
    """Resolve optional app-state IP-pinned HTTP client factory hook for tests."""
    return getattr(request.app.state, "url_import_client_factory", None)


@router.get(
    "",
    response_model=GarmentListResponse,
    status_code=status.HTTP_200_OK,
)
async def get_garments(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    scope: GarmentScope = "all",
    q: str | None = None,
    category: GarmentCategory | None = None,
    subcategory: str | None = None,
    tryon_supported: bool | None = None,
    color: str | None = None,
    source: str | None = None,
    sort: GarmentSort = "newest",
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> GarmentListResponse:
    """List system catalog and user-owned garments with filtering, search, and pagination."""
    return await list_garments(
        user_id=current_user.id,
        scope=scope,
        q=q,
        category=category,
        subcategory=subcategory,
        tryon_supported=tryon_supported,
        color=color,
        source=source,
        sort=sort,
        cursor=cursor,
        limit=limit,
        db=db,
        storage=storage,
        settings=settings,
    )


@router.get(
    "/{garment_id}",
    response_model=GarmentSummaryOut,
    status_code=status.HTTP_200_OK,
)
async def get_garment_detail(
    garment_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> GarmentSummaryOut:
    """Retrieve a single catalog or user-owned garment."""
    return await get_garment(
        garment_id=garment_id,
        user_id=current_user.id,
        db=db,
        storage=storage,
        settings=settings,
    )


@router.post(
    "/upload-url",
    response_model=GarmentUploadUrlResponse,
    status_code=status.HTTP_200_OK,
)
async def post_garment_upload_url(
    payload: GarmentUploadUrlRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> GarmentUploadUrlResponse:
    """Issue a 5-minute presigned PUT ticket for direct browser garment upload."""
    return await create_garment_upload_ticket(
        user_id=current_user.id,
        payload=payload,
        db=db,
        security=security,
        storage=storage,
        settings=settings,
    )


@router.post(
    "/{garment_id}/confirm-upload",
    response_model=ConfirmGarmentUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def post_confirm_garment_upload(
    garment_id: UUID,
    payload: ConfirmGarmentUploadRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    dispatcher: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> ConfirmGarmentUploadResponse:
    """Confirm staged garment upload via HeadObject and start background extraction."""
    return await confirm_garment_upload(
        garment_id=garment_id,
        user_id=current_user.id,
        payload=payload,
        db=db,
        security=security,
        storage=storage,
        dispatcher=dispatcher,
        settings=settings,
    )


@router.post(
    "/import-url",
    response_model=ImportGarmentUrlResponse,
    status_code=status.HTTP_200_OK,
)
async def post_import_garment_url(
    payload: ImportGarmentUrlRequest,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    redis_client: Annotated[Redis, Depends(get_redis_client)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    dns_resolver: Annotated[DnsResolver | None, Depends(get_url_import_dns_resolver)],
    client_factory: Annotated[SafeHttpClientFactory | None, Depends(get_url_import_client_factory)],
) -> ImportGarmentUrlResponse:
    """Inspect a public HTTPS product URL with SSRF protections and manual upload fallback."""
    client_ip = extract_client_ip(request, settings)
    return await import_garment_url(
        user_id=current_user.id,
        client_ip=client_ip,
        payload=payload,
        db=db,
        redis_client=redis_client,
        security=security,
        settings=settings,
        dns_resolver=dns_resolver,
        client_factory=client_factory,
    )


@router.post(
    "/{garment_id}/confirm-classification",
    response_model=GarmentSummaryOut,
    status_code=status.HTTP_200_OK,
)
async def post_confirm_classification(
    garment_id: UUID,
    payload: ConfirmClassificationRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> GarmentSummaryOut:
    """Confirm garment classification with authoritative server V1 try-on support."""
    return await confirm_garment_classification(
        garment_id=garment_id,
        user_id=current_user.id,
        payload=payload,
        db=db,
        security=security,
        storage=storage,
        settings=settings,
    )


@router.patch(
    "/{garment_id}",
    response_model=GarmentSummaryOut,
    status_code=status.HTTP_200_OK,
)
async def patch_garment(
    garment_id: UUID,
    payload: UpdateGarmentRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    storage: Annotated[ObjectStoragePort, Depends(get_storage_port)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> GarmentSummaryOut:
    """Update editable metadata fields on a user-owned garment."""
    return await update_garment(
        garment_id=garment_id,
        user_id=current_user.id,
        payload=payload,
        db=db,
        security=security,
        storage=storage,
        settings=settings,
    )


@router.delete(
    "/{garment_id}",
    response_model=GarmentDeletionReceiptResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def delete_garment(
    garment_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    security: Annotated[SecurityManager, Depends(get_security_manager)],
    dispatcher: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> GarmentDeletionReceiptResponse:
    """Revoke garment access at T=0 and queue 72-hour physical purge."""
    return await request_garment_deletion(
        garment_id=garment_id,
        user_id=current_user.id,
        db=db,
        security=security,
        settings=settings,
        dispatcher=dispatcher,
    )
