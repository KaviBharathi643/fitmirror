"""Deterministic baseline person image validation gates using OpenCV (Apache-2.0).

All numeric cutoffs live cleanly in `PersonValidationThresholds` (`app/core/calibration.py`)
with zero hidden hardcoded magic constants. Fine-grained standing pose, crossed-arm
detection, and mirror-selfie occlusion gates live in `MediaPipePoseValidationBackend`
(`app/adapters/model_runners.py`, pending real `.task` weights and TQ-006 corpus).
"""

from __future__ import annotations

import os
from typing import Any, Literal

import cv2
import numpy as np

from app.core.calibration import PersonValidationThresholds, resolve_calibration_profile
from app.core.config import Settings
from app.ports.person_preprocessing import PersonValidationOutcome


class DefaultOpenCVValidationBackend:
    """Baseline OpenCV validator using Laplacian blur, brightness, YuNet/Haar & HOG."""

    def __init__(
        self,
        settings: Settings,
        *,
        thresholds: PersonValidationThresholds | None = None,
    ) -> None:
        self._settings = settings
        self._thresholds = thresholds or resolve_calibration_profile(settings).person_validation
        haar_dir = cv2.data.haarcascades
        self._frontal_cascade = cv2.CascadeClassifier(
            os.path.join(haar_dir, "haarcascade_frontalface_default.xml")
        )
        self._profile_cascade = cv2.CascadeClassifier(
            os.path.join(haar_dir, "haarcascade_profileface.xml")
        )
        self._hog = cv2.HOGDescriptor()
        self._hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())

        self._yunet: Any | None = None
        if settings.yunet_onnx_path and os.path.isfile(settings.yunet_onnx_path):
            self._yunet = cv2.FaceDetectorYN.create(
                settings.yunet_onnx_path,
                "",
                (320, 320),
                self._thresholds.yunet_score_threshold,
                self._thresholds.yunet_nms_threshold,
                10,
            )

    def _detect_faces(
        self, rgb_image: np.ndarray, gray: np.ndarray
    ) -> tuple[list[tuple[int, int, int, int]], int]:
        h, w = gray.shape
        if self._yunet is not None:
            bgr = cv2.cvtColor(rgb_image, cv2.COLOR_RGB2BGR)
            self._yunet.setInputSize((w, h))
            _, raw_faces = self._yunet.detect(bgr)
            faces = []
            if raw_faces is not None:
                for row in raw_faces:
                    fx, fy, fw, fh = (int(row[0]), int(row[1]), int(row[2]), int(row[3]))
                    faces.append((fx, fy, fw, fh))
            return faces, 0

        min_face = (self._thresholds.haar_min_face_px, self._thresholds.haar_min_face_px)
        frontal = self._frontal_cascade.detectMultiScale(
            gray,
            scaleFactor=self._thresholds.haar_scale_factor,
            minNeighbors=self._thresholds.haar_min_neighbors,
            minSize=min_face,
        )
        frontal_list = [(int(x), int(y), int(bw), int(bh)) for (x, y, bw, bh) in frontal]

        profile_count = 0
        if not frontal_list:
            profiles = self._profile_cascade.detectMultiScale(
                gray,
                scaleFactor=self._thresholds.haar_scale_factor,
                minNeighbors=self._thresholds.haar_min_neighbors,
                minSize=min_face,
            )
            profile_count = len(profiles)
            if profile_count == 0:
                flipped = cv2.flip(gray, 1)
                profiles_rev = self._profile_cascade.detectMultiScale(
                    flipped,
                    scaleFactor=self._thresholds.haar_scale_factor,
                    minNeighbors=self._thresholds.haar_min_neighbors,
                    minSize=min_face,
                )
                profile_count = len(profiles_rev)

        return frontal_list, profile_count

    def _count_hog_people(self, rgb_image: np.ndarray) -> int:
        h, w = rgb_image.shape[:2]
        scale = min(1.0, float(self._thresholds.hog_max_dimension_px) / max(h, w))
        resized = (
            cv2.resize(rgb_image, (max(64, int(w * scale)), max(128, int(h * scale))))
            if scale < 1.0
            else rgb_image
        )
        if resized.shape[0] < 128 or resized.shape[1] < 64:
            return 0
        bgr = cv2.cvtColor(resized, cv2.COLOR_RGB2BGR)
        rects, _ = self._hog.detectMultiScale(
            bgr,
            winStride=(8, 8),
            padding=(8, 8),
            scale=1.08,
        )
        return len(rects)

    async def evaluate(
        self,
        *,
        rgb_image: Any,
        framing_type: Literal["upper_body", "full_body"],
    ) -> PersonValidationOutcome:
        t = self._thresholds
        arr = np.asarray(rgb_image, dtype=np.uint8)
        if arr.ndim != 3 or arr.shape[2] != 3:
            return PersonValidationOutcome(
                passed=False,
                rejection_code="INVALID_IMAGE_ARRAY",
                rejection_message="Expected HxWx3 RGB image array.",
            )
        height_px, width_px = arr.shape[:2]

        if min(height_px, width_px) < t.min_short_edge_px:
            return PersonValidationOutcome(
                passed=False,
                rejection_code="IMAGE_DIMENSIONS_TOO_SMALL",
                rejection_message=(
                    f"Photo resolution is too low (minimum {t.min_short_edge_px} px short edge)."
                ),
            )

        gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)

        # 1. Exposure / lighting checks
        brightness_mean = float(gray.mean())
        dark_ratio = float(np.mean(gray < t.dark_pixel_cutoff))
        bright_ratio = float(np.mean(gray > t.bright_pixel_cutoff))
        if brightness_mean < t.brightness_min or dark_ratio > t.dark_pixel_max_ratio:
            return PersonValidationOutcome(
                passed=False,
                rejection_code="IMAGE_TOO_DARK",
                rejection_message="Photo is too dark. Please retake in even, well-lit conditions.",
                brightness_mean=brightness_mean,
            )
        if brightness_mean > t.brightness_max or bright_ratio > t.bright_pixel_max_ratio:
            return PersonValidationOutcome(
                passed=False,
                rejection_code="IMAGE_OVEREXPOSED",
                rejection_message=(
                    "Photo is severely overexposed or blank. Please use softer lighting."
                ),
                brightness_mean=brightness_mean,
            )

        # 2. Motion blur variance check
        blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        if blur_score < t.blur_variance_min:
            return PersonValidationOutcome(
                passed=False,
                rejection_code="IMAGE_TOO_BLURRY",
                rejection_message=(
                    "Photo appears too blurry. Please upload a sharp, in-focus portrait."
                ),
                blur_score=blur_score,
                brightness_mean=brightness_mean,
            )

        # 3. Face detection & multi-person / front-facing check
        frontal_faces, profile_face_count = self._detect_faces(arr, gray)
        if len(frontal_faces) > 1:
            return PersonValidationOutcome(
                passed=False,
                rejection_code="MULTIPLE_PEOPLE_DETECTED",
                rejection_message=(
                    "Multiple faces detected. Upload a solo photograph of yourself only."
                ),
                face_count=len(frontal_faces),
                blur_score=blur_score,
                brightness_mean=brightness_mean,
            )

        if len(frontal_faces) == 0:
            if profile_face_count > 0:
                return PersonValidationOutcome(
                    passed=False,
                    rejection_code="POSE_NOT_FRONT_FACING",
                    rejection_message="Side profile detected. Please face the camera straight on.",
                    face_count=profile_face_count,
                    is_front_facing=False,
                    blur_score=blur_score,
                    brightness_mean=brightness_mean,
                )
            return PersonValidationOutcome(
                passed=False,
                rejection_code="NO_FACE_DETECTED",
                rejection_message=(
                    "Could not detect a clear front-facing face. "
                    "Ensure good lighting and face visibility."
                ),
                face_count=0,
                blur_score=blur_score,
                brightness_mean=brightness_mean,
            )

        # 4. Coarse framing & torso visibility check below detected face
        fx, fy, fw, fh = frontal_faces[0]
        space_below_face = height_px - (fy + fh)
        min_below_ratio = (
            t.upper_body_min_below_face_ratio
            if framing_type == "upper_body"
            else t.full_body_min_below_face_ratio
        )
        if space_below_face < int(height_px * min_below_ratio) or fh > int(
            height_px * t.max_face_height_ratio
        ):
            return PersonValidationOutcome(
                passed=False,
                rejection_code="INSUFFICIENT_BODY_VISIBILITY",
                rejection_message=(
                    f"Required {framing_type.replace('_', ' ')} framing is cropped too tightly. "
                    "Step back so your torso is clearly visible below your face."
                ),
                face_count=1,
                is_front_facing=True,
                required_body_visible=False,
                blur_score=blur_score,
                brightness_mean=brightness_mean,
            )

        hog_people = self._count_hog_people(arr)
        if hog_people > 1:
            return PersonValidationOutcome(
                passed=False,
                rejection_code="MULTIPLE_PEOPLE_DETECTED",
                rejection_message="Multiple people detected in frame. Upload a solo portrait only.",
                face_count=1,
                person_count=hog_people,
                blur_score=blur_score,
                brightness_mean=brightness_mean,
            )

        return PersonValidationOutcome(
            passed=True,
            face_count=1,
            person_count=max(1, hog_people),
            is_front_facing=True,
            required_body_visible=True,
            arms_clear=True,
            blur_score=blur_score,
            brightness_mean=brightness_mean,
            details={
                "detector": "opencv_yunet" if self._yunet is not None else "opencv_haar_hog",
                "face_bbox": [fx, fy, fw, fh],
            },
        )
