"""Cryptographic utilities: Argon2id password hashing, Ed25519 JWTs, and opaque tokens."""

from __future__ import annotations

import asyncio
import hashlib
import secrets
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import load_pem_private_key, load_pem_public_key

from app.core.config import Settings
from app.core.errors import ErrorDetail, FitMirrorAPIError

# Local top-breached >=10-char password deny list + weak-sequence heuristics.
# Zero raw passwords ever leave the service.
BREACHED_PASSWORD_DENYLIST: frozenset[str] = frozenset(
    {
        "1234567890",
        "0123456789",
        "12345678901",
        "123456789012",
        "9876543210",
        "password123",
        "password1234",
        "password12345",
        "password!123",
        "passw0rd123",
        "p@ssw0rd123",
        "qwerty1234",
        "qwerty12345",
        "qwertyuiop",
        "qwertyuiop1",
        "letmein123",
        "letmein1234",
        "welcome123",
        "welcome1234",
        "admin12345",
        "administrator",
        "iloveyou123",
        "sunshine123",
        "princess123",
        "football123",
        "baseball123",
        "dragon1234",
        "trustno123",
        "changeme123",
        "fitmirror123",
        "1q2w3e4r5t",
        "1qaz2wsx3edc",
        "abc1234567",
        "abcd123456",
        "monkey1234",
        "shadow1234",
        "master1234",
        "superman123",
        "batman1234",
        "test123456",
    }
)


@dataclass(frozen=True, slots=True)
class AccessTokenClaims:
    """Validated Ed25519 JWT access token payload."""

    user_id: UUID
    role: str
    token_version: int
    jti: UUID
    iat: int
    exp: int


class SecurityManager:
    """Coordinates Argon2id threadpool work, Ed25519 JWT lifecycle, and hashing."""

    def __init__(self, settings: Settings, *, require_jwt_keys: bool = True) -> None:
        self._settings = settings
        self._hasher = PasswordHasher(
            time_cost=settings.argon2_time_cost,
            memory_cost=settings.argon2_memory_cost_kib,
            parallelism=settings.argon2_parallelism,
            hash_len=settings.argon2_hash_len,
            salt_len=settings.argon2_salt_len,
            type=Type.ID,
        )
        self._executor = ThreadPoolExecutor(
            max_workers=settings.argon2_max_workers,
            thread_name_prefix="fitmirror-argon2",
        )
        # Constant-time fallback hash with identical Argon2id work factor
        self._dummy_hash = self._hasher.hash("fitmirror-dummy-timing-calibration-secret")
        self._private_key, self._public_key = self._load_or_generate_ed25519_keys(
            settings,
            require_jwt_keys=require_jwt_keys,
        )

    @staticmethod
    def _load_or_generate_ed25519_keys(
        settings: Settings,
        *,
        require_jwt_keys: bool = True,
    ) -> tuple[Ed25519PrivateKey, Ed25519PublicKey]:
        if settings.jwt_private_key_pem and settings.jwt_public_key_pem:
            priv_pem = settings.jwt_private_key_pem.replace("\\n", "\n").encode("utf-8")
            pub_pem = settings.jwt_public_key_pem.replace("\\n", "\n").encode("utf-8")
            priv = load_pem_private_key(priv_pem, password=None)
            pub = load_pem_public_key(pub_pem)
            if not isinstance(priv, Ed25519PrivateKey) or not isinstance(pub, Ed25519PublicKey):
                raise ValueError("Configured JWT keys must be Ed25519 keys.")
            return priv, pub

        if require_jwt_keys and settings.app_env == "production":
            raise ValueError(
                "jwt_private_key_pem and jwt_public_key_pem must be configured in production."
            )

        priv = Ed25519PrivateKey.generate()
        return priv, priv.public_key()

    def close(self) -> None:
        """Shutdown bounded Argon2id worker pool cleanly."""
        self._executor.shutdown(wait=False)

    @staticmethod
    def validate_password_policy(password: str, email: str | None = None) -> None:
        """Enforce length (10-128), diversity, and local breached-password checks."""
        if len(password) < 10 or len(password) > 128:
            raise FitMirrorAPIError(
                status_code=422,
                code="VALIDATION_ERROR",
                message="Password must be between 10 and 128 characters.",
                details=[
                    ErrorDetail(
                        field="password",
                        issue="Password length must be between 10 and 128 characters.",
                    )
                ],
            )

        normalized = password.strip().lower()
        if (
            normalized in BREACHED_PASSWORD_DENYLIST
            or len(set(password)) < 3
            or normalized in "01234567890123456789"
            or normalized in "98765432109876543210"
        ):
            raise FitMirrorAPIError(
                status_code=422,
                code="VALIDATION_ERROR",
                message="Password is too common or appears in known data breaches.",
                details=[
                    ErrorDetail(
                        field="password",
                        issue="Choose a stronger password that is not commonly breached.",
                    )
                ],
            )

        if email:
            local_part = email.split("@", 1)[0].strip().lower()
            if local_part and local_part in normalized and len(normalized) <= len(local_part) + 2:
                raise FitMirrorAPIError(
                    status_code=422,
                    code="VALIDATION_ERROR",
                    message="Password cannot closely match your email address.",
                    details=[
                        ErrorDetail(
                            field="password",
                            issue="Do not use your email identifier as your password.",
                        )
                    ],
                )

    def _verify_sync(self, stored_hash: str, password: str) -> bool:
        try:
            return self._hasher.verify(stored_hash, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    async def hash_password(self, password: str) -> str:
        """Hash password using Argon2id inside the bounded threadpool."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, self._hasher.hash, password)

    async def verify_password(self, stored_hash: str, password: str) -> bool:
        """Verify password against stored Argon2id digest in bounded threadpool."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, self._verify_sync, stored_hash, password)

    async def verify_dummy_password(self, password: str) -> None:
        """Run constant-work Argon2id verification on unknown email login attempts."""
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(self._executor, self._verify_sync, self._dummy_hash, password)

    def create_access_token(
        self,
        *,
        user_id: UUID,
        role: str,
        token_version: int,
        now: datetime | None = None,
    ) -> tuple[str, UUID, datetime]:
        """Sign an Ed25519/EdDSA JWT containing no PII claims."""
        issued_at = now or datetime.now(UTC)
        expires_at = issued_at + timedelta(seconds=self._settings.jwt_access_ttl_seconds)
        jti = uuid4()
        payload = {
            "sub": str(user_id),
            "role": role,
            "ver": token_version,
            "jti": str(jti),
            "iat": int(issued_at.timestamp()),
            "exp": int(expires_at.timestamp()),
            "iss": self._settings.jwt_issuer,
            "aud": self._settings.jwt_audience,
        }
        encoded = jwt.encode(payload, self._private_key, algorithm="EdDSA")
        return encoded, jti, expires_at

    def decode_access_token(self, token: str) -> AccessTokenClaims:
        """Validate Ed25519 signature, expiration, issuer, audience, and required claims."""
        try:
            payload = jwt.decode(
                token,
                self._public_key,
                algorithms=["EdDSA"],
                issuer=self._settings.jwt_issuer,
                audience=self._settings.jwt_audience,
                options={"require": ["sub", "role", "ver", "jti", "iat", "exp", "iss", "aud"]},
            )
            user_id = UUID(str(payload["sub"]))
            jti = UUID(str(payload["jti"]))
            ver = int(payload["ver"])
            role = str(payload["role"])
            iat = int(payload["iat"])
            exp = int(payload["exp"])
            if ver < 1 or role not in ("user", "admin"):
                raise ValueError("Invalid token claims")
            return AccessTokenClaims(
                user_id=user_id,
                role=role,
                token_version=ver,
                jti=jti,
                iat=iat,
                exp=exp,
            )
        except jwt.ExpiredSignatureError as exc:
            raise FitMirrorAPIError(
                status_code=401,
                code="AUTH_TOKEN_EXPIRED",
                message="Access token has expired.",
            ) from exc
        except (jwt.PyJWTError, ValueError, TypeError) as exc:
            raise FitMirrorAPIError(
                status_code=401,
                code="AUTH_INVALID_TOKEN",
                message="Invalid authentication token.",
            ) from exc

    @staticmethod
    def generate_refresh_token() -> tuple[str, str]:
        """Generate a 256-bit random opaque secret and its SHA-256 hex digest."""
        raw_secret = secrets.token_urlsafe(32)
        return raw_secret, SecurityManager.hash_refresh_token(raw_secret)

    @staticmethod
    def hash_refresh_token(raw_secret: str) -> str:
        """Compute deterministic SHA-256 hex digest for opaque refresh token storage."""
        return hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()

    def hash_actor_id(self, user_id: UUID) -> str:
        """Compute salted non-PII SHA-256 actor hash for audit and deletion logs."""
        raw = f"{self._settings.audit_hash_salt}:{user_id}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()
