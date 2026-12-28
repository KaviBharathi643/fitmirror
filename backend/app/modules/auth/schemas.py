"""Pydantic schemas for /api/v1/auth endpoints (API_SPECIFICATION.md §2)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, field_validator


class RegisterRequest(BaseModel):
    """Open registration payload requiring explicit 18+ age attestation."""

    email: EmailStr
    password: str
    display_name: str = Field(min_length=2, max_length=100)
    is_adult_confirmed: bool
    accepted_terms_version: str = Field(default="v1-2026-12", min_length=1, max_length=24)

    @field_validator("display_name")
    @classmethod
    def validate_display_name_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 2:
            raise ValueError("display_name must contain at least 2 non-whitespace characters.")
        return stripped


class LoginRequest(BaseModel):
    """Email/password authentication payload."""

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(BaseModel):
    """Opaque single-use refresh token rotation payload."""

    refresh_token: str = Field(min_length=16, max_length=512)


class LogoutRequest(BaseModel):
    """Session logout payload supporting single-session and all-sessions revocation."""

    refresh_token: str | None = Field(default=None, min_length=16, max_length=512)
    all_sessions: bool = False


class AuthUserOut(BaseModel):
    """Public user summary returned in register/login responses."""

    id: UUID
    display_name: str
    email: str
    role: str
    is_adult_confirmed: bool
    created_at: datetime


class AuthTokensOut(BaseModel):
    """Issued Ed25519 access token and opaque 256-bit refresh token pair."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class AuthResponse(BaseModel):
    """Standard registration/login response envelope."""

    user: AuthUserOut
    tokens: AuthTokensOut


class RefreshResponse(BaseModel):
    """Token rotation response envelope."""

    tokens: AuthTokensOut
