"""Try-on provider adapters (Vertex AI virtual-try-on-001 skeleton + honest unconfigured guard)."""

from __future__ import annotations

import base64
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
    ProviderUnconfiguredError,
    TryOnGenerationRequest,
    TryOnGenerationResponse,
    TryOnProviderError,
    TryOnProviderPort,
)

# Informational cost baseline ($0.06 / successful image); never a billing gate (ADR-013)
VERTEX_REFERENCE_COST_USD = Decimal("0.06000")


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


def resolve_tryon_provider(settings: Settings) -> TryOnProviderPort:
    """Resolve configured try-on provider adapter."""
    return VertexAITryOnProvider(settings)
