# FitMirror — PostgreSQL Database Schema Specification (`DATABASE_SCHEMA.md`)

> **Status:** Stage B Technical Blueprint (Documentation Only — Migrations & DB Provisioning Not Started).
>
> **Core Engine:** PostgreSQL 16 + SQLAlchemy 2.0 (`asyncpg`) + Alembic **[Confirmed (`TECHNOLOGY_DECISIONS.md §3`)]**.
>
> **Unrestricted V1 Policy Guarantee (`ADR-003`, `ADR-012`, `ADR-013`):** This schema intentionally contains **NO** account-cap locks/triggers, **NO** daily/monthly/total generation quota counters, **NO** credit balance or reservation/rollback ledgers, **NO** subscription tiers, and **NO** payment transaction tables. Every registered user can create unrestricted profiles, wardrobe items, outfits, and unlimited concurrent/repeated try-on generations.

---

## 1. Design Principles & Phase 1 Alignment

1. **Zero Raw Media in PostgreSQL (`ADR-014`):** PostgreSQL stores metadata, validation flags, S3 object keys, deterministic cache hashes, and consent/deletion states—**never** raw portrait images, masks, or large tensors. Keeping binaries strictly in S3 `ap-south-1` ensures 72-hour S3 byte deletion is deterministic without bloating WAL/PITR snapshots.
2. **Unified Sample + User-Owned Catalog & Models (`FR-PROF-005`, `FR-WARD-001`):** Phase 1 includes 4 built-in studio models (`SAMPLE_PEOPLE`) and 31 built-in garments (`SAMPLE_GARMENTS`). Using nullable `user_id` with `is_system_catalog = true` / `is_sample_model = true` allows foreign keys on `wardrobe_items`, `tryon_jobs`, and `outfit_items` to reference both built-in starter assets and user-uploaded items seamlessly without duplicating tables.
3. **Two-Phase Deletion (`ADR-014`):** Deletion sets `deleted_at = NOW()` synchronously at `T = 0` (immediately blocking API visibility and signed-URL issuance), followed by async S3 erasure + PostgreSQL hard `DELETE` within 72 hours.
4. **Forward-Compatible Multi-Slot Outfits (`ADR-009`, `ADR-017`):** V1 enforces single upper-body try-on (`slot = 'upper_body'`), while `outfit_items` models `(outfit_id, slot)` relationally so lower-body and outerwear layering plug in post-V1 without breaking V1 tables.

---

## 2. Entity Relationship Overview

```mermaid
erDiagram
    USERS ||--o{ USER_IDENTITIES : "has auth methods"
    USERS ||--o{ REFRESH_TOKENS : "holds sessions"
    USERS ||--o| USER_PREFERENCES : "settings & UI prefs"
    USERS ||--o{ CONSENT_RECORDS : "grants DPDP consents"
    USERS ||--o{ PERSON_PROFILES : "owns self-profiles"
    PERSON_PROFILES ||--o{ PERSON_REPRESENTATIONS : "caches pose & masks"
    USERS ||--o{ GARMENTS : "uploads custom garments"
    GARMENTS ||--o{ GARMENT_ASSETS : "stores clean/mask images"
    USERS ||--o{ WARDROBE_ITEMS : "pins garments"
    GARMENTS ||--o{ WARDROBE_ITEMS : "appears in wardrobe"
    USERS ||--o{ TRYON_JOBS : "submits unlimited jobs"
    PERSON_PROFILES ||--o{ TRYON_JOBS : "selected person"
    PERSON_REPRESENTATIONS ||--o{ TRYON_JOBS : "cached repr used"
    GARMENTS ||--o{ TRYON_JOBS : "target garment"
    TRYON_JOBS ||--o| TRYON_RESULTS : "produces preview"
    GENERATION_CACHE ||--o{ TRYON_JOBS : "serves cache hits"
    TRYON_RESULTS ||--o| GENERATION_CACHE : "populates cache"
    USERS ||--o{ OUTFITS : "saves outfits"
    OUTFITS ||--o{ OUTFIT_ITEMS : "references garments"
    GARMENTS ||--o{ OUTFIT_ITEMS : "included in outfit"
    TRYON_RESULTS |o--o{ OUTFITS : "derived from preview"
    USERS ||--o{ DELETION_REQUESTS : "requests 72h purge"
    AUDIT_LOGS }o--o| USERS : "pseudonymous tombstone ref"
```

---

## 3. Table Catalog & Justifications

| Table | Purpose & Justification | Ownership / Isolation |
| :--- | :--- | :--- |
| **`users`** | Canonical user account entity (`id`, `display_name`, `role`, `is_adult_confirmed`, `account_status`, `deleted_at`). No account-cap or quota columns. | Root tenant (`id = user_id`) |
| **`user_identities`** | Decouples auth credentials (`provider = 'password'`, normalized `email`, `password_hash`) from `users` so future post-testing OAuth/OTP (`ADR-003`, `ADR-017`) adds rows without schema rewrites. | `user_id` FK |
| **`refresh_tokens`** | Tracks hashed opaque rotating refresh tokens (`token_hash`, `token_family_id`) for family revocation on token reuse and logout across web/mobile devices (`ADR-018`). | `user_id` FK |
| **`user_preferences`** | Persists non-secret profile/app settings migrating Phase 1 LocalStorage (`location`, `preferred_categories`, `preferred_styles`, `theme`, `image_privacy_mode`, `show_ai_badges`). | `user_id` PK/FK |
| **`person_profiles`** | Stores built-in sample models (`user_id IS NULL, is_sample_model = true`) and user-owned self-portrait profiles (`upper_body` or `full_body`), validation state, and optional KMS DEK reference (`TQ-013`). | `user_id` nullable (`NULL` = shared system sample) |
| **`person_representations`** | Versioned reusable preprocessing outputs (`canonical_s3_key`, `pose_keypoints_s3_key`, `silhouette_mask_s3_key`, `face_mask_s3_key`, `repr_version`) preventing drift and redundant GPU preprocessing (`ADR-004`). | Inherited via `profile_id` |
| **`garments`** | Stores system catalog items (`owner_user_id IS NULL`) and user-uploaded/URL-imported garments with category, confirmed attributes, `is_tryon_supported` flag (`ADR-008`), and confirmation state. | `owner_user_id` nullable (`NULL` = shared system catalog) |
| **`garment_assets`** | Stores processed garment artifacts (`raw_sanitized`, `isolated_transparent`, `segmentation_mask`, `preview_crop`) separating user upload cleanup from extracted AI input. | Inherited via `garment_id` |
| **`wardrobe_items`** | Many-to-many join between `users` and `garments` replacing Phase 1's `fitmirror_wardrobe_ids_v1` LocalStorage array so users pin/unpin both catalog and custom garments. | Composite PK `(user_id, garment_id)` |
| **`outfits`** | Saved user outfit combinations (`name`, `person_profile_id`, `saved_image_s3_key` in `saved/`, `customization_json`, `notes`) aligned with Phase 1 `SavedOutfit`. | `user_id` FK |
| **`outfit_items`** | Normalized garment slot mapping (`slot = 'upper_body' | 'lower_body' | 'outerwear'`) for each saved outfit, supporting side-by-side Compare Outfits (`FR-OUTFIT-001`) and future multi-layer outfits (`ADR-009`). | Inherited via `outfit_id` |
| **`tryon_jobs`** | Full lifecycle persistence of every async generation request (`queued`, `processing`, `moderating`, `retrying`, `succeeded`, `failed`, `timed_out`), idempotency key, provider telemetry, attempt count, and latency metrics. | `user_id` FK |
| **`tryon_results`** | Output preview records stored in S3 `previews/unsaved/` with `expires_at` (`NOW() + 7 days`), `provenance_status`, and `promoted_to_saved` tracking (`ADR-014`, `ADR-021`). | `user_id` FK |
| **`generation_cache`** | Deterministic cache index keyed by SHA-256 `(person_repr_id, repr_version, garment_id, garment_version, customization_hash, provider, model_version, settings_json)` enabling `<1s` cache hits (`ADR-011`). | `user_id` scoped (no cross-user cache sharing of private outputs) |
| **`consent_records`** | Immutable audit trail capturing explicit 18+ declaration and itemized DPDP storage/cross-border notices granted before uploading personal photos (`ADR-004`, `ADR-020`, `LQ-002`). | `user_id` FK |
| **`deletion_requests`** | Tracks user-initiated profile, outfit, garment, or full-account deletions with `sla_deadline_at = NOW() + 72h`, layer checkpoints (`s3_purged_at`, `db_purged_at`, `kms_shredded_at`), and failure retries (`ADR-014`). | `user_id` nullable after hard delete (`user_hash` preserved) |
| **`audit_logs`** | Security, moderation, and deletion verification events stored with `actor_user_hash` rather than raw PII so deletion tombstones survive account purge (`LQ-002`). | Non-PII operational table |

---

## 4. Detailed Table Definitions

### 4.1 Identity, Authentication & Preferences

#### `users`
| Column | PostgreSQL Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | Tenant key across all private tables. |
| `display_name` | `VARCHAR(100)` | `NOT NULL` | Shown in top bar and profile. |
| `role` | `VARCHAR(20)` | `NOT NULL, DEFAULT 'user', CHECK (role IN ('user', 'admin'))` | RBAC role. |
| `is_adult_confirmed` | `BOOLEAN` | `NOT NULL, CHECK (is_adult_confirmed = TRUE)` | 18+ gate (`ADR-007`). |
| `adult_confirmed_at` | `TIMESTAMPTZ` | `NOT NULL` | Timestamp of attestation. |
| `account_status` | `VARCHAR(24)` | `NOT NULL, DEFAULT 'active', CHECK (account_status IN ('active', 'suspended', 'pending_deletion'))` | Suspended only for policy/NSFW abuse (`ADR-016`). |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |
| `deleted_at` | `TIMESTAMPTZ` | `NULL` | Non-null blocks all API/signed URL access (`T=0`). |

#### `user_identities`
| Column | PostgreSQL Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `user_id` | `UUID` | `NOT NULL, FK -> users(id) ON DELETE CASCADE` | |
| `provider` | `VARCHAR(32)` | `NOT NULL, DEFAULT 'password'` | Extensible for post-testing OAuth. |
| `identifier` | `CITEXT` | `NOT NULL` | Case-insensitive normalized email (`LOWER(TRIM(email))`). Requires `citext` extension or functional `LOWER(identifier)` unique index. |
| `password_hash` | `TEXT` | `NULL` | Argon2id PHC string (nullable for future OAuth). |
| `last_login_at` | `TIMESTAMPTZ` | `NULL` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |
| **Unique Constraint** | `(provider, identifier)` | Unique index | Allows immediate email reuse if account is hard-deleted post-72h (or prevents signup while `pending_deletion`). |

#### `refresh_tokens`
| Column | PostgreSQL Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `user_id` | `UUID` | `NOT NULL, FK -> users(id) ON DELETE CASCADE` | |
| `token_family_id` | `UUID` | `NOT NULL` | Shared across rotations of one login session. |
| `token_hash` | `CHAR(64)` | `NOT NULL, UNIQUE` | SHA-256 hex digest of opaque token. |
| `user_agent` | `VARCHAR(255)` | `NULL` | Device context for session management. |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` | Recommended 30d. |
| `used_at` | `TIMESTAMPTZ` | `NULL` | Set atomically when rotated. |
| `revoked_at` | `TIMESTAMPTZ` | `NULL` | Revokes token or entire family on reuse detection. |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |

#### `user_preferences`
| Column | PostgreSQL Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `user_id` | `UUID` | `PK, FK -> users(id) ON DELETE CASCADE` | 1:1 with `users`. |
| `location` | `VARCHAR(120)` | `NULL` | Profile location string (Phase 1 compatibility). |
| `preferred_categories` | `TEXT[]` | `NOT NULL, DEFAULT '{}'` | |
| `preferred_styles` | `TEXT[]` | `NOT NULL, DEFAULT '{}'` | |
| `theme` | `VARCHAR(10)` | `NOT NULL, DEFAULT 'light', CHECK (theme IN ('light', 'dark'))` | |
| `image_privacy_mode` | `VARCHAR(32)` | `NOT NULL, DEFAULT 'private_signed'` | |
| `show_ai_badges` | `BOOLEAN` | `NOT NULL, DEFAULT TRUE` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |

---

### 4.2 Personal Profiles & Reusable Representations

#### `person_profiles`
| Column | PostgreSQL Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `user_id` | `UUID` | `NULL, FK -> users(id) ON DELETE CASCADE` | `NULL` exclusively for built-in system sample models (`is_sample_model = TRUE`). |
| `is_sample_model` | `BOOLEAN` | `NOT NULL, DEFAULT FALSE` | Enforced via `CHECK ((is_sample_model = TRUE AND user_id IS NULL) OR (is_sample_model = FALSE AND user_id IS NOT NULL))`. |
| `name` | `VARCHAR(80)` | `NOT NULL` | Profile display name (e.g., *"Work Studio Framing"* or *"Elena Vance"*). |
| `framing_type` | `VARCHAR(20)` | `NOT NULL, CHECK (framing_type IN ('upper_body', 'full_body'))` | Prevents cross-framing hallucination (`ADR-007`). |
| `is_self_portrait_attested` | `BOOLEAN` | `NOT NULL, DEFAULT TRUE` | V1 self-portrait attestation (`ADR-007`). |
| `original_s3_key` | `TEXT` | `NULL` | Private S3 key (`profiles/{user_id}/{id}/original.webp`) after sanitization. |
| `original_sha256` | `CHAR(64)` | `NULL` | Integrity hash of sanitized image. |
| `width_px` | `INTEGER` | `NULL` | |
| `height_px` | `INTEGER` | `NULL` | |
| `validation_status` | `VARCHAR(24)` | `NOT NULL, DEFAULT 'pending_upload', CHECK (validation_status IN ('pending_upload', 'validating', 'ready', 'rejected', 'failed'))` | Tracks async upload validation gate. |
| `rejection_code` | `VARCHAR(64)` | `NULL` | Actionable code (e.g., `POSE_ARMS_CROSSED`, `MIRROR_PHONE_OCCLUSION`). |
| `rejection_message` | `TEXT` | `NULL` | User-friendly guidance. |
| `kms_key_context_id` | `VARCHAR(128)` | `NULL` | Optional envelope DEK identifier (`TQ-013`). |
| `metadata_json` | `JSONB` | `NOT NULL, DEFAULT '{}'` | Stores sample model measurements/styleTag cleanly. |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |
| `deleted_at` | `TIMESTAMPTZ` | `NULL` | Immediate revocation on delete; hard-purged `<= 72h`. |

#### `person_representations`
| Column | PostgreSQL Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `person_profile_id` | `UUID` | `NOT NULL, FK -> person_profiles(id) ON DELETE CASCADE` | |
| `repr_version` | `INTEGER` | `NOT NULL, DEFAULT 1` | Bumped when preprocessing pipeline upgrades. |
| `status` | `VARCHAR(20)` | `NOT NULL, DEFAULT 'computing', CHECK (status IN ('computing', 'ready', 'failed', 'superseded'))` | |
| `canonical_s3_key` | `TEXT` | `NOT NULL` | `768×1024` aspect-preserved normalized portrait. |
| `canonical_alt_s3_key` | `TEXT` | `NULL` | Optional `576×864` view if needed by `FASHN VTON v1.5`. |
| `pose_keypoints_s3_key` | `TEXT` | `NOT NULL` | DWPose ONNX JSON coordinates. |
| `silhouette_mask_s3_key` | `TEXT` | `NOT NULL` | BiRefNet foreground mask. |
| `face_mask_s3_key` | `TEXT` | `NULL` | BiRefNet face/hair mask for `TQ-016` evaluation. |
| `torso_bbox_json` | `JSONB` | `NOT NULL` | Validated upper-body region & framing verification. |
| `is_active` | `BOOLEAN` | `NOT NULL, DEFAULT TRUE` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |
| **Unique Index** | `(person_profile_id, repr_version)` | Unique | Partial index `WHERE is_active = TRUE` ensures 1 active representation per profile. |

---

### 4.3 Garments, Extraction Assets & Wardrobe

#### `garments`
| Column | PostgreSQL Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `owner_user_id` | `UUID` | `NULL, FK -> users(id) ON DELETE CASCADE` | `NULL` only for built-in system catalog (`is_system_catalog = TRUE`). |
| `is_system_catalog` | `BOOLEAN` | `NOT NULL, DEFAULT FALSE` | Enforced via `CHECK`. |
| `name` | `VARCHAR(160)` | `NOT NULL` | |
| `category` | `VARCHAR(24)` | `NOT NULL, CHECK (category IN ('upper_body', 'lower_body', 'outerwear', 'other'))` | Matches Phase 1 `GarmentCategory`. |
| `subcategory` | `VARCHAR(48)` | `NOT NULL` | e.g., `'T-Shirts'`, `'Formal Shirts'`, `'Casual Shirts'`, `'Polo Shirts'`, `'Sweatshirts'`, `'Blazers'`, `'Jeans'`. |
| `is_tryon_supported` | `BOOLEAN` | `NOT NULL, DEFAULT FALSE` | `TRUE` **only** when `subcategory IN ('Formal Shirts', 'Casual Shirts', 'T-Shirts', 'Polo Shirts', 'Sweatshirts')` (`ADR-008`). |
| `extraction_status` | `VARCHAR(28)` | `NOT NULL, DEFAULT 'pending_upload'` | `pending_upload`, `processing`, `needs_confirmation`, `ready`, `rejected`. |
| `user_confirmed_at` | `TIMESTAMPTZ` | `NULL` | User confirmed predicted attributes & crop (`ADR-008`). |
| `color` | `VARCHAR(64)` | `NULL` | |
| `color_hex` | `CHAR(7)` | `NULL` | e.g., `#FFFFFF`. |
| `pattern` | `VARCHAR(32)` | `NULL` | |
| `sleeve_type` | `VARCHAR(24)` | `NULL` | |
| `style_type` | `VARCHAR(32)` | `NULL` | |
| `fit_type` | `VARCHAR(24)` | `NULL` | |
| `brand` | `VARCHAR(80)` | `NULL` | Optional sample/user metadata. |
| `price_inr` | `NUMERIC(10, 2)` | `NULL` | Optional display metadata (`INR` per Round 3). |
| `import_source` | `VARCHAR(24)` | `NOT NULL, DEFAULT 'Upload'` | `'Built-in'`, `'Upload'`, `'Amazon'`, `'Flipkart'`, `'Myntra'`, `'Other'`. |
| `source_url` | `TEXT` | `NULL` | User-supplied reference URL (`LQ-004`). |
| `garment_version` | `INTEGER` | `NOT NULL, DEFAULT 1` | Incremented on crop/re-extraction for cache invalidation. |
| `predicted_attrs_json` | `JSONB` | `NOT NULL, DEFAULT '{}'` | Raw Florence-2 / SigLIP 2 prediction + confidence score. |
| `rejection_reason` | `TEXT` | `NULL` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |
| `deleted_at` | `TIMESTAMPTZ` | `NULL` | |

#### `garment_assets`
| Column | PostgreSQL Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `garment_id` | `UUID` | `NOT NULL, FK -> garments(id) ON DELETE CASCADE` | |
| `asset_role` | `VARCHAR(28)` | `NOT NULL, CHECK (asset_role IN ('sanitized_original', 'isolated_clean', 'segmentation_mask', 'thumbnail'))` | |
| `s3_key` | `TEXT` | `NOT NULL` | |
| `mime_type` | `VARCHAR(32)` | `NOT NULL` | |
| `width_px` | `INTEGER` | `NOT NULL` | |
| `height_px` | `INTEGER` | `NOT NULL` | |
| `mask_iou_or_conf` | `REAL` | `NULL` | Extraction confidence score (`TQ-007`). |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |

#### `wardrobe_items`
| Column | PostgreSQL Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `user_id` | `UUID` | `FK -> users(id) ON DELETE CASCADE` | |
| `garment_id` | `UUID` | `FK -> garments(id) ON DELETE CASCADE` | Supports saving both `is_tryon_supported = TRUE` and `FALSE` garments (`FR-GARM-005`). |
| `added_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | Composite PK `(user_id, garment_id)`. |

---

### 4.4 Try-On Jobs, Results, Cache & Saved Outfits

#### `tryon_jobs`
| Column | PostgreSQL Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | Public job handle returned by `POST /api/v1/tryon/jobs`. |
| `user_id` | `UUID` | `NOT NULL, FK -> users(id) ON DELETE CASCADE` | Strictly scoped to owner. |
| `person_profile_id` | `UUID` | `NOT NULL, FK -> person_profiles(id) ON DELETE CASCADE` | |
| `person_repr_id` | `UUID` | `NOT NULL, FK -> person_representations(id) ON DELETE CASCADE` | Guarantees exact `person_repr` used (`ADR-002`). |
| `garment_id` | `UUID` | `NOT NULL, FK -> garments(id) ON DELETE CASCADE` | Target V1 `upper_body` garment. |
| `idempotency_key` | `VARCHAR(128)` | `NULL` | Client `Idempotency-Key` header (`ADR-018`). |
| `force_regenerate` | `BOOLEAN` | `NOT NULL, DEFAULT FALSE` | Cache-bypass flag for manual **Regenerate** (`ADR-011`). |
| `status` | `VARCHAR(20)` | `NOT NULL, DEFAULT 'queued'` | `queued`, `processing`, `moderating`, `retrying`, `succeeded`, `failed`, `timed_out`, `cancelled`. |
| `cache_hit` | `BOOLEAN` | `NOT NULL, DEFAULT FALSE` | `TRUE` when fulfilled via `generation_cache`. |
| `cache_key` | `CHAR(64)` | `NOT NULL` | Deterministic SHA-256 key (`AI_ENGINE_SPEC.md §6.2`). |
| `provider` | `VARCHAR(32)` | `NOT NULL` | `'vertex_ai'` or `'fashn_vton_1_5'`. |
| `model_version` | `VARCHAR(64)` | `NOT NULL` | e.g., `'virtual-try-on-001'`. |
| `customization_json` | `JSONB` | `NOT NULL, DEFAULT '{}'` | Stores V1 generation params cleanly; extensible post-V1. |
| `attempt_count` | `SMALLINT` | `NOT NULL, DEFAULT 0` | Max 2 attempts under proposed 1× auto-retry (`ADR-011`). |
| `error_code` | `VARCHAR(64)` | `NULL` | e.g., `PROVIDER_TIMEOUT`, `MODERATION_BLOCKED`, `TRANSIENT_PROVIDER_503`. |
| `error_message` | `TEXT` | `NULL` | Safe user-facing summary. |
| `queued_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |
| `started_at` | `TIMESTAMPTZ` | `NULL` | |
| `completed_at` | `TIMESTAMPTZ` | `NULL` | |
| `duration_ms` | `INTEGER` | `NULL` | Telemetry for `NFR-PERF-001`. |
| `estimated_cost_usd` | `NUMERIC(10, 5)` | `NULL` | Informational spend monitoring only (`ADR-013`). |
| **Unique Index** | `(user_id, idempotency_key)` | `WHERE idempotency_key IS NOT NULL` | Prevents accidental double-clicks creating duplicate jobs while still letting explicit `Regenerate` run freely with a new key. |

#### `tryon_results`
| Column | PostgreSQL Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `job_id` | `UUID` | `NOT NULL, UNIQUE, FK -> tryon_jobs(id) ON DELETE CASCADE` | |
| `user_id` | `UUID` | `NOT NULL, FK -> users(id) ON DELETE CASCADE` | |
| `person_profile_id` | `UUID` | `NOT NULL, FK -> person_profiles(id) ON DELETE CASCADE` | |
| `garment_id` | `UUID` | `NOT NULL, FK -> garments(id) ON DELETE CASCADE` | |
| `preview_s3_key` | `TEXT` | `NOT NULL` | Located in `previews/unsaved/{user_id}/{job_id}.webp`. |
| `width_px` | `INTEGER` | `NOT NULL` | Expected `768` (`NFR-QUAL-001` pending benchmark). |
| `height_px` | `INTEGER` | `NOT NULL` | Expected `1024`. |
| `provenance_status` | `VARCHAR(32)` | `NOT NULL, DEFAULT 'pending'` | `'c2pa_signed'`, `'iptc_only'`, `'unsigned'` (`TQ-015`). |
| `moderation_status` | `VARCHAR(24)` | `NOT NULL, DEFAULT 'passed'` | Pre-publish safety check result. |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` | Set to `created_at + INTERVAL '7 days'` (`ADR-014`). |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |
| `deleted_at` | `TIMESTAMPTZ` | `NULL` | |

#### `generation_cache`
| Column | PostgreSQL Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `cache_key` | `CHAR(64)` | `PK` | SHA-256 of `(user_id, person_repr_id, repr_version, garment_id, garment_version, customization_hash, provider, model_version, settings_json)`. Includes `user_id` so personal previews remain strictly single-tenant. |
| `user_id` | `UUID` | `NOT NULL, FK -> users(id) ON DELETE CASCADE` | |
| `result_id` | `UUID` | `NOT NULL, FK -> tryon_results(id) ON DELETE CASCADE` | Points to valid un-expired `TryOnResult`. |
| `hit_count` | `INTEGER` | `NOT NULL, DEFAULT 0` | Telemetry for cache efficiency (`ADR-011`). |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` | Aligned with underlying result TTL (or cleared if result is deleted/saved). |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |

#### `outfits` & `outfit_items`
- **`outfits`:** `id UUID PK`, `user_id UUID NOT NULL FK -> users(id) ON DELETE CASCADE`, `name VARCHAR(120) NOT NULL`, `person_profile_id UUID NOT NULL FK -> person_profiles(id) ON DELETE CASCADE`, `source_result_id UUID NULL FK -> tryon_results(id) ON DELETE SET NULL`, `saved_image_s3_key TEXT NOT NULL` (immutable copy under `saved/{user_id}/{outfit_id}/render.webp`), `customization_json JSONB NOT NULL DEFAULT '{}'`, `notes TEXT NULL`, `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`, `updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`, `deleted_at TIMESTAMPTZ NULL`.
- **`outfit_items`:** `outfit_id UUID FK -> outfits(id) ON DELETE CASCADE`, `slot VARCHAR(20) CHECK (slot IN ('upper_body', 'lower_body', 'outerwear'))`, `garment_id UUID NOT NULL FK -> garments(id) ON DELETE RESTRICT` (or `CASCADE` after copying snapshot attributes to `item_snapshot_json JSONB` so deleting a custom garment cleanly handles saved outfits—recommended: store `garment_id UUID NULL FK ON DELETE SET NULL` + `item_snapshot_json JSONB NOT NULL` so Outfit Comparison still renders historical names/colors if a wardrobe entry is removed, or cascade when full profile/account deletes!). PK `(outfit_id, slot)`.

---

### 4.5 Privacy Consent, Deletion & Non-PII Audit

#### `consent_records`
| Column | PostgreSQL Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `user_id` | `UUID` | `NOT NULL, FK -> users(id) ON DELETE CASCADE` | |
| `consent_type` | `VARCHAR(40)` | `NOT NULL` | `'adult_18_plus'`, `'portrait_storage_india'`, `'ephemeral_inference_singapore'`, `'no_training_policy'`. |
| `policy_version` | `VARCHAR(24)` | `NOT NULL` | Tracks legal notice revision (`LQ-002`). |
| `granted` | `BOOLEAN` | `NOT NULL` | |
| `ip_prefix` | `VARCHAR(45)` | `NULL` | Masked client IP (`/24` IPv4 or `/48` IPv6) where legally permitted. |
| `granted_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |

#### `deletion_requests`
| Column | PostgreSQL Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `user_id` | `UUID` | `NULL, FK -> users(id) ON DELETE SET NULL` | Becomes `NULL` once user row is hard-deleted (`T < 72h`). |
| `actor_user_hash` | `CHAR(64)` | `NOT NULL` | HMAC-SHA256(secret_salt, `user_id`) for tombstone verification without retaining PII (`LQ-002`). |
| `target_type` | `VARCHAR(24)` | `NOT NULL, CHECK (target_type IN ('account', 'person_profile', 'garment', 'outfit', 'tryon_result'))` | |
| `target_id` | `UUID` | `NOT NULL` | |
| `s3_keys_to_purge` | `JSONB` | `NOT NULL, DEFAULT '[]'` | Cleared immediately once `s3_purged_at` is set (zero residual path leakage). |
| `status` | `VARCHAR(24)` | `NOT NULL, DEFAULT 'pending', CHECK (status IN ('pending', 's3_purged', 'completed', 'failed_retry'))` | |
| `requested_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |
| `sla_deadline_at` | `TIMESTAMPTZ` | `NOT NULL` | Always `requested_at + INTERVAL '72 hours'`. |
| `s3_purged_at` | `TIMESTAMPTZ` | `NULL` | |
| `kms_shredded_at` | `TIMESTAMPTZ` | `NULL` | Populated if `TQ-013` KMS DEK architecture is enabled. |
| `completed_at` | `TIMESTAMPTZ` | `NULL` | Hard DB cascade finished. |

#### `audit_logs`
| Column | PostgreSQL Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `BIGSERIAL` | `PK` | Monotonic append log (partitionable by month). |
| `actor_user_hash` | `CHAR(64)` | `NULL` | HMAC-SHA256 of `user_id` (no email, no name). |
| `event_type` | `VARCHAR(64)` | `NOT NULL` | e.g., `auth.login.failed`, `auth.token.reuse_revoked`, `moderation.rejected`, `deletion.completed`. |
| `resource_type` | `VARCHAR(32)` | `NULL` | |
| `resource_id` | `UUID` | `NULL` | |
| `outcome` | `VARCHAR(24)` | `NOT NULL` | `'success'`, `'denied'`, `'error'`. |
| `metadata_json` | `JSONB` | `NOT NULL, DEFAULT '{}'` | Strictly non-PII diagnostic fields. |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |

---

## 5. Indexing Strategy, Concurrency & Migrations

### 5.1 Critical Indexes & Partial Constraints
- `idx_users_active`: `CREATE INDEX idx_users_active ON users (id) WHERE deleted_at IS NULL;`
- `uq_identities_provider_identifier`: `CREATE UNIQUE INDEX uq_identities_provider_identifier ON user_identities (provider, identifier);`
- `idx_profiles_user_active`: `CREATE INDEX idx_profiles_user_active ON person_profiles (user_id, created_at DESC) WHERE deleted_at IS NULL;`
- `uq_active_person_repr`: `CREATE UNIQUE INDEX uq_active_person_repr ON person_representations (person_profile_id) WHERE is_active = TRUE;`
- `idx_garments_catalog_or_user`: `CREATE INDEX idx_garments_owner_active ON garments (owner_user_id, category, is_tryon_supported) WHERE deleted_at IS NULL;`
- `idx_jobs_user_status`: `CREATE INDEX idx_jobs_user_status ON tryon_jobs (user_id, queued_at DESC) INCLUDE (status, garment_id);`
- `uq_jobs_idempotency`: `CREATE UNIQUE INDEX uq_jobs_idempotency ON tryon_jobs (user_id, idempotency_key) WHERE idempotency_key IS NOT NULL;`
- `idx_results_unsaved_expiry`: `CREATE INDEX idx_results_unsaved_expiry ON tryon_results (expires_at) WHERE deleted_at IS NULL;`
- `idx_deletions_pending`: `CREATE INDEX idx_deletions_pending ON deletion_requests (sla_deadline_at) WHERE status IN ('pending', 's3_purged', 'failed_retry');`

### 5.2 Concurrency & Transaction Boundaries
- **Concurrent Signups (`ADR-003`):** Completely unblocked—no advisory lock or table lock on user count; unique constraint on `user_identities(provider, identifier)` handles identical-email races cleanly (`409 AUTH_EMAIL_ALREADY_EXISTS`).
- **Refresh Token Rotation:** Executed inside `BEGIN; SELECT ... FROM refresh_tokens WHERE token_hash = :hash FOR UPDATE; ... COMMIT;` so concurrent tab refreshes cannot both mint children cleanly without reuse detection tripping appropriately (or short 5 s grace window only if mobile client concurrency requires evaluation).
- **Concurrent Try-On Jobs (`ADR-011`, `ADR-012`):** Users may dispatch multiple concurrent jobs across garments freely. Each `POST /api/v1/tryon/jobs` checks `generation_cache` cleanly; cache misses insert a `tryon_jobs` row + commit **before** calling `JobDispatcher.enqueue_tryon(job.id)` (transactional outbox or post-commit dispatch so workers never read an uncommitted `job_id`).

### 5.3 Alembic Migration Strategy **[Confirmed (`TECHNOLOGY_DECISIONS.md §3`)]**
- Use async Alembic (`env.py` with `asyncpg` + `run_sync`), explicit naming conventions (`pk_`, `fk_`, `uq_`, `ix_`, `ck_`) in SQLAlchemy `MetaData`, `lock_timeout = '3s'`, `statement_timeout = '15s'` on DDL sessions, and `CREATE INDEX CONCURRENTLY` (via `autocommit_block()`) on non-empty production tables.

---

## 6. Sample PostgreSQL 16 DDL

```sql
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS citext;

CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    display_name VARCHAR(100) NOT NULL,
    role VARCHAR(20) NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    is_adult_confirmed BOOLEAN NOT NULL CHECK (is_adult_confirmed = TRUE),
    adult_confirmed_at TIMESTAMPTZ NOT NULL,
    account_status VARCHAR(24) NOT NULL DEFAULT 'active'
        CHECK (account_status IN ('active', 'suspended', 'pending_deletion')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at TIMESTAMPTZ NULL
);

CREATE TABLE person_profiles (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NULL REFERENCES users(id) ON DELETE CASCADE,
    is_sample_model BOOLEAN NOT NULL DEFAULT FALSE,
    name VARCHAR(80) NOT NULL,
    framing_type VARCHAR(20) NOT NULL CHECK (framing_type IN ('upper_body', 'full_body')),
    is_self_portrait_attested BOOLEAN NOT NULL DEFAULT TRUE,
    original_s3_key TEXT NULL,
    original_sha256 CHAR(64) NULL,
    width_px INTEGER NULL,
    height_px INTEGER NULL,
    validation_status VARCHAR(24) NOT NULL DEFAULT 'pending_upload'
        CHECK (validation_status IN ('pending_upload', 'validating', 'ready', 'rejected', 'failed')),
    rejection_code VARCHAR(64) NULL,
    rejection_message TEXT NULL,
    kms_key_context_id VARCHAR(128) NULL,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at TIMESTAMPTZ NULL,
    CONSTRAINT ck_profile_sample_owner CHECK (
        (is_sample_model = TRUE AND user_id IS NULL) OR
        (is_sample_model = FALSE AND user_id IS NOT NULL)
    )
);

CREATE TABLE tryon_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    person_profile_id UUID NOT NULL REFERENCES person_profiles(id) ON DELETE CASCADE,
    person_repr_id UUID NOT NULL REFERENCES person_representations(id) ON DELETE CASCADE,
    garment_id UUID NOT NULL REFERENCES garments(id) ON DELETE CASCADE,
    idempotency_key VARCHAR(128) NULL,
    force_regenerate BOOLEAN NOT NULL DEFAULT FALSE,
    status VARCHAR(20) NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'processing', 'moderating', 'retrying', 'succeeded', 'failed', 'timed_out', 'cancelled')),
    cache_hit BOOLEAN NOT NULL DEFAULT FALSE,
    cache_key CHAR(64) NOT NULL,
    provider VARCHAR(32) NOT NULL,
    model_version VARCHAR(64) NOT NULL,
    customization_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    attempt_count SMALLINT NOT NULL DEFAULT 0,
    error_code VARCHAR(64) NULL,
    error_message TEXT NULL,
    queued_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at TIMESTAMPTZ NULL,
    completed_at TIMESTAMPTZ NULL,
    duration_ms INTEGER NULL,
    estimated_cost_usd NUMERIC(10, 5) NULL
);

CREATE UNIQUE INDEX uq_jobs_idempotency
    ON tryon_jobs (user_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
```

---

## 7. Critical Query Examples

```sql
-- 1. Deterministic cache lookup scoped strictly to owning user (unless force_regenerate = TRUE)
SELECT gc.result_id, tr.preview_s3_key, tr.width_px, tr.height_px, tr.provenance_status
FROM generation_cache gc
JOIN tryon_results tr ON tr.id = gc.result_id
WHERE gc.cache_key = :cache_key
  AND gc.user_id = :current_user_id
  AND gc.expires_at > NOW()
  AND tr.deleted_at IS NULL
LIMIT 1;

-- 2. Side-by-side Compare Outfits hydration (strict ownership filter)
SELECT o.id, o.name, o.saved_image_s3_key, o.customization_json,
       oi.slot, oi.item_snapshot_json
FROM outfits o
LEFT JOIN outfit_items oi ON oi.outfit_id = o.id
WHERE o.user_id = :current_user_id
  AND o.id = ANY(:outfit_ids::uuid[])
  AND o.deleted_at IS NULL
ORDER BY o.created_at DESC;

-- 3. Hourly 72h Deletion SLA Reconciliation Query
SELECT id, target_type, target_id, s3_keys_to_purge, status, sla_deadline_at
FROM deletion_requests
WHERE status IN ('pending', 's3_purged', 'failed_retry')
ORDER BY sla_deadline_at ASC
FOR UPDATE SKIP LOCKED
LIMIT 50;
```

---

## 8. `FUTURE COMMERCIAL FEATURES — DISABLED / DEFERRED` (Excluded From V1)

The following concepts are **strictly excluded** from active V1 PostgreSQL migrations, models, and runtime code (`ADR-012`), and may only be designed/implemented if explicitly authorized by the product owner after V1 development and testing:
- Plan/tier tables (`subscription_plans`, `user_subscriptions`)
- Credit ledgers (`credit_wallets`, `credit_transactions`, quota reservation/rollback triggers)
- Payment gateway webhook logs (`razorpay_events`, `invoices`)
- Active account-count caps or daily/monthly generation usage limits.
