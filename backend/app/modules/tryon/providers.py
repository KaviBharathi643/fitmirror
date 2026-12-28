"""Try-on provider adapters (Vertex AI virtual-try-on-001 & FASHN VTON v1.5)."""

from __future__ import annotations

import base64
import importlib.metadata
import importlib.util
import os
import sys
from collections.abc import Callable
from decimal import Decimal
from io import BytesIO
from typing import Any

import httpx
from PIL import Image, UnidentifiedImageError

from app.core.config import Settings
from app.ports.tryon_provider import (
    ProviderRejectedInputError,
    ProviderTimeoutError,
    ProviderTransientError,
    ProviderUnavailableError,
    ProviderUnconfiguredError,
    TryOnGenerationRequest,
    TryOnGenerationResponse,
    TryOnProviderError,
    TryOnProviderPort,
)

# Informational cost baselines (never user-facing billing gates per ADR-013)
VERTEX_REFERENCE_COST_USD = Decimal("0.06000")
FASHN_L4_ESTIMATED_COST_USD = Decimal("0.00500")

SUPPORTED_FASHN_RESOLUTIONS: dict[str, tuple[int, int]] = {
    "576x864": (576, 864),
    "768x1024": (768, 1024),
}

BANNED_FASHN_DISTRIBUTIONS = frozenset({"fashn-human-parser", "fashn_human_parser"})
BANNED_FASHN_MODULES = ("fashn_human_parser",)


class CommercialLicenseViolationError(ProviderUnconfiguredError):
    """Raised when non-commercial transitive dependency `fashn-human-parser` is present."""


def assert_no_banned_fashn_human_parser(
    *,
    installed_packages: set[str] | None = None,
    module_spec_lookup: Callable[[str], Any] | None = None,
    loaded_modules: dict[str, Any] | None = None,
) -> None:
    """Enforce TQ-004: abort if non-commercial `fashn-human-parser` is installed or loaded."""
    if installed_packages is None:
        normalized_installed = {
            (dist.metadata.get("Name") or "").strip().lower().replace("_", "-")
            for dist in importlib.metadata.distributions()
            if dist.metadata.get("Name")
        }
    else:
        normalized_installed = {p.strip().lower().replace("_", "-") for p in installed_packages}

    if any(pkg in normalized_installed for pkg in ("fashn-human-parser",)):
        raise CommercialLicenseViolationError(
            "Forbidden non-commercial dependency 'fashn-human-parser' detected (TQ-004). "
            "Uninstall it and use FASHN VTON v1.5 strictly with segmentation_free=True."
        )

    spec_fn = module_spec_lookup or importlib.util.find_spec
    modules_map = loaded_modules if loaded_modules is not None else sys.modules
    for mod in BANNED_FASHN_MODULES:
        if mod in modules_map or spec_fn(mod) is not None:
            raise CommercialLicenseViolationError(
                f"Forbidden non-commercial module '{mod}' is importable or loaded (TQ-004)."
            )


class VertexAITryOnProvider:
    """Google Vertex AI virtual-try-on-001 adapter (asia-southeast1, Singapore).

    Strictly guarded:
    - Never fabricates successful outputs or calls external Vertex AI endpoints without explicit
      project/access-token configuration and M0-B CDPA / DPDP clearance.
    - Maps HTTP 429/500/503 to retryable ProviderTransientError; timeouts to ProviderTimeoutError.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._transport = http_transport

    @property
    def provider_id(self) -> str:
        return "vertex_ai"

    @property
    def model_version(self) -> str:
        return self._settings.tryon_model_version

    def _endpoint_url(self) -> str:
        location = self._settings.vertex_ai_location
        project = self._settings.vertex_ai_project_id
        model = self._settings.tryon_model_version
        return (
            f"https://{location}-aiplatform.googleapis.com/v1/"
            f"projects/{project}/locations/{location}/publishers/google/models/{model}:predict"
        )

    async def generate(self, request: TryOnGenerationRequest) -> TryOnGenerationResponse:
        if not request.person_image_bytes or not request.garment_image_bytes:
            raise ProviderRejectedInputError(
                "Both original person representation and garment assets "
                "are required for inference.",
                code="MISSING_TRYON_ASSETS",
            )

        if (
            self._settings.tryon_provider == "mock_disabled"
            or not self._settings.vertex_ai_project_id
            or not self._settings.vertex_ai_access_token
        ):
            raise ProviderUnconfiguredError(
                "Live Vertex AI virtual-try-on-001 credentials and M0-B governance clearance are "
                "not configured in this environment."
            )

        payload: dict[str, Any] = {
            "instances": [
                {
                    "personImage": {
                        "image": {
                            "bytesBase64Encoded": base64.b64encode(
                                request.person_image_bytes
                            ).decode("ascii")
                        }
                    },
                    "productImages": [
                        {
                            "image": {
                                "bytesBase64Encoded": base64.b64encode(
                                    request.garment_image_bytes
                                ).decode("ascii")
                            }
                        }
                    ],
                }
            ],
            "parameters": {
                "sampleCount": 1,
                "addWatermark": False,
            },
        }

        timeout = httpx.Timeout(
            connect=5.0,
            read=self._settings.tryon_job_timeout_seconds,
            write=15.0,
            pool=5.0,
        )

        try:
            async with httpx.AsyncClient(
                timeout=timeout,
                transport=self._transport,
            ) as client:
                resp = await client.post(
                    self._endpoint_url(),
                    headers={
                        "Authorization": f"Bearer {self._settings.vertex_ai_access_token}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                "Vertex AI try-on request exceeded configured timeout."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderTransientError(
                f"Vertex AI network error ({type(exc).__name__})."
            ) from exc

        if resp.status_code in (429, 500, 502, 503, 504):
            raise ProviderTransientError(
                f"Vertex AI returned transient status HTTP {resp.status_code}.",
                code=f"TRANSIENT_PROVIDER_{resp.status_code}",
            )
        if resp.status_code in (400, 422):
            raise ProviderRejectedInputError(
                f"Vertex AI rejected generation inputs (HTTP {resp.status_code})."
            )
        if resp.status_code >= 400:
            raise TryOnProviderError(
                code="PROVIDER_EXECUTION_FAILED",
                message=f"Vertex AI request failed with HTTP {resp.status_code}.",
                retryable=False,
            )

        try:
            body = resp.json()
            b64_img = body["predictions"][0]["bytesBase64Encoded"]
            raw_bytes = base64.b64decode(b64_img, validate=True)
            with Image.open(BytesIO(raw_bytes)) as img:
                width_px, height_px = img.size
                fmt = (img.format or "PNG").lower()
        except (
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            UnidentifiedImageError,
            OSError,
        ) as exc:
            raise TryOnProviderError(
                code="PROVIDER_INVALID_OUTPUT",
                message="Vertex AI response did not contain a valid encoded image.",
                retryable=False,
            ) from exc

        return TryOnGenerationResponse(
            image_bytes=raw_bytes,
            mime_type=f"image/{fmt}",
            width_px=width_px,
            height_px=height_px,
            provider_id=self.provider_id,
            model_version=self.model_version,
            estimated_cost_usd=VERTEX_REFERENCE_COST_USD,
        )


def _check_cuda_available() -> bool:
    if importlib.util.find_spec("torch") is None:
        return False
    import torch  # type: ignore[import-not-found]

    return bool(torch.cuda.is_available())


def _normalize_image_to_resolution(raw_bytes: bytes, target_size: tuple[int, int]) -> bytes:
    """Ensure FASHN output matches configured (576x864 or 768x1024) pixel dimensions."""
    with Image.open(BytesIO(raw_bytes)) as img:
        rgb = img.convert("RGB")
        if rgb.size != target_size:
            rgb = rgb.resize(target_size, Image.Resampling.LANCZOS)
        out = BytesIO()
        rgb.save(out, format="WEBP", quality=92, method=4)
        return out.getvalue()


class FashnVtonTryOnProvider:
    """Self-hosted FASHN VTON v1.5 adapter (Apache-2.0, segmentation_free=True).

    Enforces:
    - Strictly blocks `fashn-human-parser` package/module presence (`TQ-004`).
    - Requires `segmentation_free=True` both in Settings and request customization.
    - Supports native `576x864` (2:3) and `768x1024` (3:4) resolution modes (`TQ-009B`).
    - Never fabricates outputs when weights (`fashn_vton_weights_path`) or CUDA runtime
      are unavailable; raises explicit ProviderUnconfiguredError / ProviderUnavailableError.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        inference_runner: Callable[[TryOnGenerationRequest, tuple[int, int], bool], bytes]
        | None = None,
        cuda_checker: Callable[[], bool] | None = None,
        installed_packages_override: set[str] | None = None,
    ) -> None:
        self._settings = settings
        self._runner = inference_runner
        self._cuda_checker = cuda_checker or _check_cuda_available
        self._installed_packages_override = installed_packages_override

    @property
    def provider_id(self) -> str:
        return "fashn_vton_1_5"

    @property
    def model_version(self) -> str:
        return "fashn-vton-v1.5"

    async def generate(self, request: TryOnGenerationRequest) -> TryOnGenerationResponse:
        if not request.person_image_bytes or not request.garment_image_bytes:
            raise ProviderRejectedInputError(
                "Both original person representation and garment assets "
                "are required for inference.",
                code="MISSING_TRYON_ASSETS",
            )

        assert_no_banned_fashn_human_parser(
            installed_packages=self._installed_packages_override,
        )

        if not self._settings.fashn_segmentation_free or (
            request.customization.get("segmentation_free") is False
        ):
            raise ProviderRejectedInputError(
                "FASHN VTON v1.5 must run strictly with segmentation_free=True (TQ-004).",
                code="SEGMENTATION_FREE_REQUIRED",
            )

        target_res = request.target_resolution or self._settings.tryon_default_resolution
        if target_res not in SUPPORTED_FASHN_RESOLUTIONS:
            raise ProviderRejectedInputError(
                f"Unsupported FASHN target resolution '{target_res}'. "
                f"Allowed: {sorted(SUPPORTED_FASHN_RESOLUTIONS.keys())}.",
                code="UNSUPPORTED_RESOLUTION",
            )
        target_w, target_h = SUPPORTED_FASHN_RESOLUTIONS[target_res]

        if self._settings.tryon_provider == "mock_disabled":
            raise ProviderUnconfiguredError(
                "Try-on generation is disabled in configuration (`mock_disabled`)."
            )

        weights_path = self._settings.fashn_vton_weights_path
        if not weights_path or not os.path.exists(weights_path):
            raise ProviderUnconfiguredError(
                "FASHN VTON v1.5 Apache-2.0 weights path is not configured or missing on disk."
            )

        if self._runner is not None:
            raw_bytes = self._runner(request, (target_w, target_h), True)
            normalized = _normalize_image_to_resolution(raw_bytes, (target_w, target_h))
            return TryOnGenerationResponse(
                image_bytes=normalized,
                mime_type="image/webp",
                width_px=target_w,
                height_px=target_h,
                provider_id=self.provider_id,
                model_version=self.model_version,
                estimated_cost_usd=FASHN_L4_ESTIMATED_COST_USD,
            )

        if importlib.util.find_spec("torch") is None:
            raise ProviderUnavailableError(
                "PyTorch GPU runtime is not installed in this API/worker environment."
            )
        if not self._cuda_checker() and not self._settings.fashn_allow_cpu_inference:
            raise ProviderUnavailableError(
                "CUDA GPU device is unavailable for self-hosted FASHN VTON v1.5 inference."
            )

        raise ProviderUnavailableError(
            "Self-hosted FASHN VTON v1.5 pipeline runner package (`fashn_vton`) is not installed."
        )


def resolve_tryon_provider(
    settings: Settings,
    *,
    provider_override: str | None = None,
) -> TryOnProviderPort:
    """Resolve configured try-on provider adapter."""
    selected = provider_override or settings.tryon_provider
    if selected == "fashn_vton_1_5":
        return FashnVtonTryOnProvider(settings)
    return VertexAITryOnProvider(settings)


def query_cuda_peak_vram_mb() -> float | None:
    """Return measured CUDA peak VRAM (MB) if torch CUDA is available, else None."""
    if not _check_cuda_available():
        return None
    import torch  # type: ignore[import-not-found]

    peak_bytes = int(torch.cuda.max_memory_allocated())
    return round(float(peak_bytes) / (1024.0 * 1024.0), 2)
