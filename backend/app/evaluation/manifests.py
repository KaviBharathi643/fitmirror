"""Dataset manifest schemas with source, licensing, consent basis, and path verification."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, Field, model_validator

T = TypeVar("T")

PersonScenario = Literal[
    "clean_standing",
    "valid_mirror_selfie",
    "blurry",
    "dark",
    "overexposed",
    "crossed_arms",
    "multi_person",
    "low_res",
    "occluded_selfie",
    "side_profile",
    "faceless",
]


class PersonEvalSample(BaseModel):
    """Single labeled portrait sample inside a person-validation evaluation manifest."""

    sample_id: str = Field(min_length=1)
    image_path: str = Field(min_length=1, description="Local relative or absolute file path.")
    framing_type: Literal["upper_body", "full_body"] = "upper_body"
    expected_valid: bool
    scenario: PersonScenario
    expected_rejection_code: str | None = None


class GarmentEvalSample(BaseModel):
    """Single labeled garment sample inside a garment-extraction evaluation manifest."""

    sample_id: str = Field(min_length=1)
    image_path: str = Field(min_length=1, description="Local relative or absolute file path.")
    mask_path: str | None = Field(
        default=None,
        description="Optional ground-truth binary segmentation mask PNG path for pixel IoU.",
    )
    source_style: Literal["flat_lay", "model_worn"]
    expected_category: Literal["upper_body", "lower_body", "outerwear", "other"]
    expected_subcategory: str = Field(min_length=1)
    expected_needs_confirmation: bool
    crop_bbox: list[float] | None = None


class PersonDatasetManifest(BaseModel):
    """Versioned consented manifest for TQ-006 person-validation evaluation."""

    dataset_id: str = Field(min_length=1)
    dataset_kind: Literal["person_validation"] = "person_validation"
    source_name: str = Field(min_length=1)
    license_name: str = Field(min_length=1)
    consent_basis: str = Field(min_length=1)
    permitted_usage: str = Field(min_length=1)
    is_synthetic_smoke: bool = False
    samples: list[PersonEvalSample] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_ethics_and_paths(self) -> PersonDatasetManifest:
        if not self.is_synthetic_smoke:
            forbidden = ("unconsented", "scraped", "none", "unknown")
            lowered = f"{self.consent_basis} {self.license_name} {self.permitted_usage}".lower()
            for word in forbidden:
                if word in lowered:
                    raise ValueError(
                        f"Real portrait dataset manifest rejected due to {word!r} metadata."
                    )
        for sample in self.samples:
            if sample.image_path.startswith(("http://", "https://")):
                raise ValueError(
                    "Evaluation manifests must reference local dataset files, not external URLs."
                )
        return self


class GarmentDatasetManifest(BaseModel):
    """Versioned manifest for TQ-007 garment isolation & classification evaluation."""

    dataset_id: str = Field(min_length=1)
    dataset_kind: Literal["garment_extraction"] = "garment_extraction"
    source_name: str = Field(min_length=1)
    license_name: str = Field(min_length=1)
    consent_basis: str = Field(min_length=1)
    permitted_usage: str = Field(min_length=1)
    is_synthetic_smoke: bool = False
    samples: list[GarmentEvalSample] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_paths(self) -> GarmentDatasetManifest:
        for sample in self.samples:
            if sample.image_path.startswith(("http://", "https://")):
                raise ValueError(
                    "Evaluation manifests must reference local dataset files, not external URLs."
                )
            if sample.mask_path and sample.mask_path.startswith(("http://", "https://")):
                raise ValueError("Mask paths must reference local files.")
        return self


@dataclass(frozen=True, slots=True)
class ResolvedManifestFiles(Generic[T]):
    """Result of checking file existence on disk for every manifest sample."""

    manifest: T
    base_dir: Path
    present_indices: list[int]
    missing_sample_ids: list[str]

    @property
    def dataset_status(self) -> Literal["complete", "partial_missing_files", "unavailable"]:
        total = len(getattr(self.manifest, "samples", []))
        if total == 0 or len(self.present_indices) == 0:
            return "unavailable"
        if self.missing_sample_ids:
            return "partial_missing_files"
        return "complete"


def resolve_sample_file(base_dir: Path, sample_path: str) -> Path:
    """Resolve sample relative path cleanly against manifest directory."""
    p = Path(sample_path)
    return p if p.is_absolute() else (base_dir / p).resolve()


def load_person_manifest(path: str | Path) -> ResolvedManifestFiles[PersonDatasetManifest]:
    """Load, schema-validate, and verify file availability for person evaluation manifest."""
    manifest_file = Path(path).resolve()
    raw = json.loads(manifest_file.read_text(encoding="utf-8"))
    manifest = PersonDatasetManifest.model_validate(raw)
    base_dir = manifest_file.parent

    present: list[int] = []
    missing: list[str] = []
    for idx, sample in enumerate(manifest.samples):
        if resolve_sample_file(base_dir, sample.image_path).is_file():
            present.append(idx)
        else:
            missing.append(sample.sample_id)

    return ResolvedManifestFiles(
        manifest=manifest,
        base_dir=base_dir,
        present_indices=present,
        missing_sample_ids=missing,
    )


def load_garment_manifest(path: str | Path) -> ResolvedManifestFiles[GarmentDatasetManifest]:
    """Load, schema-validate, and verify file availability for garment evaluation manifest."""
    manifest_file = Path(path).resolve()
    raw = json.loads(manifest_file.read_text(encoding="utf-8"))
    manifest = GarmentDatasetManifest.model_validate(raw)
    base_dir = manifest_file.parent

    present: list[int] = []
    missing: list[str] = []
    for idx, sample in enumerate(manifest.samples):
        img_ok = resolve_sample_file(base_dir, sample.image_path).is_file()
        mask_ok = (
            resolve_sample_file(base_dir, sample.mask_path).is_file() if sample.mask_path else True
        )
        if img_ok and mask_ok:
            present.append(idx)
        else:
            missing.append(sample.sample_id)

    return ResolvedManifestFiles(
        manifest=manifest,
        base_dir=base_dir,
        present_indices=present,
        missing_sample_ids=missing,
    )
