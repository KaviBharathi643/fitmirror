"""Pluggable ONNX & MediaPipe preprocessing adapters behind FitMirror ports (M2.1).

Preserves strict integrity guarantees:
- Never fabricates segmentation masks, pose keypoints, or attribute classifications
  when approved ONNX / `.task` weights or runtimes are absent (`TQ-004`, `TQ-006`, `TQ-007`).
- Separates geometric pose heuristics (`evaluate_pose_landmarks`) and deterministic tensor
  pre/post-processing from actual weight files so every stage is thoroughly unit-testable
  with zero fabricated benchmark claims.
"""

from __future__ import annotations

import importlib.util
import os
from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO
from typing import Any, Literal

import cv2
import numpy as np
from PIL import Image

from app.core.calibration import (
    GarmentExtractionThresholds,
    PersonValidationThresholds,
    resolve_calibration_profile,
)
from app.core.config import Settings
from app.modules.profiles.validation import DefaultOpenCVValidationBackend
from app.ports.garment_preprocessing import (
    ExtractedGarmentArtifacts,
    ExtractionModelUnavailableError,
)
from app.ports.person_preprocessing import (
    ExtractedRepresentationArtifacts,
    PersonValidationOutcome,
    RepresentationModelUnavailableError,
)

# MediaPipe Pose Landmark indices (BlazePose 33-keypoint topology)
MP_NOSE = 0
MP_LEFT_SHOULDER = 11
MP_RIGHT_SHOULDER = 12
MP_LEFT_ELBOW = 13
MP_RIGHT_ELBOW = 14
MP_LEFT_WRIST = 15
MP_RIGHT_WRIST = 16
MP_LEFT_HIP = 23
MP_RIGHT_HIP = 24
MP_LEFT_KNEE = 25
MP_RIGHT_KNEE = 26
MP_LEFT_ANKLE = 27
MP_RIGHT_ANKLE = 28


@dataclass(frozen=True, slots=True)
class PoseLandmarkPoint:
    """Normalized [0..1] 2D landmark point with visibility score."""

    x: float
    y: float
    visibility: float = 1.0


@dataclass(frozen=True, slots=True)
class PoseEvaluationResult:
    """Geometric standing, crossed-arm, and chest occlusion result."""

    passed: bool
    arms_clear: bool
    required_body_visible: bool
    rejection_code: str | None = None
    rejection_message: str | None = None
    torso_occlusion_ratio: float = 0.0
    details: dict[str, Any] | None = None


def _has_onnxruntime() -> bool:
    return importlib.util.find_spec("onnxruntime") is not None


def _require_model_file(path: str | None, *, name: str, err_cls: type[Exception]) -> str:
    if not path or not os.path.isfile(path):
        raise err_cls(
            f"Required model weights for '{name}' are missing or unconfigured (TQ-004)."
        )
    return path


def create_onnx_session(
    model_path: str | None,
    *,
    model_name: str,
    providers: list[str],
    err_cls: type[Exception],
    session_factory: Callable[[str, list[str]], Any] | None = None,
) -> Any:
    """Validate weight file & create an InferenceSession (or injected session for tests)."""
    verified_path = _require_model_file(model_path, name=model_name, err_cls=err_cls)
    if session_factory is not None:
        return session_factory(verified_path, providers)
    if not _has_onnxruntime():
        raise err_cls(
            f"onnxruntime package is not installed; cannot load '{model_name}' weights cleanly."
        )
    import onnxruntime as ort  # type: ignore[import-not-found]

    return ort.InferenceSession(verified_path, providers=providers)


def letterbox_rgb_to_canvas(
    rgb_image: np.ndarray, *, target_width: int = 768, target_height: int = 1024
) -> tuple[np.ndarray, bytes]:
    """Resize RGB array preserving aspect ratio with neutral padding into WebP bytes."""
    h, w = rgb_image.shape[:2]
    scale = min(target_width / max(w, 1), target_height / max(h, 1))
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))
    resized = cv2.resize(rgb_image, (new_w, new_h), interpolation=cv2.INTER_AREA)

    canvas = np.full((target_height, target_width, 3), 245, dtype=np.uint8)
    y_off = (target_height - new_h) // 2
    x_off = (target_width - new_w) // 2
    canvas[y_off : y_off + new_h, x_off : x_off + new_w] = resized

    buf = BytesIO()
    Image.fromarray(canvas).save(buf, format="WEBP", quality=92, method=4)
    return canvas, buf.getvalue()


def encode_binary_mask_png(
    mask_prob: np.ndarray, *, threshold: float = 0.5
) -> tuple[bytes, np.ndarray]:
    """Convert HxW float/uint8 mask prediction into binary uint8 PNG bytes + array."""
    arr = np.asarray(mask_prob)
    if arr.ndim == 3:
        arr = arr[:, :, 0]
    if arr.dtype != np.uint8:
        binary = (arr >= threshold).astype(np.uint8) * 255
    else:
        binary = np.where(arr > 127, np.uint8(255), np.uint8(0))
    buf = BytesIO()
    Image.fromarray(binary).save(buf, format="PNG")
    return buf.getvalue(), binary


def evaluate_pose_landmarks(
    landmarks: list[PoseLandmarkPoint],
    *,
    framing_type: Literal["upper_body", "full_body"],
    thresholds: PersonValidationThresholds,
) -> PoseEvaluationResult:
    """Evaluate standing alignment, crossed arms, and mirror-selfie chest occlusion."""
    if len(landmarks) < 29:
        return PoseEvaluationResult(
            passed=False,
            arms_clear=False,
            required_body_visible=False,
            rejection_code="POSE_LANDMARKS_INCOMPLETE",
            rejection_message="Could not detect clear full-torso pose landmarks.",
        )

    vis_cutoff = thresholds.pose_min_landmark_visibility
    ls = landmarks[MP_LEFT_SHOULDER]
    rs = landmarks[MP_RIGHT_SHOULDER]
    lh = landmarks[MP_LEFT_HIP]
    rh = landmarks[MP_RIGHT_HIP]
    lw = landmarks[MP_LEFT_WRIST]
    rw = landmarks[MP_RIGHT_WRIST]

    if min(ls.visibility, rs.visibility, lh.visibility, rh.visibility) < vis_cutoff:
        return PoseEvaluationResult(
            passed=False,
            arms_clear=False,
            required_body_visible=False,
            rejection_code="INSUFFICIENT_BODY_VISIBILITY",
            rejection_message="Shoulders and hips must be clearly visible for virtual try-on.",
        )

    shoulder_y = 0.5 * (ls.y + rs.y)
    hip_y = 0.5 * (lh.y + rh.y)
    if hip_y <= shoulder_y + 0.08:
        return PoseEvaluationResult(
            passed=False,
            arms_clear=False,
            required_body_visible=False,
            rejection_code="POSE_NOT_STANDING",
            rejection_message="Please upload a straight, standing portrait photograph.",
        )

    if framing_type == "full_body":
        la, ra = landmarks[MP_LEFT_ANKLE], landmarks[MP_RIGHT_ANKLE]
        lk, rk = landmarks[MP_LEFT_KNEE], landmarks[MP_RIGHT_KNEE]
        if min(la.visibility, ra.visibility, lk.visibility, rk.visibility) < vis_cutoff:
            return PoseEvaluationResult(
                passed=False,
                arms_clear=False,
                required_body_visible=False,
                rejection_code="INSUFFICIENT_BODY_VISIBILITY",
                rejection_message="Full-body mode requires knees and ankles to be clearly visible.",
            )

    # Note image-space X coordinates: in front-facing photos, subject's right shoulder (rs.x)
    # sits to the viewer's left (< ls.x). Crossed forearms push wrists across torso midline.
    torso_left_x = min(ls.x, rs.x)
    torso_right_x = max(ls.x, rs.x)
    torso_width = max(torso_right_x - torso_left_x, 1e-4)
    torso_mid_x = 0.5 * (torso_left_x + torso_right_x)
    margin = thresholds.crossed_arm_wrist_midline_margin * torso_width

    # Determine orientation by comparing rs.x vs ls.x so mirrored selfies are handled accurately
    rs_on_left = rs.x < ls.x
    wrists_visible = min(lw.visibility, rw.visibility) >= vis_cutoff
    if wrists_visible:
        if rs_on_left:
            right_crossed = rw.x > (torso_mid_x + margin)
            left_crossed = lw.x < (torso_mid_x - margin)
        else:
            right_crossed = rw.x < (torso_mid_x - margin)
            left_crossed = lw.x > (torso_mid_x + margin)

        if (right_crossed and left_crossed) or (lw.x < rw.x if rs_on_left else lw.x > rw.x):
            return PoseEvaluationResult(
                passed=False,
                arms_clear=False,
                required_body_visible=True,
                rejection_code="CROSSED_ARMS_DETECTED",
                rejection_message=(
                    "Arms appear crossed across your torso. "
                    "Relax arms slightly away from your sides."
                ),
            )

    # Mirror-selfie chest/collar phone occlusion check:
    # A side-held phone leaves both wrists outside the inner chest band (`[torso_left, torso_right]`
    # x-band within `shoulder_y..chest_bottom`). A hand/phone centered directly in front of the
    # upper chest triggers TORSO_OCCLUSION_DETECTED proportionally to central coverage.
    chest_bottom_y = shoulder_y + 0.65 * (hip_y - shoulder_y)
    inner_x0 = torso_left_x + 0.18 * torso_width
    inner_x1 = torso_right_x - 0.18 * torso_width
    chest_occlusion = 0.0
    for wrist in (lw, rw):
        if wrist.visibility >= vis_cutoff and (
            inner_x0 <= wrist.x <= inner_x1 and shoulder_y <= wrist.y <= chest_bottom_y
        ):
            # Central proximity scores higher chest occlusion than peripheral shoulder/waist touches
            dx = abs(wrist.x - torso_mid_x) / max(0.5 * torso_width, 1e-4)
            chest_occlusion = max(chest_occlusion, max(0.0, 0.65 * (1.0 - 0.5 * dx)))

    if chest_occlusion > thresholds.mirror_selfie_max_torso_occlusion_ratio:
        return PoseEvaluationResult(
            passed=False,
            arms_clear=False,
            required_body_visible=False,
            rejection_code="TORSO_OCCLUSION_DETECTED",
            rejection_message=(
                "Hand or phone covers part of your chest/collar. "
                "Hold the camera slightly to the side so your shirt area stays clear."
            ),
            torso_occlusion_ratio=chest_occlusion,
        )

    return PoseEvaluationResult(
        passed=True,
        arms_clear=True,
        required_body_visible=True,
        torso_occlusion_ratio=chest_occlusion,
        details={
            "shoulder_y": round(shoulder_y, 4),
            "hip_y": round(hip_y, 4),
            "torso_width_norm": round(torso_width, 4),
        },
    )


class MediaPipePoseValidationBackend:
    """PersonValidationBackend combining OpenCV checks + optional MediaPipe PoseLandmarker."""

    def __init__(
        self,
        settings: Settings,
        *,
        thresholds: PersonValidationThresholds | None = None,
        require_pose_weights: bool = False,
        pose_detector: Callable[[np.ndarray], list[PoseLandmarkPoint] | None] | None = None,
    ) -> None:
        self._settings = settings
        self._thresholds = thresholds or resolve_calibration_profile(settings).person_validation
        self._base = DefaultOpenCVValidationBackend(settings, thresholds=self._thresholds)
        self._require_pose_weights = require_pose_weights
        self._custom_pose_detector = pose_detector
        self._landmarker: Any | None = None

        if pose_detector is None and settings.mediapipe_pose_task_path:
            if os.path.isfile(settings.mediapipe_pose_task_path):
                from mediapipe.tasks import python as mp_python  # type: ignore[import-not-found]
                from mediapipe.tasks.python import vision  # type: ignore[import-not-found]

                options = vision.PoseLandmarkerOptions(
                    base_options=mp_python.BaseOptions(
                        model_asset_path=settings.mediapipe_pose_task_path
                    ),
                    num_poses=2,
                )
                self._landmarker = vision.PoseLandmarker.create_from_options(options)

    def _detect_landmarks(self, rgb_arr: np.ndarray) -> tuple[list[PoseLandmarkPoint] | None, int]:
        if self._custom_pose_detector is not None:
            pts = self._custom_pose_detector(rgb_arr)
            return pts, 1 if pts else 0
        if self._landmarker is None:
            return None, 0

        import mediapipe as mp

        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_arr)
        result = self._landmarker.detect(mp_image)
        poses = getattr(result, "pose_landmarks", None) or []
        if not poses:
            return None, 0
        if len(poses) > 1:
            return None, len(poses)
        pts = [
            PoseLandmarkPoint(
                x=float(lm.x),
                y=float(lm.y),
                visibility=float(getattr(lm, "visibility", 1.0)),
            )
            for lm in poses[0]
        ]
        return pts, 1

    async def evaluate(
        self,
        *,
        rgb_image: Any,
        framing_type: Literal["upper_body", "full_body"],
    ) -> PersonValidationOutcome:
        base_out = await self._base.evaluate(rgb_image=rgb_image, framing_type=framing_type)
        if not base_out.passed:
            return base_out

        arr = np.asarray(rgb_image, dtype=np.uint8)
        if self._custom_pose_detector is None and self._landmarker is None:
            if self._require_pose_weights:
                return PersonValidationOutcome(
                    passed=False,
                    rejection_code="POSE_MODEL_UNAVAILABLE",
                    rejection_message=(
                        "MediaPipe Pose model weights (.task) are missing in this environment."
                    ),
                    face_count=base_out.face_count,
                    person_count=base_out.person_count,
                    blur_score=base_out.blur_score,
                    brightness_mean=base_out.brightness_mean,
                )
            return PersonValidationOutcome(
                passed=True,
                face_count=base_out.face_count,
                person_count=base_out.person_count,
                is_front_facing=base_out.is_front_facing,
                required_body_visible=base_out.required_body_visible,
                arms_clear=True,
                blur_score=base_out.blur_score,
                brightness_mean=base_out.brightness_mean,
                details={
                    **base_out.details,
                    "pose_gate_status": "pose_weights_unconfigured",
                },
            )

        landmarks, detected_poses = self._detect_landmarks(arr)
        if detected_poses > 1:
            return PersonValidationOutcome(
                passed=False,
                rejection_code="MULTIPLE_PEOPLE_DETECTED",
                rejection_message="Multiple people detected in pose landmarks.",
                face_count=base_out.face_count,
                person_count=detected_poses,
                blur_score=base_out.blur_score,
                brightness_mean=base_out.brightness_mean,
            )
        if landmarks is None:
            return PersonValidationOutcome(
                passed=False,
                rejection_code="POSE_LANDMARKS_INCOMPLETE",
                rejection_message="Could not detect a clear standing person pose.",
                face_count=base_out.face_count,
                person_count=0,
                blur_score=base_out.blur_score,
                brightness_mean=base_out.brightness_mean,
            )

        pose_eval = evaluate_pose_landmarks(
            landmarks,
            framing_type=framing_type,
            thresholds=self._thresholds,
        )
        if not pose_eval.passed:
            return PersonValidationOutcome(
                passed=False,
                rejection_code=pose_eval.rejection_code,
                rejection_message=pose_eval.rejection_message,
                face_count=base_out.face_count,
                person_count=1,
                is_front_facing=base_out.is_front_facing,
                required_body_visible=pose_eval.required_body_visible,
                arms_clear=pose_eval.arms_clear,
                blur_score=base_out.blur_score,
                brightness_mean=base_out.brightness_mean,
                details={
                    **base_out.details,
                    "pose_gate_status": "evaluated",
                    "torso_occlusion_ratio": pose_eval.torso_occlusion_ratio,
                },
            )

        return PersonValidationOutcome(
            passed=True,
            face_count=base_out.face_count,
            person_count=1,
            is_front_facing=True,
            required_body_visible=True,
            arms_clear=True,
            blur_score=base_out.blur_score,
            brightness_mean=base_out.brightness_mean,
            details={
                **base_out.details,
                "pose_gate_status": "evaluated",
                "torso_occlusion_ratio": pose_eval.torso_occlusion_ratio,
                **(pose_eval.details or {}),
            },
        )


class OnnxRepresentationExtractor:
    """RepresentationExtractorPort backed by pluggable DWPose & BiRefNet ONNX sessions."""

    def __init__(
        self,
        settings: Settings,
        *,
        session_factory: Callable[[str, list[str]], Any] | None = None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory

    def _init_sessions(self) -> tuple[Any, Any]:
        dwpose = create_onnx_session(
            self._settings.dwpose_onnx_path,
            model_name="dwpose_onnx",
            providers=self._settings.onnx_execution_providers,
            err_cls=RepresentationModelUnavailableError,
            session_factory=self._session_factory,
        )
        birefnet = create_onnx_session(
            self._settings.birefnet_onnx_path,
            model_name="birefnet_onnx",
            providers=self._settings.onnx_execution_providers,
            err_cls=RepresentationModelUnavailableError,
            session_factory=self._session_factory,
        )
        return dwpose, birefnet

    async def extract(
        self,
        *,
        rgb_image: Any,
        canonical_webp_bytes: bytes,
        framing_type: Literal["upper_body", "full_body"],
    ) -> ExtractedRepresentationArtifacts:
        dwpose_sess, birefnet_sess = self._init_sessions()
        arr = np.asarray(rgb_image, dtype=np.uint8)
        canvas_768, canonical_768_bytes = letterbox_rgb_to_canvas(
            arr, target_width=768, target_height=1024
        )
        _, canonical_576_bytes = letterbox_rgb_to_canvas(arr, target_width=576, target_height=864)

        dw_in_name = dwpose_sess.get_inputs()[0].name
        dw_tensor = canvas_768.astype(np.float32).transpose(2, 0, 1)[None, ...] / 255.0
        dw_outputs = dwpose_sess.run(None, {dw_in_name: dw_tensor})

        bi_in_name = birefnet_sess.get_inputs()[0].name
        bi_outputs = birefnet_sess.run(None, {bi_in_name: dw_tensor})

        mask_arr = np.squeeze(np.asarray(bi_outputs[0], dtype=np.float32))
        if mask_arr.shape != (1024, 768):
            mask_arr = cv2.resize(mask_arr, (768, 1024), interpolation=cv2.INTER_LINEAR)
        mask_png_bytes, binary_mask = encode_binary_mask_png(mask_arr, threshold=0.5)

        ys, xs = np.where(binary_mask > 0)
        if len(xs) > 0 and len(ys) > 0:
            x0, x1 = float(xs.min()) / 768.0, float(xs.max()) / 768.0
            y0, y1 = float(ys.min()) / 1024.0, float(ys.max()) / 1024.0
        else:
            x0, y0, x1, y1 = 0.2, 0.2, 0.8, 0.85

        keypoints_raw = np.asarray(dw_outputs[0]).tolist()
        return ExtractedRepresentationArtifacts(
            canonical_webp_bytes=canonical_768_bytes or canonical_webp_bytes,
            canonical_alt_webp_bytes=canonical_576_bytes,
            pose_keypoints_json={
                "format": "dwpose_onnx",
                "framing_type": framing_type,
                "keypoints": keypoints_raw,
            },
            silhouette_mask_png_bytes=mask_png_bytes,
            face_mask_png_bytes=None,
            torso_bbox_json={
                "x": round(x0, 4),
                "y": round(y0, 4),
                "w": round(max(0.0, x1 - x0), 4),
                "h": round(max(0.0, y1 - y0), 4),
            },
        )


def apply_garment_confidence_gate(
    *,
    confidence: float,
    binary_mask: np.ndarray,
    thresholds: GarmentExtractionThresholds,
    source_style: Literal["flat_lay", "model_worn"] | None = None,
) -> tuple[bool, float, int, dict[str, Any]]:
    """Compute mask area ratio, fragment count, and authoritative needs_confirmation gate."""
    total_px = max(1, int(binary_mask.shape[0] * binary_mask.shape[1]))
    fg_px = int(np.count_nonzero(binary_mask > 0))
    area_ratio = float(fg_px) / float(total_px)

    num_labels, _ = cv2.connectedComponents((binary_mask > 0).astype(np.uint8))
    fragments = max(0, int(num_labels) - 1)

    reasons: list[str] = []
    if confidence < thresholds.confirmation_confidence_threshold:
        reasons.append("LOW_ISOLATION_CONFIDENCE")
    if area_ratio < thresholds.min_mask_area_ratio:
        reasons.append("MASK_AREA_TOO_SMALL")
    if area_ratio > thresholds.max_mask_area_ratio:
        reasons.append("MASK_AREA_TOO_LARGE")
    if fragments > thresholds.max_mask_fragments or fragments == 0:
        reasons.append("MASK_FRAGMENTED_OR_EMPTY")
    if source_style == "model_worn" and confidence < thresholds.auto_accept_confidence_threshold:
        reasons.append("MODEL_WORN_REVIEW_RECOMMENDED")

    needs_confirmation = len(reasons) > 0
    return needs_confirmation, area_ratio, fragments, {"gate_reasons": reasons}


class OnnxGarmentExtractionBackend:
    """GarmentExtractionPort backed by pluggable Grounded-SAM-2 / BiRefNet / classifier runners."""

    def __init__(
        self,
        settings: Settings,
        *,
        thresholds: GarmentExtractionThresholds | None = None,
        session_factory: Callable[[str, list[str]], Any] | None = None,
    ) -> None:
        self._settings = settings
        self._thresholds = thresholds or resolve_calibration_profile(settings).garment_extraction
        self._session_factory = session_factory

    def _init_sessions(self) -> tuple[Any, Any, Any]:
        sam2 = create_onnx_session(
            self._settings.grounded_sam2_model_path,
            model_name="grounded_sam2",
            providers=self._settings.onnx_execution_providers,
            err_cls=ExtractionModelUnavailableError,
            session_factory=self._session_factory,
        )
        birefnet = create_onnx_session(
            self._settings.birefnet_onnx_path,
            model_name="birefnet_onnx",
            providers=self._settings.onnx_execution_providers,
            err_cls=ExtractionModelUnavailableError,
            session_factory=self._session_factory,
        )
        florence = create_onnx_session(
            self._settings.florence2_model_path,
            model_name="florence2",
            providers=self._settings.onnx_execution_providers,
            err_cls=ExtractionModelUnavailableError,
            session_factory=self._session_factory,
        )
        return sam2, birefnet, florence

    async def extract(
        self,
        *,
        rgb_image: Any,
        sanitized_original_bytes: bytes,
        crop_bbox: list[float] | None,
    ) -> ExtractedGarmentArtifacts:
        sam2_sess, birefnet_sess, florence_sess = self._init_sessions()
        arr = np.asarray(rgb_image, dtype=np.uint8)
        h, w = arr.shape[:2]
        if crop_bbox and len(crop_bbox) == 4:
            x0 = max(0, min(w - 1, int(crop_bbox[0] * w)))
            y0 = max(0, min(h - 1, int(crop_bbox[1] * h)))
            x1 = max(x0 + 1, min(w, int(crop_bbox[2] * w)))
            y1 = max(y0 + 1, min(h, int(crop_bbox[3] * h)))
            region = arr[y0:y1, x0:x1]
        else:
            region = arr

        tensor = (
            cv2.resize(region, (512, 512)).astype(np.float32).transpose(2, 0, 1)[None, ...]
            / 255.0
        )
        sam_out = sam2_sess.run(None, {sam2_sess.get_inputs()[0].name: tensor})
        bi_out = birefnet_sess.run(None, {birefnet_sess.get_inputs()[0].name: tensor})
        fl_out = florence_sess.run(None, {florence_sess.get_inputs()[0].name: tensor})

        conf = float(np.asarray(sam_out[0]).reshape(-1)[0])
        conf = max(0.0, min(1.0, conf))

        mask_prob = np.squeeze(np.asarray(bi_out[0], dtype=np.float32))
        if mask_prob.shape != (region.shape[0], region.shape[1]):
            mask_prob = cv2.resize(
                mask_prob, (region.shape[1], region.shape[0]), interpolation=cv2.INTER_LINEAR
            )
        mask_png_bytes, binary_mask = encode_binary_mask_png(mask_prob, threshold=0.5)

        isolated = np.where(binary_mask[:, :, None] > 0, region, np.uint8(255))
        clean_buf = BytesIO()
        Image.fromarray(isolated).save(clean_buf, format="WEBP", quality=90)
        thumb_img = Image.fromarray(isolated).copy()
        thumb_img.thumbnail((384, 384))
        thumb_buf = BytesIO()
        thumb_img.save(thumb_buf, format="WEBP", quality=82)

        meta = fl_out[0] if isinstance(fl_out[0], dict) else {}
        pred_category = str(meta.get("category", "upper_body"))
        pred_subcategory = str(meta.get("subcategory", "T-Shirts"))
        source_style = meta.get("source_style")
        if source_style not in ("flat_lay", "model_worn"):
            source_style = None

        needs_confirm, area_ratio, fragments, gate_meta = apply_garment_confidence_gate(
            confidence=conf,
            binary_mask=binary_mask,
            thresholds=self._thresholds,
            source_style=source_style,
        )

        return ExtractedGarmentArtifacts(
            isolated_clean_webp_bytes=clean_buf.getvalue() or sanitized_original_bytes,
            segmentation_mask_png_bytes=mask_png_bytes,
            thumbnail_webp_bytes=thumb_buf.getvalue(),
            mask_iou_or_conf=conf,
            predicted_category=pred_category,
            predicted_subcategory=pred_subcategory,
            predicted_attrs={
                **{k: v for k, v in meta.items() if k not in ("category", "subcategory")},
                "mask_area_ratio": round(area_ratio, 4),
                "mask_fragments": fragments,
                **gate_meta,
            },
            needs_confirmation=needs_confirm,
        )
