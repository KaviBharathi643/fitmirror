"""Try-on inference, output moderation, and provenance ports + DTOs."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal, Protocol, runtime_checkable

ProvenanceStatus = Literal["c2pa_signed", "iptc_only", "unsigned"]


class TryOnProviderError(Exception):
    """Structured error taxonomy for external or self-hosted virtual try-on inference."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


class ProviderTransientError(TryOnProviderError):
    """Retryable upstream failure (e.g., HTTP 429/503, GPU worker preemption)."""

    def __init__(self, message: str, *, code: str = "TRANSIENT_PROVIDER_503") -> None:
        super().__init__(code=code, message=message, retryable=True)


class ProviderTimeoutError(TryOnProviderError):
    """Inference exceeded configured hard deadline (proposed 90s)."""

    def __init__(self, message: str = "Try-on provider inference timed out.") -> None:
        super().__init__(code="PROVIDER_TIMEOUT", message=message, retryable=True)


class ProviderUnconfiguredError(TryOnProviderError):
    """Raised when live inference provider credentials/gate clearance are absent."""

    def __init__(self, message: str) -> None:
        super().__init__(code="PROVIDER_UNCONFIGURED", message=message, retryable=False)


class ProviderUnavailableError(TryOnProviderError):
    """Raised when local GPU/CUDA runtime or model dependencies are unavailable."""

    def __init__(self, message: str) -> None:
        super().__init__(code="PROVIDER_UNAVAILABLE", message=message, retryable=True)


class ProviderRejectedInputError(TryOnProviderError):
    """Non-retryable rejection from upstream safety or input validator."""

    def __init__(self, message: str, *, code: str = "PROVIDER_INPUT_REJECTED") -> None:
        super().__init__(code=code, message=message, retryable=False)


@dataclass(frozen=True, slots=True)
class TryOnGenerationRequest:
    """Inputs supplied to a TryOnProviderPort (uses original PersonRepresentation)."""

    person_image_bytes: bytes
    garment_image_bytes: bytes
    garment_category: str
    garment_subcategory: str
    framing_type: str
    target_resolution: str = "768x1024"
    force_regenerate: bool = False
    customization: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class TryOnGenerationResponse:
    """Raw generated output returned by a TryOnProviderPort prior to moderation."""

    image_bytes: bytes
    mime_type: str
    width_px: int
    height_px: int
    provider_id: str
    model_version: str
    estimated_cost_usd: Decimal | None = None


@dataclass(frozen=True, slots=True)
class ModerationOutcome:
    """Result of post-generation safety and image integrity inspection."""

    passed: bool
    reason_code: str | None = None
    reason_message: str | None = None


@dataclass(frozen=True, slots=True)
class ProvenanceOutcome:
    """Encoded image payload + exact achieved provenance status (never overclaimed)."""

    image_bytes: bytes
    width_px: int
    height_px: int
    provenance_status: ProvenanceStatus


@runtime_checkable
class TryOnProviderPort(Protocol):
    """Abstract virtual try-on provider separating domain workflows from model backends."""

    @property
    def provider_id(self) -> str: ...

    @property
    def model_version(self) -> str: ...

    async def generate(self, request: TryOnGenerationRequest) -> TryOnGenerationResponse: ...


@runtime_checkable
class OutputModerationPort(Protocol):
    """Safety gate inspecting generated imagery before persistence or URL exposure."""

    async def check_output(self, image_bytes: bytes) -> ModerationOutcome: ...


@runtime_checkable
class ProvenanceEmbedderPort(Protocol):
    """Post-encode provenance writer emitting C2PA and/or IPTC metadata."""

    async def finalize_image(self, image_bytes: bytes) -> ProvenanceOutcome: ...
