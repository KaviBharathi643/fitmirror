"""Deterministic binary image sanitization, EXIF/GPS stripping, and canonical sizing.

Implements SECURITY_AND_PRIVACY.md §3.2 & AI_ENGINE_SPEC.md §2–3.1:
- Magic-byte verification ignoring extensions and HTTP Content-Type headers.
- Decompression-bomb cap (Pillow MAX_IMAGE_PIXELS) + full decode verification.
- Orientation normalization (ImageOps.exif_transpose) prior to stripping 100% of
  EXIF, GPS, XMP, IPTC, ICC profiles, and trailing bytes.
- Aspect-preserving 768x1024 canonical portrait WebP preparation.
"""

from __future__ import annotations

import hashlib
import warnings
from dataclasses import dataclass
from io import BytesIO
from typing import Literal

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.config import Settings

CANONICAL_WIDTH_PX = 768
CANONICAL_HEIGHT_PX = 1024
CANONICAL_PAD_COLOR_RGB = (248, 250, 252)


class SanitizationError(Exception):
    """Raised when uploaded image bytes fail security or integrity sanitization."""

    def __init__(self, *, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class SanitizedImageResult:
    """EXIF-free, validated raster outputs ready for validation gates and storage."""

    detected_format: Literal["JPEG", "PNG", "WEBP"]
    sanitized_original_bytes: bytes
    original_sha256: str
    width_px: int
    height_px: int
    canonical_768x1024_bytes: bytes
    rgb_array: np.ndarray


def detect_image_magic_bytes(raw_bytes: bytes) -> Literal["JPEG", "PNG", "WEBP"]:
    """Identify authentic JPEG, PNG, or WebP signatures from header bytes alone."""
    if len(raw_bytes) < 12:
        raise SanitizationError(
            code="UNSUPPORTED_IMAGE_FORMAT",
            message="File is too small or corrupted to be a valid JPEG, PNG, or WebP image.",
        )
    if raw_bytes[:3] == b"\xff\xd8\xff":
        return "JPEG"
    if raw_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        return "PNG"
    if raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        return "WEBP"
    raise SanitizationError(
        code="UNSUPPORTED_IMAGE_FORMAT",
        message="Unsupported image file signature. Upload a genuine JPEG, PNG, or WebP photo.",
    )


def sanitize_uploaded_image(
    raw_bytes: bytes,
    *,
    settings: Settings,
    min_short_edge_px: int | None = None,
) -> SanitizedImageResult:
    """Verify magic bytes, guard bombs, strip EXIF/GPS, and re-encode WebP + 768x1024."""
    effective_min_edge = (
        settings.image_min_short_edge_px if min_short_edge_px is None else min_short_edge_px
    )
    if (
        len(raw_bytes) < settings.profile_upload_min_bytes
        or len(raw_bytes) > settings.profile_upload_max_bytes
    ):
        raise SanitizationError(
            code="INVALID_IMAGE_SIZE",
            message="Uploaded file size must be between 1 KB and 15 MB.",
        )

    detected_format = detect_image_magic_bytes(raw_bytes)

    previous_limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = settings.image_max_pixels
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            try:
                with Image.open(BytesIO(raw_bytes)) as verify_img:
                    verify_img.verify()

                with Image.open(BytesIO(raw_bytes)) as decoded_img:
                    decoded_img.load()
                    oriented = ImageOps.exif_transpose(decoded_img)
                    width_px, height_px = oriented.size

                    if (
                        width_px > settings.image_max_dimension_px
                        or height_px > settings.image_max_dimension_px
                    ):
                        raise SanitizationError(
                            code="IMAGE_DIMENSIONS_TOO_LARGE",
                            message="Image dimensions exceed maximum supported resolution.",
                        )
                    if min(width_px, height_px) < effective_min_edge:
                        raise SanitizationError(
                            code="IMAGE_DIMENSIONS_TOO_SMALL",
                            message=(f"Image short edge must be at least {effective_min_edge} px."),
                        )

                    if oriented.mode in ("RGBA", "LA", "PA"):
                        bg = Image.new("RGB", oriented.size, CANONICAL_PAD_COLOR_RGB)
                        alpha = oriented.convert("RGBA")
                        bg.paste(alpha, mask=alpha.getchannel("A"))
                        rgb_img = bg
                    elif oriented.mode != "RGB":
                        rgb_img = oriented.convert("RGB")
                    else:
                        rgb_img = oriented

                    # Reconstruct from raw pixels to drop EXIF, GPS, XMP, ICC & trailing bytes
                    clean_img = Image.frombytes("RGB", rgb_img.size, rgb_img.tobytes())
                    orig_buf = BytesIO()
                    clean_img.save(orig_buf, format="WEBP", quality=92, method=4)
                    sanitized_bytes = orig_buf.getvalue()

                    canonical_img = ImageOps.pad(
                        clean_img,
                        (CANONICAL_WIDTH_PX, CANONICAL_HEIGHT_PX),
                        method=Image.Resampling.LANCZOS,
                        color=CANONICAL_PAD_COLOR_RGB,
                    )
                    canon_buf = BytesIO()
                    canonical_img.save(canon_buf, format="WEBP", quality=92, method=4)
                    canonical_bytes = canon_buf.getvalue()

                    rgb_array = np.asarray(clean_img, dtype=np.uint8)
            except (
                Image.DecompressionBombError,
                Image.DecompressionBombWarning,
            ) as exc:
                raise SanitizationError(
                    code="IMAGE_DECOMPRESSION_BOMB",
                    message="Image pixel count exceeds safety limit.",
                ) from exc
            except SanitizationError:
                raise
            except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
                raise SanitizationError(
                    code="MALFORMED_IMAGE_FILE",
                    message="Image file could not be decoded cleanly.",
                ) from exc
    finally:
        Image.MAX_IMAGE_PIXELS = previous_limit

    return SanitizedImageResult(
        detected_format=detected_format,
        sanitized_original_bytes=sanitized_bytes,
        original_sha256=hashlib.sha256(sanitized_bytes).hexdigest(),
        width_px=width_px,
        height_px=height_px,
        canonical_768x1024_bytes=canonical_bytes,
        rgb_array=rgb_array,
    )
