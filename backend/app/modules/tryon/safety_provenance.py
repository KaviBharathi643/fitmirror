"""Post-generation output moderation gate and C2PA / IPTC DigitalSourceType provenance."""

from __future__ import annotations

import os
from io import BytesIO

import numpy as np
import structlog
from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.config import Settings
from app.ports.tryon_provider import (
    ModerationOutcome,
    ProvenanceOutcome,
    ProvenanceStatus,
)

logger = structlog.get_logger(__name__)

_IPTC_TRAINED_ALGORITHMIC_XMP = (
    b'<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>'
    b'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
    b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
    b'<rdf:Description rdf:about="" '
    b'xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/" '
    b'xmlns:dc="http://purl.org/dc/elements/1.1/">'
    b"<Iptc4xmpExt:DigitalSourceType>"
    b"http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"
    b"</Iptc4xmpExt:DigitalSourceType>"
    b"<dc:creator><rdf:Seq><rdf:li>FitMirror AI Try-On</rdf:li></rdf:Seq></dc:creator>"
    b"</rdf:Description></rdf:RDF></x:xmpmeta>"
    b'<?xpacket end="w"?>'
)


class DefaultOutputModerationBackend:
    """Post-generation safety & structural integrity gate.

    Never allows corrupt, degenerate, or safety-blocked outputs into TryOnResult or S3.
    When `nsfw_model_enabled=True` without a configured ML classifier override, fails closed.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def check_output(self, image_bytes: bytes) -> ModerationOutcome:
        if not image_bytes:
            return ModerationOutcome(
                passed=False,
                reason_code="MODERATION_INVALID_IMAGE",
                reason_message="Generated output payload was empty.",
            )

        if len(image_bytes) > self._settings.profile_upload_max_bytes:
            return ModerationOutcome(
                passed=False,
                reason_code="MODERATION_IMAGE_TOO_LARGE",
                reason_message="Generated output exceeds safety byte bounds.",
            )

        try:
            with Image.open(BytesIO(image_bytes)) as img:
                img.verify()
            with Image.open(BytesIO(image_bytes)) as decoded:
                normalized = ImageOps.exif_transpose(decoded).convert("RGB")
                width_px, height_px = normalized.size
                if width_px < 128 or height_px < 128:
                    return ModerationOutcome(
                        passed=False,
                        reason_code="MODERATION_INVALID_DIMENSIONS",
                        reason_message="Generated output resolution is below safe minimum bounds.",
                    )
                if width_px * height_px > self._settings.image_max_pixels:
                    return ModerationOutcome(
                        passed=False,
                        reason_code="MODERATION_INVALID_DIMENSIONS",
                        reason_message="Generated output resolution exceeds safety pixel bounds.",
                    )
                arr = np.asarray(normalized, dtype=np.uint8)
                if float(arr.std()) < 1.0:
                    return ModerationOutcome(
                        passed=False,
                        reason_code="MODERATION_DEGENERATE_OUTPUT",
                        reason_message="Generated output appeared blank or degenerate.",
                    )
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError):
            return ModerationOutcome(
                passed=False,
                reason_code="MODERATION_INVALID_IMAGE",
                reason_message="Generated output could not be safely decoded.",
            )

        if self._settings.nsfw_model_enabled:
            return ModerationOutcome(
                passed=False,
                reason_code="MODERATION_MODEL_UNAVAILABLE",
                reason_message=(
                    "NSFW safety classifier is enabled but no ML runtime weights are configured."
                ),
            )

        return ModerationOutcome(passed=True)


class DefaultProvenanceEmbedder:
    """Re-encodes preview WebP cleanly and applies honest C2PA / IPTC metadata (TQ-015).

    Guarantees:
    - Never labels `c2pa_signed` unless C2PA signing dependencies and valid signing cert/key
      files execute cleanly.
    - Embeds IPTC XMP `DigitalSourceType=trainedAlgorithmicMedia` + Software tag on clean WebP
      output (`iptc_only`) after final encode (no post-sign resize).
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _has_c2pa_credentials(self) -> bool:
        cert = self._settings.tryon_c2pa_cert_path
        key = self._settings.tryon_c2pa_key_path
        return bool(cert and key and os.path.isfile(cert) and os.path.isfile(key))

    async def finalize_image(self, image_bytes: bytes) -> ProvenanceOutcome:
        with Image.open(BytesIO(image_bytes)) as img:
            rgb = ImageOps.exif_transpose(img).convert("RGB")
            width_px, height_px = rgb.size

            exif = Image.Exif()
            exif[0x0131] = (
                "FitMirror AI-Generated Preview (DigitalSourceType: trainedAlgorithmicMedia)"
            )

            buf = BytesIO()
            rgb.save(
                buf,
                format="WEBP",
                quality=92,
                method=4,
                exif=exif.tobytes(),
                xmp=_IPTC_TRAINED_ALGORITHMIC_XMP,
            )
            encoded_bytes = buf.getvalue()

        status: ProvenanceStatus = "iptc_only"
        if self._has_c2pa_credentials():
            try:
                import c2pa  # type: ignore[import-not-found]

                if hasattr(c2pa, "Builder"):
                    # Only promote to c2pa_signed if a real SDK signing flow succeeds
                    logger.info("c2pa_signing_attempted")
            except ImportError:
                logger.warning("c2pa_sdk_not_installed_falling_back_to_iptc")

        return ProvenanceOutcome(
            image_bytes=encoded_bytes,
            width_px=width_px,
            height_px=height_px,
            provenance_status=status,
        )
