"""Versioned, typed threshold calibration profiles for M2.1 validation and garment extraction."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from app.core.config import Settings


class CalibrationProvenance(BaseModel):
    """Documents whether thresholds are uncalibrated baselines or backed by real evaluation."""

    profile_name: str = "uncalibrated-m1-baseline"
    version: str = "1.0.0"
    status: Literal["uncalibrated_default", "empirically_calibrated"] = "uncalibrated_default"
    dataset_manifest_id: str | None = None
    evidence_summary: str = (
        "Initial baseline defaults pending M2.1 TQ-006 / TQ-007 consented corpus calibration."
    )
    calibrated_at: str | None = None


class PersonValidationThresholds(BaseModel):
    """Typed person upload gate thresholds with explicit physical/statistical units."""

    min_short_edge_px: int = Field(
        default=512,
        ge=128,
        description="Minimum image short side length in pixels (AI_ENGINE_SPEC.md §2).",
    )
    blur_variance_min: float = Field(
        default=40.0,
        ge=0.0,
        description="Minimum OpenCV Laplacian variance indicating sharp focus.",
    )
    brightness_min: float = Field(
        default=25.0,
        ge=0.0,
        le=255.0,
        description="Minimum 8-bit grayscale mean luma (0-255).",
    )
    brightness_max: float = Field(
        default=240.0,
        ge=0.0,
        le=255.0,
        description="Maximum 8-bit grayscale mean luma (0-255).",
    )
    dark_pixel_cutoff: int = Field(
        default=15,
        ge=0,
        le=255,
        description="Grayscale value below which pixels count as crushed-dark shadows.",
    )
    dark_pixel_max_ratio: float = Field(
        default=0.75,
        ge=0.0,
        le=1.0,
        description="Maximum fraction of pixels allowed below dark_pixel_cutoff.",
    )
    bright_pixel_cutoff: int = Field(
        default=245,
        ge=0,
        le=255,
        description="Grayscale value above which pixels count as clipped highlights.",
    )
    bright_pixel_max_ratio: float = Field(
        default=0.80,
        ge=0.0,
        le=1.0,
        description="Maximum fraction of pixels allowed above bright_pixel_cutoff.",
    )
    yunet_score_threshold: float = Field(
        default=0.75,
        ge=0.0,
        le=1.0,
        description="YuNet face detector confidence cutoff (0-1).",
    )
    yunet_nms_threshold: float = Field(
        default=0.30,
        ge=0.0,
        le=1.0,
        description="YuNet face non-maximum suppression IoU cutoff (0-1).",
    )
    haar_scale_factor: float = Field(
        default=1.1,
        gt=1.0,
        le=2.0,
        description="Haar cascade multi-scale pyramid step ratio.",
    )
    haar_min_neighbors: int = Field(
        default=5,
        ge=1,
        description="Haar cascade minimum neighbor rectangles per candidate face.",
    )
    haar_min_face_px: int = Field(
        default=48,
        ge=16,
        description="Minimum square face bbox size in pixels for Haar cascade fallback.",
    )
    upper_body_min_below_face_ratio: float = Field(
        default=0.25,
        ge=0.0,
        le=0.9,
        description="Min frame-height fraction below face bbox required for upper_body framing.",
    )
    full_body_min_below_face_ratio: float = Field(
        default=0.45,
        ge=0.0,
        le=0.95,
        description="Minimum image-height fraction below face bbox required for full_body framing.",
    )
    max_face_height_ratio: float = Field(
        default=0.60,
        gt=0.0,
        le=1.0,
        description="Maximum face height as fraction of total frame height before crop rejection.",
    )
    hog_max_dimension_px: int = Field(
        default=512,
        ge=128,
        description="Longest edge resize limit before HOG multi-person heuristic scan (px).",
    )
    pose_min_landmark_visibility: float = Field(
        default=0.45,
        ge=0.0,
        le=1.0,
        description="Minimum pose landmark visibility score (0-1) to trust shoulder/wrist checks.",
    )
    crossed_arm_wrist_midline_margin: float = Field(
        default=0.03,
        ge=0.0,
        le=0.5,
        description="Normalized torso-x crossing margin indicating crossed forearms over chest.",
    )
    mirror_selfie_max_torso_occlusion_ratio: float = Field(
        default=0.35,
        ge=0.0,
        le=1.0,
        description="Max fraction of upper chest bbox occluded by phone/hand in mirror selfies.",
    )


class GarmentExtractionThresholds(BaseModel):
    """Typed garment segmentation & confirmation gate thresholds (AI_ENGINE_SPEC.md §4.1)."""

    min_short_edge_px: int = Field(
        default=256,
        ge=64,
        description="Minimum garment image short side length in pixels.",
    )
    min_mask_area_ratio: float = Field(
        default=0.08,
        ge=0.0,
        le=1.0,
        description="Minimum foreground mask area relative to image area (below triggers confirm).",
    )
    max_mask_area_ratio: float = Field(
        default=0.75,
        ge=0.0,
        le=1.0,
        description="Maximum foreground mask area relative to image area (above triggers confirm).",
    )
    confirmation_confidence_threshold: float = Field(
        default=0.78,
        ge=0.0,
        le=1.0,
        description="Min isolation confidence below which user confirmation is forced.",
    )
    auto_accept_confidence_threshold: float = Field(
        default=0.90,
        ge=0.0,
        le=1.0,
        description="Minimum confidence to skip extra ambiguity flags on model-worn photos.",
    )
    max_mask_fragments: int = Field(
        default=3,
        ge=1,
        description="Maximum disconnected foreground mask components allowed without review.",
    )


class CalibrationProfile(BaseModel):
    """Top-level versioned configuration profile for preprocessing & extraction gates."""

    provenance: CalibrationProvenance = Field(default_factory=CalibrationProvenance)
    person_validation: PersonValidationThresholds = Field(
        default_factory=PersonValidationThresholds
    )
    garment_extraction: GarmentExtractionThresholds = Field(
        default_factory=GarmentExtractionThresholds
    )


def default_calibration_profile() -> CalibrationProfile:
    """Return uncalibrated M1 baseline defaults matching AI_ENGINE_SPEC proposals."""
    return CalibrationProfile()


def load_calibration_profile_file(path: str | Path) -> CalibrationProfile:
    """Load and validate a versioned JSON calibration profile from disk."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return CalibrationProfile.model_validate(raw)


def save_calibration_profile_file(profile: CalibrationProfile, path: str | Path) -> Path:
    """Persist a validated JSON calibration profile atomically to disk."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(profile.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return target


def resolve_calibration_profile(settings: Settings) -> CalibrationProfile:
    """Resolve active CalibrationProfile from JSON file if set, applying Setting overrides."""
    profile = (
        load_calibration_profile_file(settings.calibration_profile_path)
        if settings.calibration_profile_path
        else default_calibration_profile()
    )

    person_updates: dict[str, int | float] = {}
    default_person = PersonValidationThresholds()
    if settings.image_min_short_edge_px != default_person.min_short_edge_px:
        person_updates["min_short_edge_px"] = settings.image_min_short_edge_px
    if settings.image_blur_variance_min != default_person.blur_variance_min:
        person_updates["blur_variance_min"] = settings.image_blur_variance_min
    if settings.image_brightness_min != default_person.brightness_min:
        person_updates["brightness_min"] = settings.image_brightness_min
    if settings.image_brightness_max != default_person.brightness_max:
        person_updates["brightness_max"] = settings.image_brightness_max

    garment_updates: dict[str, int | float] = {}
    default_garment = GarmentExtractionThresholds()
    if settings.garment_image_min_short_edge_px != default_garment.min_short_edge_px:
        garment_updates["min_short_edge_px"] = settings.garment_image_min_short_edge_px

    if person_updates or garment_updates:
        profile = profile.model_copy(
            update={
                "person_validation": profile.person_validation.model_copy(update=person_updates),
                "garment_extraction": profile.garment_extraction.model_copy(
                    update=garment_updates
                ),
            }
        )
    return profile
