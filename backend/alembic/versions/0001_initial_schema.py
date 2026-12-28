"""Initial 18-table FitMirror PostgreSQL 16 schema and tenant-isolation triggers.

Implements docs/DATABASE_SCHEMA.md Section 6 cleanly:
- Extensions: pgcrypto, citext
- All 18 tables in dependency order
- Composite FKs including PostgreSQL 16 column-list ON DELETE SET NULL
- Partial & covering indexes
- fn_guard_cross_tenant_refs() and 4 triggers for shared-catalog/private-item isolation
- Deterministic idempotent Phase 1 studio model (4) & catalog garment (31) seed

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-28 12:30:00+05:30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.sql.elements import conv

from alembic import op
from app.seeds.catalog_seed import build_catalog_garment_rows, build_sample_profile_rows

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Extensions
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
    op.execute("CREATE EXTENSION IF NOT EXISTS citext")

    # 1. users
    op.create_table(
        "users",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("display_name", sa.String(length=100), nullable=False),
        sa.Column("role", sa.String(length=20), server_default=sa.text("'user'"), nullable=False),
        sa.Column("is_adult_confirmed", sa.Boolean(), nullable=False),
        sa.Column("adult_confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "account_status",
            sa.String(length=24),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column("token_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "tokens_valid_after",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.CheckConstraint("role IN ('user', 'admin')", name="role_valid"),
        sa.CheckConstraint("is_adult_confirmed = TRUE", name="adult_confirmed"),
        sa.CheckConstraint(
            "account_status IN ('active', 'suspended', 'pending_deletion')",
            name="account_status_valid",
        ),
    )
    op.create_index(
        "idx_users_active",
        "users",
        ["id"],
        unique=False,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 2. user_identities
    op.create_table(
        "user_identities",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "provider", sa.String(length=32), server_default=sa.text("'password'"), nullable=False
        ),
        sa.Column("identifier", postgresql.CITEXT(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=True),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE", name="fk_user_identities_user_id_users"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_user_identities"),
        sa.UniqueConstraint("provider", "identifier", name="uq_identities_provider_identifier"),
    )

    # 3. refresh_tokens
    op.create_table(
        "refresh_tokens",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("token_family_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("issued_token_version", sa.Integer(), nullable=False),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE", name="fk_refresh_tokens_user_id_users"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_refresh_tokens"),
        sa.UniqueConstraint("token_hash", name="uq_refresh_tokens_token_hash"),
    )
    op.create_index("idx_refresh_family", "refresh_tokens", ["token_family_id", "user_id"])

    # 4. revoked_access_tokens
    op.create_table(
        "revoked_access_tokens",
        sa.Column("jti", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_revoked_access_tokens_user_id_users",
        ),
        sa.PrimaryKeyConstraint("jti", name="pk_revoked_access_tokens"),
    )
    op.create_index("idx_revoked_jti_expiry", "revoked_access_tokens", ["expires_at"])

    # 5. user_preferences
    op.create_table(
        "user_preferences",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("location", sa.String(length=120), nullable=True),
        sa.Column(
            "preferred_categories",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column(
            "preferred_styles",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("theme", sa.String(length=10), server_default=sa.text("'light'"), nullable=False),
        sa.Column(
            "image_privacy_mode",
            sa.String(length=32),
            server_default=sa.text("'private_signed'"),
            nullable=False,
        ),
        sa.Column(
            "show_ai_badges", sa.Boolean(), server_default=sa.text("TRUE"), nullable=False
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_user_preferences_user_id_users",
        ),
        sa.PrimaryKeyConstraint("user_id", name="pk_user_preferences"),
        sa.CheckConstraint("theme IN ('light', 'dark')", name="theme_valid"),
    )

    # 6. person_profiles
    op.create_table(
        "person_profiles",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "is_sample_model", sa.Boolean(), server_default=sa.text("FALSE"), nullable=False
        ),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("framing_type", sa.String(length=20), nullable=False),
        sa.Column(
            "is_self_portrait_attested",
            sa.Boolean(),
            server_default=sa.text("TRUE"),
            nullable=False,
        ),
        sa.Column("original_s3_key", sa.Text(), nullable=True),
        sa.Column("original_sha256", sa.String(length=64), nullable=True),
        sa.Column("width_px", sa.Integer(), nullable=True),
        sa.Column("height_px", sa.Integer(), nullable=True),
        sa.Column(
            "validation_status",
            sa.String(length=24),
            server_default=sa.text("'pending_upload'"),
            nullable=False,
        ),
        sa.Column("pending_upload_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("pending_upload_sha256", sa.String(length=64), nullable=True),
        sa.Column("pending_upload_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejection_code", sa.String(length=64), nullable=True),
        sa.Column("rejection_message", sa.Text(), nullable=True),
        sa.Column("kms_key_context_id", sa.String(length=128), nullable=True),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_person_profiles_user_id_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_person_profiles"),
        sa.CheckConstraint(
            "framing_type IN ('upper_body', 'full_body')",
            name="framing_valid",
        ),
        sa.CheckConstraint(
            "validation_status IN ('pending_upload', 'validating', 'ready', 'rejected', 'failed')",
            name="validation_status_valid",
        ),
        sa.CheckConstraint(
            "(is_sample_model = TRUE AND user_id IS NULL) OR "
            "(is_sample_model = FALSE AND user_id IS NOT NULL)",
            name=conv("ck_profile_sample_owner"),
        ),
    )
    op.create_index(
        "idx_profiles_user_active",
        "person_profiles",
        ["user_id", sa.text("created_at DESC")],
        unique=False,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 7. person_representations
    op.create_table(
        "person_representations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("person_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("repr_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'computing'"), nullable=False
        ),
        sa.Column("canonical_s3_key", sa.Text(), nullable=False),
        sa.Column("canonical_alt_s3_key", sa.Text(), nullable=True),
        sa.Column("pose_keypoints_s3_key", sa.Text(), nullable=False),
        sa.Column("silhouette_mask_s3_key", sa.Text(), nullable=False),
        sa.Column("face_mask_s3_key", sa.Text(), nullable=True),
        sa.Column("torso_bbox_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("TRUE"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["person_profile_id"],
            ["person_profiles.id"],
            ondelete="CASCADE",
            name="fk_person_representations_person_profile_id_person_profiles",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_person_representations"),
        sa.CheckConstraint(
            "status IN ('computing', 'ready', 'failed', 'superseded')",
            name="status_valid",
        ),
        sa.UniqueConstraint("person_profile_id", "repr_version", name="uq_person_repr_version"),
        sa.UniqueConstraint("id", "person_profile_id", name="uq_person_repr_id_profile"),
    )
    op.create_index(
        "uq_active_person_repr",
        "person_representations",
        ["person_profile_id"],
        unique=True,
        postgresql_where=sa.text("is_active = TRUE"),
    )

    # 8. garments
    op.create_table(
        "garments",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("owner_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "is_system_catalog", sa.Boolean(), server_default=sa.text("FALSE"), nullable=False
        ),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("category", sa.String(length=24), nullable=False),
        sa.Column("subcategory", sa.String(length=48), nullable=False),
        sa.Column(
            "is_tryon_supported", sa.Boolean(), server_default=sa.text("FALSE"), nullable=False
        ),
        sa.Column(
            "extraction_status",
            sa.String(length=28),
            server_default=sa.text("'pending_upload'"),
            nullable=False,
        ),
        sa.Column("pending_upload_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("pending_upload_sha256", sa.String(length=64), nullable=True),
        sa.Column("pending_upload_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("user_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("color", sa.String(length=64), nullable=True),
        sa.Column("color_hex", sa.String(length=7), nullable=True),
        sa.Column("pattern", sa.String(length=32), nullable=True),
        sa.Column("sleeve_type", sa.String(length=24), nullable=True),
        sa.Column("style_type", sa.String(length=32), nullable=True),
        sa.Column("fit_type", sa.String(length=24), nullable=True),
        sa.Column("brand", sa.String(length=80), nullable=True),
        sa.Column("price_inr", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column(
            "import_source",
            sa.String(length=24),
            server_default=sa.text("'Upload'"),
            nullable=False,
        ),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("garment_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "predicted_attrs_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["owner_user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_garments_owner_user_id_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_garments"),
        sa.CheckConstraint(
            "category IN ('upper_body', 'lower_body', 'outerwear', 'other')",
            name="category_valid",
        ),
        sa.CheckConstraint(
            "extraction_status IN "
            "('pending_upload', 'processing', 'needs_confirmation', 'ready', 'rejected')",
            name="extraction_status_valid",
        ),
        sa.CheckConstraint(
            "(is_system_catalog = TRUE AND owner_user_id IS NULL) OR "
            "(is_system_catalog = FALSE AND owner_user_id IS NOT NULL)",
            name=conv("ck_garment_catalog_owner"),
        ),
    )
    op.create_index(
        "idx_garments_owner_active",
        "garments",
        ["owner_user_id", "category", "is_tryon_supported"],
        unique=False,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 9. garment_assets
    op.create_table(
        "garment_assets",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("garment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("asset_role", sa.String(length=28), nullable=False),
        sa.Column("s3_key", sa.Text(), nullable=False),
        sa.Column("mime_type", sa.String(length=32), nullable=False),
        sa.Column("width_px", sa.Integer(), nullable=False),
        sa.Column("height_px", sa.Integer(), nullable=False),
        sa.Column("mask_iou_or_conf", postgresql.REAL(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["garment_id"],
            ["garments.id"],
            ondelete="CASCADE",
            name="fk_garment_assets_garment_id_garments",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_garment_assets"),
        sa.CheckConstraint(
            "asset_role IN ('sanitized_original', 'isolated_clean', "
            "'segmentation_mask', 'thumbnail')",
            name="asset_role_valid",
        ),
    )

    # 10. wardrobe_items
    op.create_table(
        "wardrobe_items",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("garment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "added_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE", name="fk_wardrobe_items_user_id_users"
        ),
        sa.ForeignKeyConstraint(
            ["garment_id"],
            ["garments.id"],
            ondelete="CASCADE",
            name="fk_wardrobe_items_garment_id_garments",
        ),
        sa.PrimaryKeyConstraint("user_id", "garment_id", name="pk_wardrobe_items"),
    )

    # 11. tryon_jobs (fk_tryon_jobs_cached_result_owner added after tryon_results)
    op.create_table(
        "tryon_jobs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("person_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("person_repr_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("garment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column(
            "force_regenerate", sa.Boolean(), server_default=sa.text("FALSE"), nullable=False
        ),
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'queued'"), nullable=False
        ),
        sa.Column("cache_hit", sa.Boolean(), server_default=sa.text("FALSE"), nullable=False),
        sa.Column("cached_result_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("cache_key", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model_version", sa.String(length=64), nullable=False),
        sa.Column(
            "customization_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("attempt_count", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "queued_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("estimated_cost_usd", sa.Numeric(precision=10, scale=5), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE", name="fk_tryon_jobs_user_id_users"
        ),
        sa.ForeignKeyConstraint(
            ["person_profile_id"],
            ["person_profiles.id"],
            ondelete="CASCADE",
            name="fk_tryon_jobs_person_profile_id_person_profiles",
        ),
        sa.ForeignKeyConstraint(
            ["person_repr_id", "person_profile_id"],
            ["person_representations.id", "person_representations.person_profile_id"],
            ondelete="CASCADE",
            name="fk_jobs_repr_profile",
        ),
        sa.ForeignKeyConstraint(
            ["garment_id"],
            ["garments.id"],
            ondelete="CASCADE",
            name="fk_tryon_jobs_garment_id_garments",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_tryon_jobs"),
        sa.UniqueConstraint(
            "id", "user_id", "person_profile_id", "garment_id", name="uq_jobs_owner_inputs"
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'processing', 'moderating', 'retrying', "
            "'succeeded', 'failed', 'timed_out', 'cancelled')",
            name="status_valid",
        ),
        sa.CheckConstraint(
            "cache_hit = TRUE OR cached_result_id IS NULL",
            name=conv("ck_tryon_jobs_cache_result"),
        ),
    )
    op.create_index(
        "idx_jobs_user_status",
        "tryon_jobs",
        ["user_id", sa.text("queued_at DESC")],
        unique=False,
        postgresql_include=["status", "garment_id"],
    )
    op.create_index(
        "uq_jobs_idempotency",
        "tryon_jobs",
        ["user_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    # 12. tryon_results
    op.create_table(
        "tryon_results",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("person_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("garment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("preview_s3_key", sa.Text(), nullable=False),
        sa.Column("width_px", sa.Integer(), nullable=False),
        sa.Column("height_px", sa.Integer(), nullable=False),
        sa.Column(
            "provenance_status",
            sa.String(length=32),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column(
            "moderation_status",
            sa.String(length=24),
            server_default=sa.text("'passed'"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE", name="fk_tryon_results_user_id_users"
        ),
        sa.ForeignKeyConstraint(
            ["person_profile_id"],
            ["person_profiles.id"],
            ondelete="CASCADE",
            name="fk_tryon_results_person_profile_id_person_profiles",
        ),
        sa.ForeignKeyConstraint(
            ["garment_id"],
            ["garments.id"],
            ondelete="CASCADE",
            name="fk_tryon_results_garment_id_garments",
        ),
        sa.ForeignKeyConstraint(
            ["job_id", "user_id", "person_profile_id", "garment_id"],
            [
                "tryon_jobs.id",
                "tryon_jobs.user_id",
                "tryon_jobs.person_profile_id",
                "tryon_jobs.garment_id",
            ],
            ondelete="CASCADE",
            name="fk_results_job_owner_inputs",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_tryon_results"),
        sa.UniqueConstraint("job_id", name="uq_tryon_results_job_id"),
        sa.UniqueConstraint("id", "user_id", name="uq_results_id_user"),
        sa.CheckConstraint(
            "provenance_status IN ('pending', 'c2pa_signed', 'iptc_only', 'unsigned')",
            name="provenance_status_valid",
        ),
        sa.CheckConstraint(
            "moderation_status IN ('passed', 'blocked')",
            name="moderation_status_valid",
        ),
    )
    op.create_index(
        "idx_results_unsaved_expiry",
        "tryon_results",
        ["expires_at"],
        unique=False,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # Deferred PostgreSQL 16 column-list ON DELETE SET NULL FK on tryon_jobs -> tryon_results
    op.execute(
        """
        ALTER TABLE tryon_jobs
            ADD CONSTRAINT fk_tryon_jobs_cached_result_owner
            FOREIGN KEY (cached_result_id, user_id)
            REFERENCES tryon_results (id, user_id)
            ON DELETE SET NULL (cached_result_id)
        """
    )

    # 13. generation_cache
    op.create_table(
        "generation_cache",
        sa.Column("cache_key", sa.String(length=64), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("result_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("hit_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_generation_cache_user_id_users",
        ),
        sa.ForeignKeyConstraint(
            ["result_id", "user_id"],
            ["tryon_results.id", "tryon_results.user_id"],
            ondelete="CASCADE",
            name="fk_cache_result_owner",
        ),
        sa.PrimaryKeyConstraint("cache_key", name="pk_generation_cache"),
    )

    # 14. outfits (adds PG 16 column-list ON DELETE SET NULL explicitly below)
    op.create_table(
        "outfits",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("person_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_result_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("saved_image_s3_key", sa.Text(), nullable=False),
        sa.Column(
            "customization_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE", name="fk_outfits_user_id_users"
        ),
        sa.ForeignKeyConstraint(
            ["person_profile_id"],
            ["person_profiles.id"],
            ondelete="CASCADE",
            name="fk_outfits_person_profile_id_person_profiles",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_outfits"),
        sa.UniqueConstraint("id", "user_id", name="uq_outfits_id_user"),
    )
    op.execute(
        """
        ALTER TABLE outfits
            ADD CONSTRAINT fk_outfits_source_result_owner
            FOREIGN KEY (source_result_id, user_id)
            REFERENCES tryon_results (id, user_id)
            ON DELETE SET NULL (source_result_id)
        """
    )

    # 15. outfit_items
    op.create_table(
        "outfit_items",
        sa.Column("outfit_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("slot", sa.String(length=20), nullable=False),
        sa.Column("garment_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "item_snapshot_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["outfit_id", "user_id"],
            ["outfits.id", "outfits.user_id"],
            ondelete="CASCADE",
            name="fk_outfit_items_outfit_owner",
        ),
        sa.ForeignKeyConstraint(
            ["garment_id"],
            ["garments.id"],
            ondelete="SET NULL",
            name="fk_outfit_items_garment_id_garments",
        ),
        sa.PrimaryKeyConstraint("outfit_id", "slot", name="pk_outfit_items"),
        sa.CheckConstraint(
            "slot IN ('upper_body', 'lower_body', 'outerwear')",
            name="slot_valid",
        ),
    )

    # 16. consent_records
    op.create_table(
        "consent_records",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("consent_type", sa.String(length=40), nullable=False),
        sa.Column("policy_version", sa.String(length=24), nullable=False),
        sa.Column("granted", sa.Boolean(), nullable=False),
        sa.Column("ip_prefix", sa.String(length=45), nullable=True),
        sa.Column(
            "granted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_consent_records_user_id_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_consent_records"),
    )

    # 17. deletion_requests
    op.create_table(
        "deletion_requests",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("actor_user_hash", sa.String(length=64), nullable=False),
        sa.Column("target_type", sa.String(length=24), nullable=False),
        sa.Column("target_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "s3_keys_to_purge",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "status", sa.String(length=24), server_default=sa.text("'pending'"), nullable=False
        ),
        sa.Column(
            "requested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.Column("sla_deadline_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("s3_purged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("kms_shredded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="SET NULL",
            name="fk_deletion_requests_user_id_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_deletion_requests"),
        sa.CheckConstraint(
            "target_type IN ('account', 'person_profile', 'garment', 'outfit', 'tryon_result')",
            name="target_type_valid",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 's3_purged', 'completed', 'failed_retry')",
            name="status_valid",
        ),
    )
    op.create_index(
        "idx_deletions_pending",
        "deletion_requests",
        ["sla_deadline_at"],
        unique=False,
        postgresql_where=sa.text("status IN ('pending', 's3_purged', 'failed_retry')"),
    )

    # 18. audit_logs
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("actor_user_hash", sa.String(length=64), nullable=True),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("resource_type", sa.String(length=32), nullable=True),
        sa.Column("resource_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("outcome", sa.String(length=24), nullable=False),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_audit_logs"),
        sa.CheckConstraint("outcome IN ('success', 'denied', 'error')", name="outcome_valid"),
    )

    # Cross-tenant isolation triggers allowing shared sample models and system catalog garments
    op.execute(
        """
        CREATE OR REPLACE FUNCTION fn_guard_cross_tenant_refs()
        RETURNS TRIGGER AS $$
        BEGIN
            IF TG_TABLE_NAME IN ('tryon_jobs', 'outfits') THEN
                IF NOT EXISTS (
                    SELECT 1 FROM person_profiles p
                    WHERE p.id = NEW.person_profile_id
                      AND (p.user_id = NEW.user_id OR p.is_sample_model = TRUE)
                ) THEN
                    RAISE EXCEPTION 'cross-tenant person_profile_id rejected on %', TG_TABLE_NAME
                        USING ERRCODE = '23514';
                END IF;
            END IF;

            IF TG_TABLE_NAME = 'tryon_jobs' THEN
                IF NEW.cached_result_id IS NOT NULL THEN
                    IF NOT EXISTS (
                        SELECT 1 FROM tryon_results r
                        WHERE r.id = NEW.cached_result_id
                          AND r.user_id = NEW.user_id
                          AND r.person_profile_id = NEW.person_profile_id
                          AND r.garment_id = NEW.garment_id
                    ) THEN
                        RAISE EXCEPTION
                            'cached_result_id input/owner mismatch rejected on tryon_jobs'
                            USING ERRCODE = '23514';
                    END IF;
                END IF;
            END IF;

            IF TG_TABLE_NAME IN ('tryon_jobs', 'wardrobe_items', 'outfit_items') THEN
                IF NEW.garment_id IS NOT NULL THEN
                    IF NOT EXISTS (
                        SELECT 1 FROM garments g
                        WHERE g.id = NEW.garment_id
                          AND (g.owner_user_id = NEW.user_id OR g.is_system_catalog = TRUE)
                    ) THEN
                        RAISE EXCEPTION 'cross-tenant garment_id rejected on %', TG_TABLE_NAME
                            USING ERRCODE = '23514';
                    END IF;
                END IF;
            END IF;

            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )

    op.execute(
        """
        CREATE TRIGGER trg_tryon_jobs_tenant_guard
            BEFORE INSERT OR UPDATE ON tryon_jobs
            FOR EACH ROW EXECUTE FUNCTION fn_guard_cross_tenant_refs();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_outfits_tenant_guard
            BEFORE INSERT OR UPDATE ON outfits
            FOR EACH ROW EXECUTE FUNCTION fn_guard_cross_tenant_refs();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_outfit_items_tenant_guard
            BEFORE INSERT OR UPDATE ON outfit_items
            FOR EACH ROW EXECUTE FUNCTION fn_guard_cross_tenant_refs();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_wardrobe_tenant_guard
            BEFORE INSERT OR UPDATE ON wardrobe_items
            FOR EACH ROW EXECUTE FUNCTION fn_guard_cross_tenant_refs();
        """
    )

    # Idempotent catalog seed (4 studio models + 31 catalog garments)
    person_profiles_tbl = sa.table(
        "person_profiles",
        sa.column("id", postgresql.UUID(as_uuid=True)),
        sa.column("user_id", postgresql.UUID(as_uuid=True)),
        sa.column("is_sample_model", sa.Boolean()),
        sa.column("name", sa.String()),
        sa.column("framing_type", sa.String()),
        sa.column("is_self_portrait_attested", sa.Boolean()),
        sa.column("original_s3_key", sa.Text()),
        sa.column("original_sha256", sa.String()),
        sa.column("width_px", sa.Integer()),
        sa.column("height_px", sa.Integer()),
        sa.column("validation_status", sa.String()),
        sa.column("metadata_json", postgresql.JSONB()),
    )
    op.execute(
        postgresql.insert(person_profiles_tbl)
        .values(build_sample_profile_rows())
        .on_conflict_do_nothing(index_elements=["id"])
    )

    garments_tbl = sa.table(
        "garments",
        sa.column("id", postgresql.UUID(as_uuid=True)),
        sa.column("owner_user_id", postgresql.UUID(as_uuid=True)),
        sa.column("is_system_catalog", sa.Boolean()),
        sa.column("name", sa.String()),
        sa.column("category", sa.String()),
        sa.column("subcategory", sa.String()),
        sa.column("is_tryon_supported", sa.Boolean()),
        sa.column("extraction_status", sa.String()),
        sa.column("color", sa.String()),
        sa.column("color_hex", sa.String()),
        sa.column("pattern", sa.String()),
        sa.column("sleeve_type", sa.String()),
        sa.column("style_type", sa.String()),
        sa.column("fit_type", sa.String()),
        sa.column("brand", sa.String()),
        sa.column("price_inr", sa.Numeric()),
        sa.column("import_source", sa.String()),
        sa.column("source_url", sa.Text()),
        sa.column("garment_version", sa.Integer()),
        sa.column("predicted_attrs_json", postgresql.JSONB()),
    )
    op.execute(
        postgresql.insert(garments_tbl)
        .values(build_catalog_garment_rows())
        .on_conflict_do_nothing(index_elements=["id"])
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_wardrobe_tenant_guard ON wardrobe_items")
    op.execute("DROP TRIGGER IF EXISTS trg_outfit_items_tenant_guard ON outfit_items")
    op.execute("DROP TRIGGER IF EXISTS trg_outfits_tenant_guard ON outfits")
    op.execute("DROP TRIGGER IF EXISTS trg_tryon_jobs_tenant_guard ON tryon_jobs")
    op.execute("DROP FUNCTION IF EXISTS fn_guard_cross_tenant_refs()")

    op.drop_table("audit_logs")
    op.drop_index("idx_deletions_pending", table_name="deletion_requests")
    op.drop_table("deletion_requests")
    op.drop_table("consent_records")
    op.drop_table("outfit_items")
    op.drop_constraint("fk_outfits_source_result_owner", "outfits", type_="foreignkey")
    op.drop_table("outfits")
    op.drop_table("generation_cache")
    op.drop_constraint("fk_tryon_jobs_cached_result_owner", "tryon_jobs", type_="foreignkey")
    op.drop_index("idx_results_unsaved_expiry", table_name="tryon_results")
    op.drop_table("tryon_results")
    op.drop_index("uq_jobs_idempotency", table_name="tryon_jobs")
    op.drop_index("idx_jobs_user_status", table_name="tryon_jobs")
    op.drop_table("tryon_jobs")
    op.drop_table("wardrobe_items")
    op.drop_table("garment_assets")
    op.drop_index("idx_garments_owner_active", table_name="garments")
    op.drop_table("garments")
    op.drop_index("uq_active_person_repr", table_name="person_representations")
    op.drop_table("person_representations")
    op.drop_index("idx_profiles_user_active", table_name="person_profiles")
    op.drop_table("person_profiles")
    op.drop_table("user_preferences")
    op.drop_index("idx_revoked_jti_expiry", table_name="revoked_access_tokens")
    op.drop_table("revoked_access_tokens")
    op.drop_index("idx_refresh_family", table_name="refresh_tokens")
    op.drop_table("refresh_tokens")
    op.drop_table("user_identities")
    op.drop_index("idx_users_active", table_name="users")
    op.drop_table("users")
