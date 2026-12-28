from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, CITEXT
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class User(Base):
    """Canonical FitMirror user account entity (no account-cap or quota columns)."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'admin')", name="role_valid"),
        CheckConstraint("is_adult_confirmed = TRUE", name="adult_confirmed"),
        CheckConstraint(
            "account_status IN ('active', 'suspended', 'pending_deletion')",
            name="account_status_valid",
        ),
        Index(
            "idx_users_active",
            "id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'user'"))
    is_adult_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    adult_confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    account_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'active'")
    )
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    tokens_valid_after: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("clock_timestamp()")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class UserIdentity(Base):
    """Decoupled auth credentials (email+password in V1; extensible post-testing)."""

    __tablename__ = "user_identities"
    __table_args__ = (
        UniqueConstraint("provider", "identifier", name="uq_identities_provider_identifier"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    provider: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'password'")
    )
    identifier: Mapped[str] = mapped_column(CITEXT(), nullable=False)
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class RefreshToken(Base):
    """Hashed rotating refresh token (Option B family revocation + issued_token_version)."""

    __tablename__ = "refresh_tokens"
    __table_args__ = (
        Index("idx_refresh_family", "token_family_id", "user_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    token_family_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    issued_token_version: Mapped[int] = mapped_column(Integer, nullable=False)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class RevokedAccessToken(Base):
    """Authoritative PostgreSQL store for single-session logged-out JWT JTIs."""

    __tablename__ = "revoked_access_tokens"
    __table_args__ = (
        Index("idx_revoked_jti_expiry", "expires_at"),
    )

    jti: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class UserPreference(Base):
    """1:1 user profile/UI preferences replacing Phase 1 LocalStorage slices."""

    __tablename__ = "user_preferences"
    __table_args__ = (CheckConstraint("theme IN ('light', 'dark')", name="theme_valid"),)

    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    location: Mapped[str | None] = mapped_column(String(120), nullable=True)
    preferred_categories: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    preferred_styles: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    theme: Mapped[str] = mapped_column(String(10), nullable=False, server_default=text("'light'"))
    image_privacy_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'private_signed'")
    )
    show_ai_badges: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("TRUE")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
