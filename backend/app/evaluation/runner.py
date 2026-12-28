"""Offline M2.1 evaluation metrics and dataset-backed threshold calibration logic."""

from __future__ import annotations

from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Literal

import numpy as np
from PIL import Image
from pydantic import BaseModel, Field

from app.core.calibration import (
    CalibrationProfile,
    CalibrationProvenance,
    GarmentExtractionThresholds,
    PersonValidationThresholds,
    resolve_calibration_profile,
)
from app.core.config import Settings
from app.evaluation.manifests import (
    GarmentDatasetManifest,
    PersonDatasetManifest,
    ResolvedManifestFiles,
    load_garment_manifest,
    load_person_manifest,
    resolve_sample_file,
)
from app.modules.profiles.validation import DefaultOpenCVValidationBackend
from app.ports.garment_preprocessing import (
    ExtractionModelUnavailableError,
    GarmentExtractionPort,
)
from app.ports.person_preprocessing import PersonValidationBackend


class ScenarioOutcomeCount(BaseModel):
    """Per-scenario pass/reject accuracy summary."""

    total: int = 0
    matched: int = 0
    passed_count: int = 0
    rejected_count: int = 0
    rejection_codes: dict[str, int] = Field(default_factory=dict)


class PersonEvaluationReport(BaseModel):
    """Structured person-validation benchmark report (TQ-006)."""

    dataset_id: str
    dataset_status: Literal["complete", "partial_missing_files", "unavailable"]
    is_synthetic_smoke: bool
    source_name: str
    license_name: str
    consent_basis: str
    total_samples: int
    evaluated_samples: int
    missing_samples: int
    missing_sample_ids: list[str] = Field(default_factory=list)
    tp: int = 0
    fp: int = 0
    tn: int = 0
    fn: int = 0
    precision: float | None = None
    recall: float | None = None
    f1: float | None = None
    false_reject_rate_overall: float | None = None
    false_reject_rate_mirror_selfies: float | None = None
    false_accept_rate: float | None = None
    per_scenario: dict[str, ScenarioOutcomeCount] = Field(default_factory=dict)
    unavailable_scenarios: list[str] = Field(default_factory=list)
    thresholds_used: PersonValidationThresholds


class SourceStyleSummary(BaseModel):
    """Flat-lay vs model-worn segmentation & confirmation summary."""

    total: int = 0
    models_unavailable: int = 0
    mean_iou: float | None = None
    mean_confidence: float | None = None
    needs_confirmation_rate: float | None = None


class GarmentEvaluationReport(BaseModel):
    """Structured garment isolation & confirmation benchmark report (TQ-007)."""

    dataset_id: str
    dataset_status: Literal["complete", "partial_missing_files", "unavailable"]
    is_synthetic_smoke: bool
    source_name: str
    license_name: str
    consent_basis: str
    total_samples: int
    evaluated_samples: int
    missing_samples: int
    missing_sample_ids: list[str] = Field(default_factory=list)
    models_unavailable_count: int = 0
    mean_iou: float | None = None
    mean_isolation_confidence: float | None = None
    flat_lay_confirmation_rate: float | None = None
    model_worn_confirmation_rate: float | None = None
    needs_confirmation_accuracy: float | None = None
    per_source_style: dict[str, SourceStyleSummary] = Field(default_factory=dict)
    thresholds_used: GarmentExtractionThresholds


class CalibrationSweepResult(BaseModel):
    """Result of sweeping thresholds on a dataset manifest."""

    calibrated: bool
    reason: str
    profile: CalibrationProfile
    baseline_f1: float | None = None
    selected_f1: float | None = None
    candidates_evaluated: int = 0


def compute_binary_mask_iou(pred_mask_png: bytes, gt_mask_png: bytes) -> float:
    """Compute exact pixel Intersection over Union for two binary segmentation masks."""
    pred_arr = np.asarray(Image.open(BytesIO(pred_mask_png)).convert("L")) > 127
    gt_img = Image.open(BytesIO(gt_mask_png)).convert("L")
    if gt_img.size != (pred_arr.shape[1], pred_arr.shape[0]):
        gt_img = gt_img.resize((pred_arr.shape[1], pred_arr.shape[0]), Image.Resampling.NEAREST)
    gt_arr = np.asarray(gt_img) > 127

    union = int(np.count_nonzero(pred_arr | gt_arr))
    if union == 0:
        return 1.0
    intersection = int(np.count_nonzero(pred_arr & gt_arr))
    return float(intersection) / float(union)


def _load_rgb_array(image_path: Path) -> np.ndarray:
    with Image.open(image_path) as img:
        return np.asarray(img.convert("RGB"), dtype=np.uint8)


async def evaluate_person_validation(
    manifest_or_path: str | Path | ResolvedManifestFiles[PersonDatasetManifest],
    *,
    settings: Settings,
    thresholds: PersonValidationThresholds | None = None,
    validation_backend: PersonValidationBackend | None = None,
) -> PersonEvaluationReport:
    """Run person validation gates across manifest samples without fabricating missing metrics."""
    resolved = (
        manifest_or_path
        if isinstance(manifest_or_path, ResolvedManifestFiles)
        else load_person_manifest(manifest_or_path)
    )
    manifest = resolved.manifest
    active_thresholds = thresholds or resolve_calibration_profile(settings).person_validation
    backend = validation_backend or DefaultOpenCVValidationBackend(
        settings, thresholds=active_thresholds
    )

    tp = fp = tn = fn = 0
    mirror_total = mirror_rejected = 0
    valid_total = invalid_total = 0
    per_scenario: dict[str, ScenarioOutcomeCount] = {}

    for idx in resolved.present_indices:
        sample = manifest.samples[idx]
        rgb = _load_rgb_array(resolve_sample_file(resolved.base_dir, sample.image_path))
        outcome = await backend.evaluate(rgb_image=rgb, framing_type=sample.framing_type)

        sc = per_scenario.setdefault(sample.scenario, ScenarioOutcomeCount())
        sc.total += 1
        if outcome.passed:
            sc.passed_count += 1
        else:
            sc.rejected_count += 1
            code = outcome.rejection_code or "UNKNOWN"
            sc.rejection_codes[code] = sc.rejection_codes.get(code, 0) + 1

        if sample.expected_valid:
            valid_total += 1
            if outcome.passed:
                tp += 1
                sc.matched += 1
            else:
                fn += 1
        else:
            invalid_total += 1
            if not outcome.passed:
                tn += 1
                if (
                    sample.expected_rejection_code is None
                    or outcome.rejection_code == sample.expected_rejection_code
                ):
                    sc.matched += 1
            else:
                fp += 1

        if sample.scenario == "valid_mirror_selfie":
            mirror_total += 1
            if not outcome.passed:
                mirror_rejected += 1

    all_scenarios = (
        "clean_standing",
        "valid_mirror_selfie",
        "blurry",
        "dark",
        "overexposed",
        "crossed_arms",
        "multi_person",
        "low_res",
        "occluded_selfie",
    )
    unavailable = [s for s in all_scenarios if s not in per_scenario]

    precision = float(tp) / float(tp + fp) if (tp + fp) > 0 else None
    recall = float(tp) / float(tp + fn) if (tp + fn) > 0 else None
    f1 = (
        2.0 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and (precision + recall) > 0
        else None
    )
    frr_overall = float(fn) / float(valid_total) if valid_total > 0 else None
    frr_mirror = float(mirror_rejected) / float(mirror_total) if mirror_total > 0 else None
    far = float(fp) / float(invalid_total) if invalid_total > 0 else None

    return PersonEvaluationReport(
        dataset_id=manifest.dataset_id,
        dataset_status=resolved.dataset_status,
        is_synthetic_smoke=manifest.is_synthetic_smoke,
        source_name=manifest.source_name,
        license_name=manifest.license_name,
        consent_basis=manifest.consent_basis,
        total_samples=len(manifest.samples),
        evaluated_samples=len(resolved.present_indices),
        missing_samples=len(resolved.missing_sample_ids),
        missing_sample_ids=resolved.missing_sample_ids,
        tp=tp,
        fp=fp,
        tn=tn,
        fn=fn,
        precision=precision,
        recall=recall,
        f1=f1,
        false_reject_rate_overall=frr_overall,
        false_reject_rate_mirror_selfies=frr_mirror,
        false_accept_rate=far,
        per_scenario=per_scenario,
        unavailable_scenarios=unavailable,
        thresholds_used=active_thresholds,
    )


async def evaluate_garment_extraction(
    manifest_or_path: str | Path | ResolvedManifestFiles[GarmentDatasetManifest],
    *,
    settings: Settings,
    thresholds: GarmentExtractionThresholds | None = None,
    extraction_backend: GarmentExtractionPort | None = None,
) -> GarmentEvaluationReport:
    """Evaluate garment extraction IoU, confidence & confirmation threshold behavior."""
    from app.adapters.model_runners import OnnxGarmentExtractionBackend

    resolved = (
        manifest_or_path
        if isinstance(manifest_or_path, ResolvedManifestFiles)
        else load_garment_manifest(manifest_or_path)
    )
    manifest = resolved.manifest
    active_thresholds = thresholds or resolve_calibration_profile(settings).garment_extraction
    backend: GarmentExtractionPort = extraction_backend or OnnxGarmentExtractionBackend(
        settings, thresholds=active_thresholds
    )

    ious_all: list[float] = []
    confs_all: list[float] = []
    confirm_correct = 0
    confirm_evaluated = 0
    unavailable_count = 0

    style_buckets: dict[str, dict[str, Any]] = {
        "flat_lay": {"total": 0, "unavail": 0, "ious": [], "confs": [], "confirms": []},
        "model_worn": {"total": 0, "unavail": 0, "ious": [], "confs": [], "confirms": []},
    }

    for idx in resolved.present_indices:
        sample = manifest.samples[idx]
        img_path = resolve_sample_file(resolved.base_dir, sample.image_path)
        raw_bytes = img_path.read_bytes()
        rgb = _load_rgb_array(img_path)

        bucket = style_buckets[sample.source_style]
        bucket["total"] += 1

        try:
            artifacts = await backend.extract(
                rgb_image=rgb,
                sanitized_original_bytes=raw_bytes,
                crop_bbox=sample.crop_bbox,
            )
        except ExtractionModelUnavailableError:
            unavailable_count += 1
            bucket["unavail"] += 1
            continue

        needs_confirm = bool(
            artifacts.needs_confirmation
            or artifacts.mask_iou_or_conf < active_thresholds.confirmation_confidence_threshold
        )
        confs_all.append(float(artifacts.mask_iou_or_conf))
        bucket["confs"].append(float(artifacts.mask_iou_or_conf))
        bucket["confirms"].append(1 if needs_confirm else 0)

        confirm_evaluated += 1
        if needs_confirm == sample.expected_needs_confirmation:
            confirm_correct += 1

        if sample.mask_path:
            gt_bytes = resolve_sample_file(resolved.base_dir, sample.mask_path).read_bytes()
            iou = compute_binary_mask_iou(artifacts.segmentation_mask_png_bytes, gt_bytes)
            ious_all.append(iou)
            bucket["ious"].append(iou)

    per_style: dict[str, SourceStyleSummary] = {}
    for style, b in style_buckets.items():
        if b["total"] == 0:
            continue
        per_style[style] = SourceStyleSummary(
            total=b["total"],
            models_unavailable=b["unavail"],
            mean_iou=sum(b["ious"]) / len(b["ious"]) if b["ious"] else None,
            mean_confidence=sum(b["confs"]) / len(b["confs"]) if b["confs"] else None,
            needs_confirmation_rate=(
                sum(b["confirms"]) / len(b["confirms"]) if b["confirms"] else None
            ),
        )

    flat_rate = (
        per_style["flat_lay"].needs_confirmation_rate if "flat_lay" in per_style else None
    )
    worn_rate = (
        per_style["model_worn"].needs_confirmation_rate if "model_worn" in per_style else None
    )

    return GarmentEvaluationReport(
        dataset_id=manifest.dataset_id,
        dataset_status=resolved.dataset_status,
        is_synthetic_smoke=manifest.is_synthetic_smoke,
        source_name=manifest.source_name,
        license_name=manifest.license_name,
        consent_basis=manifest.consent_basis,
        total_samples=len(manifest.samples),
        evaluated_samples=len(resolved.present_indices),
        missing_samples=len(resolved.missing_sample_ids),
        missing_sample_ids=resolved.missing_sample_ids,
        models_unavailable_count=unavailable_count,
        mean_iou=sum(ious_all) / len(ious_all) if ious_all else None,
        mean_isolation_confidence=sum(confs_all) / len(confs_all) if confs_all else None,
        flat_lay_confirmation_rate=flat_rate,
        model_worn_confirmation_rate=worn_rate,
        needs_confirmation_accuracy=(
            float(confirm_correct) / float(confirm_evaluated) if confirm_evaluated > 0 else None
        ),
        per_source_style=per_style,
        thresholds_used=active_thresholds,
    )


async def calibrate_person_thresholds(
    manifest_path: str | Path,
    *,
    settings: Settings,
    allow_synthetic_dry_run: bool = False,
    blur_candidates: tuple[float, ...] = (25.0, 35.0, 40.0, 55.0),
    brightness_min_candidates: tuple[float, ...] = (20.0, 25.0, 35.0),
    validation_backend_factory: Any = None,
) -> CalibrationSweepResult:
    """Grid-search person gate thresholds cleanly without promoting synthetic scores to prod."""
    resolved = load_person_manifest(manifest_path)
    base_profile = resolve_calibration_profile(settings)
    if resolved.dataset_status != "complete":
        return CalibrationSweepResult(
            calibrated=False,
            reason=f"DATASET_UNAVAILABLE: dataset_status={resolved.dataset_status}",
            profile=base_profile,
        )
    if resolved.manifest.is_synthetic_smoke and not allow_synthetic_dry_run:
        return CalibrationSweepResult(
            calibrated=False,
            reason=(
                "SYNTHETIC_MANIFEST_NOT_CALIBRATION_EVIDENCE: provide real consented corpus "
                "or pass --allow-synthetic-dry-run for CLI dry-run only."
            ),
            profile=base_profile,
        )

    baseline_report = await evaluate_person_validation(
        resolved,
        settings=settings,
        thresholds=base_profile.person_validation,
        validation_backend=(
            validation_backend_factory(base_profile.person_validation)
            if validation_backend_factory
            else None
        ),
    )
    baseline_f1 = baseline_report.f1 or 0.0
    best_f1 = baseline_f1
    best_thresholds = base_profile.person_validation
    candidates = 0

    for blur_v in blur_candidates:
        for b_min in brightness_min_candidates:
            cand = base_profile.person_validation.model_copy(
                update={"blur_variance_min": blur_v, "brightness_min": b_min}
            )
            backend = validation_backend_factory(cand) if validation_backend_factory else None
            rep = await evaluate_person_validation(
                resolved,
                settings=settings,
                thresholds=cand,
                validation_backend=backend,
            )
            candidates += 1
            cand_f1 = rep.f1 or 0.0
            if cand_f1 > best_f1:
                best_f1 = cand_f1
                best_thresholds = cand

    new_status: Literal["uncalibrated_default", "empirically_calibrated"] = (
        "uncalibrated_default" if resolved.manifest.is_synthetic_smoke else "empirically_calibrated"
    )
    updated_profile = base_profile.model_copy(
        update={
            "person_validation": best_thresholds,
            "provenance": CalibrationProvenance(
                profile_name=(
                    "synthetic-dry-run"
                    if resolved.manifest.is_synthetic_smoke
                    else f"calibrated-{resolved.manifest.dataset_id}"
                ),
                version="1.1.0",
                status=new_status,
                dataset_manifest_id=resolved.manifest.dataset_id,
                evidence_summary=(
                    f"Evaluated {resolved.manifest.dataset_id} "
                    f"({len(resolved.present_indices)} samples); "
                    f"baseline F1={baseline_f1:.3f}, selected F1={best_f1:.3f}."
                ),
                calibrated_at=datetime.now(UTC).isoformat(),
            ),
        }
    )

    return CalibrationSweepResult(
        calibrated=not resolved.manifest.is_synthetic_smoke,
        reason="dry_run_synthetic" if resolved.manifest.is_synthetic_smoke else "calibrated",
        profile=updated_profile,
        baseline_f1=baseline_f1,
        selected_f1=best_f1,
        candidates_evaluated=candidates,
    )
