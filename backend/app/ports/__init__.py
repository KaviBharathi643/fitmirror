"""Port interfaces (hexagonal boundaries) decoupling domain services from infra SDKs."""

from app.ports.garment_preprocessing import (
    ExtractedGarmentArtifacts,
    ExtractionModelUnavailableError,
    GarmentExtractionPort,
)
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
from app.ports.person_preprocessing import (
    ExtractedRepresentationArtifacts,
    PersonValidationBackend,
    PersonValidationOutcome,
    RepresentationExtractorPort,
    RepresentationModelUnavailableError,
)

__all__ = [
    "BatchDeleteResult",
    "DeleteFailureItem",
    "ExtractedGarmentArtifacts",
    "ExtractedRepresentationArtifacts",
    "ExtractionModelUnavailableError",
    "GarmentExtractionPort",
    "JobDispatchError",
    "JobDispatcher",
    "ObjectMetadata",
    "ObjectStorageError",
    "ObjectStoragePort",
    "PersonValidationBackend",
    "PersonValidationOutcome",
    "PresignedUrlResult",
    "QueueNames",
    "RepresentationExtractorPort",
    "RepresentationModelUnavailableError",
    "assert_user_owns_key",
    "garment_asset_key",
    "profile_original_key",
    "profile_repr_key",
    "saved_outfit_key",
    "staging_upload_key",
    "unsaved_preview_key",
]
