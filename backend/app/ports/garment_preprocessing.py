"""Port interfaces for garment segmentation, extraction, and classification (TQ-004/TQ-007)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class ExtractedGarmentArtifacts:
    """Clean isolated garment outputs produced by Grounded-SAM-2 / BiRefNet / Florence-2."""

    isolated_clean_webp_bytes: bytes
    segmentation_mask_png_bytes: bytes
    thumbnail_webp_bytes: bytes
    mask_iou_or_conf: float
    predicted_category: str
    predicted_subcategory: str
    predicted_attrs: dict[str, Any] = field(default_factory=dict)
    needs_confirmation: bool = True


class ExtractionModelUnavailableError(Exception):
    """Raised when Grounded-SAM-2/BiRefNet/Florence-2/SigLIP2 weights are unavailable."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.code = "EXTRACTION_MODEL_UNAVAILABLE"
        self.message = message


@runtime_checkable
class GarmentExtractionPort(Protocol):
    """Port isolating garment worker from Grounded-SAM-2 / BiRefNet / Florence-2 runtimes."""

    async def extract(
        self,
        *,
        rgb_image: Any,
        sanitized_original_bytes: bytes,
        crop_bbox: list[float] | None,
    ) -> ExtractedGarmentArtifacts: ...
