from functools import lru_cache
from typing import Annotated, Any, Literal

from pydantic import BeforeValidator, Field
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


def _parse_cors_origins(value: Any) -> list[str]:
    """Accept JSON arrays, comma-separated origin lists, or single URLs cleanly."""
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return []
        if raw.startswith("["):
            import json

            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(v).strip() for v in parsed if str(v).strip()]
        return [part.strip().strip('"').strip("'") for part in raw.split(",") if part.strip()]
    return ["http://localhost:5173", "http://127.0.0.1:5173"]


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "FitMirror API"
    app_env: Literal["development", "testing", "production"] = "development"
    api_v1_prefix: str = "/api/v1"

    database_url: str = Field(
        default="postgresql+asyncpg://fitmirror:fitmirror_dev_pw@127.0.0.1:5432/fitmirror"
    )
    database_pool_size: int = 5
    database_max_overflow: int = 10

    redis_url: str = Field(default="redis://127.0.0.1:6379/0")
    redis_require_aof: bool = True
    redis_socket_timeout_sec: float = 2.0

    # Private S3-compatible object storage (LocalStack/MinIO in dev/test; AWS ap-south-1 in prod)
    s3_bucket_name: str = "fitmirror-private-dev"
    s3_region: str = "ap-south-1"
    s3_endpoint_url: str | None = "http://127.0.0.1:4566"
    s3_access_key_id: str | None = "test"
    s3_secret_access_key: str | None = "test"
    s3_use_path_style: bool = True
    s3_sse_mode: Literal["none", "AES256", "aws:kms"] = "none"
    s3_kms_key_id: str | None = None
    s3_presign_put_ttl_seconds: int = 300
    s3_presign_portrait_get_ttl_seconds: int = 300
    s3_presign_preview_get_ttl_seconds: int = 900

    # Observability & informational cost telemetry (monitoring-only, never auto-restricts users)
    metrics_enabled: bool = True
    stuck_job_threshold_seconds: int = 300
    estimated_tryon_cost_usd: float = 0.04

    # Taskiq async worker & privacy/deletion lifecycle configuration
    taskiq_redis_url: str | None = None
    deletion_sla_hours: int = 72
    deletion_sla_alert_threshold_hours: int = 12
    unsaved_preview_ttl_days: int = 7

    # Profile upload & image sanitization / validation gate bounds (TQ-006 defaults)
    profile_upload_min_bytes: int = 1024
    profile_upload_max_bytes: int = 15_728_640
    profile_upload_ticket_ttl_seconds: int = 300
    image_max_pixels: int = 25_000_000
    image_min_short_edge_px: int = 512
    image_max_dimension_px: int = 8192
    image_blur_variance_min: float = 40.0
    image_brightness_min: float = 25.0
    image_brightness_max: float = 240.0
    yunet_onnx_path: str | None = None
    dwpose_onnx_path: str | None = None
    birefnet_onnx_path: str | None = None
    grounded_sam2_model_path: str | None = None
    florence2_model_path: str | None = None
    siglip2_model_path: str | None = None
    mediapipe_pose_task_path: str | None = None
    onnx_execution_providers: Annotated[
        list[str], NoDecode, BeforeValidator(_parse_cors_origins)
    ] = Field(default_factory=lambda: ["CPUExecutionProvider"])
    calibration_profile_path: str | None = None
    nsfw_model_enabled: bool = False

    # Garment preprocessing & SSRF URL import safeguards (ADR-005, TQ-007)
    garment_image_min_short_edge_px: int = 256
    url_import_connect_timeout_sec: float = 3.0
    url_import_read_timeout_sec: float = 5.0
    url_import_max_bytes: int = 1_048_576
    url_import_max_redirects: int = 3
    url_import_rate_limit_requests: int = 30
    url_import_rate_limit_window_seconds: int = 900

    # Virtual try-on engine, timeouts, retries & queue backpressure (M1.5)
    tryon_provider: Literal["vertex_ai", "fashn_vton_1_5", "mock_disabled"] = "vertex_ai"
    tryon_model_version: str = "virtual-try-on-001"
    vertex_ai_project_id: str | None = None
    vertex_ai_location: str = "asia-southeast1"
    vertex_ai_access_token: str | None = None
    tryon_job_timeout_seconds: float = 90.0
    tryon_transient_max_retries: int = 1
    tryon_queue_backpressure_threshold: int = 200
    tryon_default_resolution: str = "768x1024"
    fashn_vton_weights_path: str | None = None
    fashn_segmentation_free: bool = True
    fashn_allow_cpu_inference: bool = False
    tryon_c2pa_cert_path: str | None = None
    tryon_c2pa_key_path: str | None = None

    cors_origins: Annotated[list[str], NoDecode, BeforeValidator(_parse_cors_origins)] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    # JWT Ed25519 / EdDSA configuration
    jwt_private_key_pem: str | None = None
    jwt_public_key_pem: str | None = None
    jwt_issuer: str = "fitmirror-api"
    jwt_audience: str = "fitmirror-clients"
    jwt_access_ttl_seconds: int = 900  # 15 minutes
    refresh_token_ttl_days: int = 30

    # Argon2id configuration (OWASP baseline, bounded threadpool)
    argon2_memory_cost_kib: int = 65536
    argon2_time_cost: int = 3
    argon2_parallelism: int = 4
    argon2_hash_len: int = 32
    argon2_salt_len: int = 16
    argon2_max_workers: int = 4

    # Conservative abuse protection (no generation quotas or account caps)
    register_rate_limit_requests: int = 10
    register_rate_limit_window_seconds: int = 900
    login_backoff_threshold: int = 5
    login_backoff_base_seconds: int = 2
    login_backoff_max_seconds: int = 300
    login_backoff_window_seconds: int = 900

    # Non-PII audit hashing salt
    audit_hash_salt: str = "fitmirror-dev-audit-salt-change-in-prod"
    trust_proxy_headers: bool = False


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
