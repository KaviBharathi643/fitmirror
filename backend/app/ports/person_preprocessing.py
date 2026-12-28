"""Port interfaces for person image validation and representation extraction (TQ-004/TQ-006)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class PersonValidationOutcome:
    """Outcome of person validation gates (AI_ENGINE_SPEC.md §2)."""

    passed: bool
    rejection_code: str | None = None
    rejection_message: str | None = None
    face_count: int = 0
    person_count: int = 0
    is_front_facing: bool = False
    required_body_visible: bool = False
    arms_clear: bool = False
    blur_score: float = 0.0
    brightness_mean: float = 0.0
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ExtractedRepresentationArtifacts:
    """Versioned representation binaries & geometric metadata (AI_ENGINE_SPEC.md §3.1)."""

    canonical_webp_bytes: bytes
    pose_keypoints_json: dict[str, Any]
    silhouette_mask_png_bytes: bytes
    torso_bbox_json: dict[str, Any]
    canonical_alt_webp_bytes: bytes | None = None
    face_mask_png_bytes: bytes | None = None


class RepresentationModelUnavailableError(Exception):
    """Raised when approved external ML weights (DWPose/BiRefNet/NSFW) are not available."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.code = "REPR_MODEL_UNAVAILABLE"
        self.message = message


@runtime_checkable
class PersonValidationBackend(Protocol):
    """Pluggable face, pose, body visibility, and safety gate backend."""

    async def evaluate(
        self,
        *,
        rgb_image: Any,
        framing_type: Literal["upper_body", "full_body"],
    ) -> PersonValidationOutcome: ...


@runtime_checkable
class RepresentationExtractorPort(Protocol):
    """Pluggable extractor producing garment-agnostic DWPose keypoints and BiRefNet masks."""

    async def extract(
        self,
        *,
        rgb_image: Any,
        canonical_webp_bytes: bytes,
        framing_type: Literal["upper_body", "full_body"],
    ) -> ExtractedRepresentationArtifacts: ...
