"""Tests for M2.1 threshold profiles, ONNX/MediaPipe adapters, manifests, harness & CLI."""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.adapters.model_runners import (
    MediaPipePoseValidationBackend,
    OnnxGarmentExtractionBackend,
    OnnxRepresentationExtractor,
    PoseLandmarkPoint,
    apply_garment_confidence_gate,
    evaluate_pose_landmarks,
)
from app.core.calibration import (
    CalibrationProfile,
    GarmentExtractionThresholds,
    PersonValidationThresholds,
    resolve_calibration_profile,
    save_calibration_profile_file,
)
from app.core.config import Settings
from app.evaluation.cli import _run_async
from app.evaluation.cli import main as cli_main
from app.evaluation.manifests import load_person_manifest
from app.evaluation.runner import (
    calibrate_person_thresholds,
    compute_binary_mask_iou,
    evaluate_garment_extraction,
    evaluate_person_validation,
)
from app.ports.garment_preprocessing import ExtractionModelUnavailableError
from app.ports.person_preprocessing import (
    PersonValidationOutcome,
    RepresentationModelUnavailableError,
)
from tests.test_sanitization_validation_and_repr import _make_textured_rgb_bytes


def _write_rgb_png(path: Path, raw_bytes: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw_bytes)


def _blank_pose_landmarks() -> list[PoseLandmarkPoint]:
    pts = [PoseLandmarkPoint(x=0.5, y=0.5, visibility=0.95) for _ in range(33)]
    # Nose
    pts[0] = PoseLandmarkPoint(x=0.5, y=0.15, visibility=0.95)
    # Viewer's left = subject's right shoulder (0.36); left shoulder sits on right (0.64)
    pts[11] = PoseLandmarkPoint(x=0.64, y=0.30, visibility=0.95)  # left shoulder
    pts[12] = PoseLandmarkPoint(x=0.36, y=0.30, visibility=0.95)  # right shoulder
    pts[15] = PoseLandmarkPoint(x=0.72, y=0.52, visibility=0.95)  # left wrist relaxed outside
    pts[16] = PoseLandmarkPoint(x=0.28, y=0.52, visibility=0.95)  # right wrist relaxed outside
    pts[23] = PoseLandmarkPoint(x=0.60, y=0.62, visibility=0.95)  # left hip
    pts[24] = PoseLandmarkPoint(x=0.40, y=0.62, visibility=0.95)  # right hip
    pts[25] = PoseLandmarkPoint(x=0.58, y=0.78, visibility=0.95)
    pts[26] = PoseLandmarkPoint(x=0.42, y=0.78, visibility=0.95)
    pts[27] = PoseLandmarkPoint(x=0.58, y=0.93, visibility=0.95)
    pts[28] = PoseLandmarkPoint(x=0.42, y=0.93, visibility=0.95)
    return pts


class _FakeSessionInput:
    def __init__(self, name: str) -> None:
        self.name = name


class _FakeOnnxSession:
    def __init__(self, outputs: list[Any]) -> None:
        self._outputs = outputs

    def get_inputs(self) -> list[_FakeSessionInput]:
        return [_FakeSessionInput("input")]

    def run(self, _out_names: Any, _inputs: dict[str, Any]) -> list[Any]:
        return self._outputs


def test_pose_geometry_detects_crossed_arms_occlusion_and_mirror_selfies() -> None:
    t = PersonValidationThresholds()

    # 1. Clean standing portrait
    standing = _blank_pose_landmarks()
    res_ok = evaluate_pose_landmarks(standing, framing_type="full_body", thresholds=t)
    assert res_ok.passed is True
    assert res_ok.arms_clear is True

    # 2. Valid mirror selfie (hand holding phone slightly to the right side, chest clear)
    mirror_ok = _blank_pose_landmarks()
    mirror_ok[16] = PoseLandmarkPoint(x=0.24, y=0.24, visibility=0.95)
    res_mirror = evaluate_pose_landmarks(mirror_ok, framing_type="upper_body", thresholds=t)
    assert res_mirror.passed is True

    # 3. Crossed arms (wrists crossed past midline)
    crossed = _blank_pose_landmarks()
    crossed[15] = PoseLandmarkPoint(x=0.40, y=0.45, visibility=0.95)  # left wrist on viewer left
    crossed[16] = PoseLandmarkPoint(x=0.60, y=0.45, visibility=0.95)  # right wrist on viewer right
    res_crossed = evaluate_pose_landmarks(crossed, framing_type="upper_body", thresholds=t)
    assert res_crossed.passed is False
    assert res_crossed.rejection_code == "CROSSED_ARMS_DETECTED"

    # 4. Phone occluding center chest/collar
    occluded = _blank_pose_landmarks()
    occluded[16] = PoseLandmarkPoint(x=0.50, y=0.38, visibility=0.95)
    res_occ = evaluate_pose_landmarks(occluded, framing_type="upper_body", thresholds=t)
    assert res_occ.passed is False
    assert res_occ.rejection_code == "TORSO_OCCLUSION_DETECTED"

    # 5. Non-standing / sitting collapse
    sitting = _blank_pose_landmarks()
    sitting[23] = PoseLandmarkPoint(x=0.60, y=0.32, visibility=0.95)
    sitting[24] = PoseLandmarkPoint(x=0.40, y=0.32, visibility=0.95)
    res_sit = evaluate_pose_landmarks(sitting, framing_type="upper_body", thresholds=t)
    assert res_sit.passed is False
    assert res_sit.rejection_code == "POSE_NOT_STANDING"

    # 6. Full-body missing lower legs
    cropped_full = _blank_pose_landmarks()
    cropped_full[27] = PoseLandmarkPoint(x=0.58, y=0.93, visibility=0.10)
    cropped_full[28] = PoseLandmarkPoint(x=0.42, y=0.93, visibility=0.10)
    res_full = evaluate_pose_landmarks(cropped_full, framing_type="full_body", thresholds=t)
    assert res_full.passed is False
    assert res_full.rejection_code == "INSUFFICIENT_BODY_VISIBILITY"


@pytest.mark.asyncio
async def test_onnx_adapters_fail_honestly_without_weights_and_run_cleanly_when_injected(
    tmp_path: Path,
) -> None:
    settings = Settings()

    repr_ext = OnnxRepresentationExtractor(settings)
    with pytest.raises(RepresentationModelUnavailableError):
        await repr_ext.extract(
            rgb_image=np.zeros((800, 600, 3), dtype=np.uint8),
            canonical_webp_bytes=b"orig",
            framing_type="upper_body",
        )

    garm_ext = OnnxGarmentExtractionBackend(settings)
    with pytest.raises(ExtractionModelUnavailableError):
        await garm_ext.extract(
            rgb_image=np.zeros((512, 512, 3), dtype=np.uint8),
            sanitized_original_bytes=b"orig",
            crop_bbox=None,
        )

    # Create dummy local weight files & inject ONNX sessions cleanly
    dw_w = tmp_path / "dwpose.onnx"
    bi_w = tmp_path / "birefnet.onnx"
    sam_w = tmp_path / "sam2.onnx"
    fl_w = tmp_path / "florence.onnx"
    for p in (dw_w, bi_w, sam_w, fl_w):
        p.write_bytes(b"placeholder-onnx")

    weighted_settings = Settings(
        dwpose_onnx_path=str(dw_w),
        birefnet_onnx_path=str(bi_w),
        grounded_sam2_model_path=str(sam_w),
        florence2_model_path=str(fl_w),
    )

    sil_mask = np.zeros((1024, 768), dtype=np.float32)
    sil_mask[150:900, 200:568] = 0.95
    fake_kpts = np.ones((1, 17, 3), dtype=np.float32)

    def repr_session_factory(path: str, _providers: list[str]) -> _FakeOnnxSession:
        if "dwpose" in path:
            return _FakeOnnxSession([fake_kpts])
        return _FakeOnnxSession([sil_mask])

    rgb = np.full((900, 700, 3), 180, dtype=np.uint8)
    repr_artifacts = await OnnxRepresentationExtractor(
        weighted_settings, session_factory=repr_session_factory
    ).extract(rgb_image=rgb, canonical_webp_bytes=b"", framing_type="upper_body")

    assert Image.open(BytesIO(repr_artifacts.canonical_webp_bytes)).size == (768, 1024)
    assert Image.open(BytesIO(repr_artifacts.canonical_alt_webp_bytes or b"")).size == (576, 864)
    assert repr_artifacts.pose_keypoints_json["format"] == "dwpose_onnx"
    assert repr_artifacts.torso_bbox_json["w"] > 0.4

    # Test garment extractor confidence + fragmentation gating
    garment_mask = np.zeros((512, 512), dtype=np.float32)
    garment_mask[80:400, 100:400] = 0.95

    def garm_factory_builder(conf: float, source_style: str):
        def _factory(path: str, _providers: list[str]) -> _FakeOnnxSession:
            if "sam2" in path:
                return _FakeOnnxSession([np.array([conf], dtype=np.float32)])
            if "birefnet" in path:
                return _FakeOnnxSession([garment_mask])
            return _FakeOnnxSession(
                [
                    {
                        "category": "upper_body",
                        "subcategory": "Formal Shirts",
                        "source_style": source_style,
                    }
                ]
            )

        return _factory

    flat_art = await OnnxGarmentExtractionBackend(
        weighted_settings,
        session_factory=garm_factory_builder(0.94, "flat_lay"),
    ).extract(rgb_image=rgb, sanitized_original_bytes=b"", crop_bbox=[0.1, 0.1, 0.9, 0.9])
    assert flat_art.needs_confirmation is False
    assert flat_art.predicted_subcategory == "Formal Shirts"

    worn_art = await OnnxGarmentExtractionBackend(
        weighted_settings,
        session_factory=garm_factory_builder(0.84, "model_worn"),
    ).extract(rgb_image=rgb, sanitized_original_bytes=b"", crop_bbox=None)
    assert worn_art.needs_confirmation is True
    assert "MODEL_WORN_REVIEW_RECOMMENDED" in worn_art.predicted_attrs["gate_reasons"]

    # Strict MediaPipePoseValidationBackend requires pose weights when require_pose_weights=True
    strict_pose = MediaPipePoseValidationBackend(Settings(), require_pose_weights=True)
    # Draw crisp portrait texture cleanly rejected earlier or tested via geometry:
    assert apply_garment_confidence_gate(
        confidence=0.95,
        binary_mask=(garment_mask > 0.5).astype(np.uint8) * 255,
        thresholds=GarmentExtractionThresholds(),
        source_style="flat_lay",
    )[0] is False
    assert strict_pose._require_pose_weights is True


def test_calibration_profile_load_and_settings_override(tmp_path: Path) -> None:
    profile = CalibrationProfile(
        person_validation=PersonValidationThresholds(blur_variance_min=52.5, brightness_min=30.0)
    )
    prof_path = save_calibration_profile_file(profile, tmp_path / "profile.json")
    loaded = resolve_calibration_profile(
        Settings(calibration_profile_path=str(prof_path), image_blur_variance_min=65.0)
    )
    assert loaded.person_validation.blur_variance_min == 65.0
    assert loaded.person_validation.brightness_min == 30.0


def test_manifest_rejects_unconsented_real_portraits_and_reports_missing_files(
    tmp_path: Path,
) -> None:
    bad_manifest = tmp_path / "bad.json"
    bad_manifest.write_text(
        json.dumps(
            {
                "dataset_id": "bad-ds",
                "source_name": "Scraped Web",
                "license_name": "unknown",
                "consent_basis": "unconsented",
                "permitted_usage": "testing",
                "is_synthetic_smoke": False,
                "samples": [
                    {
                        "sample_id": "s1",
                        "image_path": "a.jpg",
                        "expected_valid": True,
                        "scenario": "clean_standing",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_person_manifest(bad_manifest)

    missing_manifest = tmp_path / "missing.json"
    missing_manifest.write_text(
        json.dumps(
            {
                "dataset_id": "real-missing",
                "source_name": "Consented Studio",
                "license_name": "Internal Release v1",
                "consent_basis": "Written 18+ consent",
                "permitted_usage": "Offline validation evaluation",
                "is_synthetic_smoke": False,
                "samples": [
                    {
                        "sample_id": "s1",
                        "image_path": "does-not-exist.jpg",
                        "expected_valid": True,
                        "scenario": "clean_standing",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    resolved = load_person_manifest(missing_manifest)
    assert resolved.dataset_status == "unavailable"
    assert resolved.missing_sample_ids == ["s1"]


@pytest.mark.asyncio
async def test_person_and_garment_evaluation_harness_and_cli(tmp_path: Path) -> None:
    # Build synthetic smoke dataset on disk (clearly marked is_synthetic_smoke=True)
    dark_img = _make_textured_rgb_bytes(brightness=5)
    bright_img = _make_textured_rgb_bytes(brightness=252)
    blur_img = _make_textured_rgb_bytes(blur=True)
    clean_img = _make_textured_rgb_bytes(brightness=140)
    lowres_img = _make_textured_rgb_bytes(width=300, height=350)

    _write_rgb_png(tmp_path / "dark.jpg", dark_img)
    _write_rgb_png(tmp_path / "bright.jpg", bright_img)
    _write_rgb_png(tmp_path / "blur.jpg", blur_img)
    _write_rgb_png(tmp_path / "clean.jpg", clean_img)
    _write_rgb_png(tmp_path / "lowres.jpg", lowres_img)

    person_manifest_path = tmp_path / "person_smoke.json"
    person_manifest_path.write_text(
        json.dumps(
            {
                "dataset_id": "synthetic-smoke-person",
                "source_name": "FitMirror Synthetic Generator",
                "license_name": "Internal Unit Test",
                "consent_basis": "Synthetic non-human test fixture",
                "permitted_usage": "Pipeline regression testing only",
                "is_synthetic_smoke": True,
                "samples": [
                    {
                        "sample_id": "dark-1",
                        "image_path": "dark.jpg",
                        "expected_valid": False,
                        "scenario": "dark",
                        "expected_rejection_code": "IMAGE_TOO_DARK",
                    },
                    {
                        "sample_id": "bright-1",
                        "image_path": "bright.jpg",
                        "expected_valid": False,
                        "scenario": "overexposed",
                        "expected_rejection_code": "IMAGE_OVEREXPOSED",
                    },
                    {
                        "sample_id": "blur-1",
                        "image_path": "blur.jpg",
                        "expected_valid": False,
                        "scenario": "blurry",
                        "expected_rejection_code": "IMAGE_TOO_BLURRY",
                    },
                    {
                        "sample_id": "lowres-1",
                        "image_path": "lowres.jpg",
                        "expected_valid": False,
                        "scenario": "low_res",
                        "expected_rejection_code": "IMAGE_DIMENSIONS_TOO_SMALL",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    settings = Settings()
    p_report = await evaluate_person_validation(person_manifest_path, settings=settings)
    assert p_report.dataset_status == "complete"
    assert p_report.evaluated_samples == 4
    assert p_report.tn == 4
    assert p_report.fp == 0
    assert "valid_mirror_selfie" in p_report.unavailable_scenarios

    # Refuses promoting synthetic manifest to empirically_calibrated
    refused_cal = await calibrate_person_thresholds(person_manifest_path, settings=settings)
    assert refused_cal.calibrated is False
    assert "SYNTHETIC_MANIFEST_NOT_CALIBRATION_EVIDENCE" in refused_cal.reason

    # Verify CLI missing manifest returns non-zero cleanly via async runner
    assert await _run_async(["eval-person", "--manifest", str(tmp_path / "nope.json")]) == 2
    out_report = tmp_path / "out_person.json"
    assert (
        await _run_async(
            ["eval-person", "--manifest", str(person_manifest_path), "--output", str(out_report)]
        )
        == 0
    )
    assert json.loads(out_report.read_text(encoding="utf-8"))["tn"] == 4

    # Verify Garment IoU & unavailable model tracking
    gt_mask_img = Image.new("L", (512, 512), 0)
    ImageDraw.Draw(gt_mask_img).rectangle((100, 80, 400, 400), fill=255)
    gt_buf = BytesIO()
    gt_mask_img.save(gt_buf, format="PNG")
    _write_rgb_png(tmp_path / "garment.png", _make_textured_rgb_bytes(width=512, height=512))
    _write_rgb_png(tmp_path / "gt_mask.png", gt_buf.getvalue())

    g_manifest_path = tmp_path / "garment_smoke.json"
    g_manifest_path.write_text(
        json.dumps(
            {
                "dataset_id": "synthetic-smoke-garment",
                "source_name": "FitMirror Synthetic Generator",
                "license_name": "Internal Unit Test",
                "consent_basis": "Synthetic garment fixture",
                "permitted_usage": "Pipeline regression testing only",
                "is_synthetic_smoke": True,
                "samples": [
                    {
                        "sample_id": "g1",
                        "image_path": "garment.png",
                        "mask_path": "gt_mask.png",
                        "source_style": "flat_lay",
                        "expected_category": "upper_body",
                        "expected_subcategory": "T-Shirts",
                        "expected_needs_confirmation": False,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    # Without model weights -> models_unavailable_count == 1, mean_iou is None (not fabricated!)
    g_unavail = await evaluate_garment_extraction(g_manifest_path, settings=settings)
    assert g_unavail.models_unavailable_count == 1
    assert g_unavail.mean_iou is None

    # Pixel IoU verification helper
    assert compute_binary_mask_iou(gt_buf.getvalue(), gt_buf.getvalue()) == 1.0

    # Dummy Pose validator test for mirror selfie FRR calculation
    class _PassThroughBackend:
        async def evaluate(self, *, rgb_image: Any, framing_type: Any) -> PersonValidationOutcome:
            return PersonValidationOutcome(passed=True)

    mirror_manifest = tmp_path / "mirror_smoke.json"
    mirror_manifest.write_text(
        json.dumps(
            {
                "dataset_id": "synthetic-mirror-smoke",
                "source_name": "FitMirror Synthetic Generator",
                "license_name": "Internal Unit Test",
                "consent_basis": "Synthetic fixture",
                "permitted_usage": "Metric math test",
                "is_synthetic_smoke": True,
                "samples": [
                    {
                        "sample_id": "m1",
                        "image_path": "clean.jpg",
                        "expected_valid": True,
                        "scenario": "valid_mirror_selfie",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    rep_mirror = await evaluate_person_validation(
        mirror_manifest, settings=settings, validation_backend=_PassThroughBackend()
    )
    assert rep_mirror.false_reject_rate_mirror_selfies == 0.0
    assert rep_mirror.precision == 1.0
    assert rep_mirror.recall == 1.0


def test_cli_sync_entrypoint_missing_manifest(tmp_path: Path) -> None:
    assert cli_main(["eval-person", "--manifest", str(tmp_path / "missing.json")]) == 2
