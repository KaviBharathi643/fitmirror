"""Port interfaces (hexagonal boundaries) decoupling domain services from infra SDKs."""

from app.ports.job_dispatcher import JobDispatcher, JobDispatchError, QueueNames
from app.ports.object_storage import (
    BatchDeleteResult,
    DeleteFailureItem,
    ObjectMetadata,
    ObjectStorageError,
    ObjectStoragePort,
    PresignedUrlResult,
    assert_user_owns_key,
    garment_asset_key,
    profile_original_key,
    profile_repr_key,
    saved_outfit_key,
    staging_upload_key,
    unsaved_preview_key,
)

__all__ = [
    "BatchDeleteResult",
    "DeleteFailureItem",
    "JobDispatchError",
    "JobDispatcher",
    "ObjectMetadata",
    "ObjectStorageError",
    "ObjectStoragePort",
    "PresignedUrlResult",
    "QueueNames",
    "assert_user_owns_key",
    "garment_asset_key",
    "profile_original_key",
    "profile_repr_key",
    "saved_outfit_key",
    "staging_upload_key",
    "unsaved_preview_key",
]
