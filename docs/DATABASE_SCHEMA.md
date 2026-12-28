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
3. **Two-Phase Deletion (`ADR-014`):** Deletion sets `deleted_at = NOW()` synchronously at `T = 0` (immediately blocking API visibility and stopping **new** signed-URL issuance; previously issued URLs remain bounded by their short `5–15 min` TTL or earlier async S3 purge), followed by async S3 erasure + PostgreSQL hard `DELETE` within 72 hours.
4. **Tenant Isolation at Query & Constraint Layers (`FR-AUTH-006`):** Every repository query scopes by `user_id = :current_user_id AND deleted_at IS NULL`. Purely user-owned chains enforce composite `(col, user_id)` / 4-column input foreign keys (`tryon_results`, `generation_cache`, `outfits.source_result_id`, `tryon_jobs.cached_result_id`, `outfit_items.outfit_id`), while nullable-owner references to shared sample models/catalog items (`person_profiles`, `garments`) enforce single-tenant or system-shared invariants via `BEFORE INSERT OR UPDATE` triggers alongside service checks.
5. **Forward-Compatible Multi-Slot Outfits (`ADR-009`, `ADR-017`):** V1 enforces single upper-body try-on (`slot = 'upper_body'`), while `outfit_items` models `(outfit_id, slot)` relationally so lower-body and outerwear layering plug in post-V1 without breaking V1 tables.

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
| **`users`** | Canonical user account entity (`id`, `display_name`, `role`, `is_adult_confirmed`, `account_status`, `token_version`, `tokens_valid_after`, `deleted_at`). No account-cap or quota columns. | Root tenant (`id = user_id`) |
| **`user_identities`** | Decouples auth credentials (`provider = 'password'`, normalized `email`, `password_hash`) from `users` so future post-testing OAuth/OTP (`ADR-003`, `ADR-017`) adds rows without schema rewrites. | `user_id` FK |
| **`refresh_tokens`** | Tracks hashed opaque rotating refresh tokens (`token_hash`, `token_family_id`, `issued_token_version`, `used_at`, `revoked_at`) using Option B (no self-FK) for family revocation and race-safe `logout-all` across web/mobile devices (`ADR-018`). | `user_id` FK |
| **`revoked_access_tokens`** | Authoritative PostgreSQL store of individually logged-out (`all_sessions=false`) access-token JTIs (`jti` PK, `user_id`, `expires_at <= 15m`) preventing Redis failover/restart loss from silently re-authorizing logged-out JWTs (`SECURITY_AND_PRIVACY.md §2.3`). | `user_id` FK |
| **`user_preferences`** | Persists non-secret profile/app settings migrating Phase 1 LocalStorage (`location`, `preferred_categories`, `preferred_styles`, `theme`, `image_privacy_mode`, `show_ai_badges`). | `user_id` PK/FK |
| **`person_profiles`** | Stores built-in sample models (`user_id IS NULL, is_sample_model = true`) and user-owned self-portrait profiles (`upper_body` or `full_body`), validation state, `pending_upload_id` ticket binding, and optional KMS DEK reference (`TQ-013`). | `user_id` nullable (`NULL` = shared system sample) |
| **`person_representations`** | Versioned reusable preprocessing outputs (`canonical_s3_key`, `pose_keypoints_s3_key`, `silhouette_mask_s3_key`, `face_mask_s3_key`, `repr_version`)—pre-seeded for sample models—preventing drift and redundant GPU preprocessing (`ADR-004`). | Inherited via `profile_id` |
| **`garments`** | Stores system catalog items (`owner_user_id IS NULL`) and user-uploaded/URL-imported garments with category, confirmed attributes, `pending_upload_id` ticket binding, `is_tryon_supported` flag (`ADR-008`), and confirmation state. | `owner_user_id` nullable (`NULL` = shared system catalog) |
| **`garment_assets`** | Stores processed garment artifacts (`sanitized_original`, `isolated_clean`, `segmentation_mask`, `thumbnail`) separating raw upload cleanup from extracted AI input. | Inherited via `garment_id` |
| **`wardrobe_items`** | Many-to-many join between `users` and `garments` replacing Phase 1's `fitmirror_wardrobe_ids_v1` LocalStorage array so users pin/unpin both catalog and custom garments. | Composite PK `(user_id, garment_id)` |
| **`outfits`** | Saved user outfit combinations (`name`, `person_profile_id`, `saved_image_s3_key` in `saved/`, `customization_json`, `notes`) aligned with Phase 1 `SavedOutfit`. | `user_id` FK (`(id, user_id)` composite UQ) |
| **`outfit_items`** | Normalized garment slot mapping (`slot = 'upper_body' | 'lower_body' | 'outerwear'`) for each saved outfit, supporting side-by-side Compare Outfits (`FR-OUTFIT-001`) and future multi-layer outfits (`ADR-009`). | Inherited via `outfit_id` |
| **`tryon_jobs`** | Full lifecycle persistence of **every** accepted generation request—both cache misses (`queued` → `processing` → ...) and cache hits (`status = 'succeeded'`, `cache_hit = TRUE`, `cached_result_id`)—with idempotency key, provider telemetry, and attempt count. | `user_id` FK (`(id, user_id)` composite UQ) |
| **`tryon_results`** | Output preview records stored in S3 `previews/unsaved/` with `expires_at` (`NOW() + 7 days`), `provenance_status`, and `moderation_status` (`ADR-014`, `ADR-021`). | `(job_id, user_id)` composite FK |
| **`generation_cache`** | Deterministic cache index keyed by SHA-256 `(user_id, person_repr_id, repr_version, garment_id, garment_version, customization_hash, provider, model_version, settings_json)` enabling `<1s` cache hits (`ADR-011`). | `(result_id, user_id)` composite FK |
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
| `token_version` | `INTEGER` | `NOT NULL, DEFAULT 1` | Sole monotonic revocation-ordering mechanism incremented (`token_version + 1`) on `logout all`, refresh replay, suspension, or account deletion—eliminating clock-skew and same-second collision risks. |
| `tokens_valid_after` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT clock_timestamp()` | Audit timestamp of the last global revocation (informational only; enforcement uses `token_version`). |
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

#### `refresh_tokens` *(Option B: Family-Based Rotation Without Self-Referencing FK)*
| Column | PostgreSQL Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `user_id` | `UUID` | `NOT NULL, FK -> users(id) ON DELETE CASCADE` | |
| `token_family_id` | `UUID` | `NOT NULL` | Shared across all rotated descendants of one login session. |
| `token_hash` | `CHAR(64)` | `NOT NULL, UNIQUE` | SHA-256 hex digest of opaque 256-bit secret. |
| `issued_token_version` | `INTEGER` | `NOT NULL` | Snapshots `users.token_version` at issuance (`FOR SHARE` on `users`) so concurrent `login` vs `logout-all` can never leave an unrevoked refresh token usable (`issued_token_version == user.token_version` required on `/refresh`). |
| `user_agent` | `VARCHAR(255)` | `NULL` | Device context for session management. |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` | Recommended 30d. |
| `used_at` | `TIMESTAMPTZ` | `NULL` | Set atomically under `FOR UPDATE` on rotation (`replaced_by_token_id` intentionally omitted). |
| `revoked_at` | `TIMESTAMPTZ` | `NULL` | Set on single-session logout or across entire `token_family_id` on reuse detection / user logout-all. |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |

#### `revoked_access_tokens` *(Authoritative Single-Session JWT JTI Blacklist)*
| Column | PostgreSQL Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `jti` | `UUID` | `PK` | JWT ID claim logged out via `all_sessions = false`. |
| `user_id` | `UUID` | `NOT NULL, FK -> users(id) ON DELETE CASCADE` | Cleans up immediately on account cascade purge. |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` | Equal to original JWT `exp` (`<= 15m`); swept hourly once expired. |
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
| `pending_upload_id` | `UUID` | `NULL` | Binds S3 `staging/{user_id}/{upload_id}` ticket to this profile until `/confirm` verifies `HeadObject`. |
| `pending_upload_sha256` | `VARCHAR(64)` | `NULL` | Optional client-supplied base64 SHA-256 digest checked via S3 `x-amz-checksum-sha256` & `HeadObject` on `/confirm`. |
| `pending_upload_expires_at` | `TIMESTAMPTZ` | `NULL` | 5-min upload window; cleared alongside `pending_upload_id`/`pending_upload_sha256` after `/confirm`. |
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
| `is_system_catalog` | `BOOLEAN` | `NOT NULL, DEFAULT FALSE` | Enforced via `CHECK ((is_system_catalog = TRUE AND owner_user_id IS NULL) OR (is_system_catalog = FALSE AND owner_user_id IS NOT NULL))`. |
| `name` | `VARCHAR(160)` | `NOT NULL` | |
| `category` | `VARCHAR(24)` | `NOT NULL, CHECK (category IN ('upper_body', 'lower_body', 'outerwear', 'other'))` | Matches Phase 1 `GarmentCategory`. |
| `subcategory` | `VARCHAR(48)` | `NOT NULL` | e.g., `'T-Shirts'`, `'Formal Shirts'`, `'Casual Shirts'`, `'Polo Shirts'`, `'Sweatshirts'`, `'Blazers'`, `'Jeans'`. |
| `is_tryon_supported` | `BOOLEAN` | `NOT NULL, DEFAULT FALSE` | `TRUE` **only** when `subcategory IN ('Formal Shirts', 'Casual Shirts', 'T-Shirts', 'Polo Shirts', 'Sweatshirts')` (`ADR-008`). |
| `extraction_status` | `VARCHAR(28)` | `NOT NULL, DEFAULT 'pending_upload', CHECK (extraction_status IN ('pending_upload', 'processing', 'needs_confirmation', 'ready', 'rejected'))` | Lifecycle state. |
| `pending_upload_id` | `UUID` | `NULL` | Server-bound upload ticket validated by `S3 HeadObject` on `/confirm-upload`. |
| `pending_upload_sha256` | `VARCHAR(64)` | `NULL` | Optional client-supplied base64 SHA-256 digest bound to `x-amz-checksum-sha256` and verified via `HeadObject` on `/confirm-upload`. |
| `pending_upload_expires_at` | `TIMESTAMPTZ` | `NULL` | 5-min upload window; cleared alongside upload ticket fields after `/confirm-upload`. |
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
| `person_repr_id` | `UUID` | `NOT NULL; composite FK (person_repr_id, person_profile_id) -> person_representations(id, person_profile_id) ON DELETE CASCADE` | Enforces exact `person_repr` ownership under selected profile (`fk_jobs_repr_profile` in `§6` DDL, `ADR-002`). |
| `garment_id` | `UUID` | `NOT NULL, FK -> garments(id) ON DELETE CASCADE` | Target V1 `upper_body` garment. |
| `idempotency_key` | `VARCHAR(128)` | `NULL` | Client `Idempotency-Key` header (`ADR-018`). |
| `force_regenerate` | `BOOLEAN` | `NOT NULL, DEFAULT FALSE` | Cache-bypass flag for manual **Regenerate** (`ADR-011`). |
| `status` | `VARCHAR(20)` | `NOT NULL, DEFAULT 'queued'` | `queued`, `processing`, `moderating`, `retrying`, `succeeded`, `failed`, `timed_out`, `cancelled`. |
| `cache_hit` | `BOOLEAN` | `NOT NULL, DEFAULT FALSE` | `TRUE` when fulfilled immediately from `generation_cache`. |
| `cached_result_id` | `UUID` | `NULL, FK (cached_result_id, user_id) -> tryon_results(id, user_id) ON DELETE SET NULL (cached_result_id)` | Enforces same-user ownership at DB constraint level (PostgreSQL 16 column-level `SET NULL` clears only `cached_result_id` on 7-day result expiry); `CHECK (cache_hit = TRUE OR cached_result_id IS NULL)`. |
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
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | Combined with `user_id` as `UNIQUE (id, user_id)` for composite tenant FKs. |
| `job_id` | `UUID` | `NOT NULL, UNIQUE` | Origin generating job. |
| `user_id` | `UUID` | `NOT NULL, FK -> users(id) ON DELETE CASCADE` | Together `(job_id, user_id, person_profile_id, garment_id)` references `tryon_jobs(id, user_id, person_profile_id, garment_id) ON DELETE CASCADE`. |
| `person_profile_id` | `UUID` | `NOT NULL, FK -> person_profiles(id) ON DELETE CASCADE` | Proven identical to parent `tryon_jobs.person_profile_id` via composite FK. |
| `garment_id` | `UUID` | `NOT NULL, FK -> garments(id) ON DELETE CASCADE` | Proven identical to parent `tryon_jobs.garment_id` via composite FK. |
| `preview_s3_key` | `TEXT` | `NOT NULL` | Located in `previews/unsaved/{user_id}/{job_id}.webp`. |
| `width_px` | `INTEGER` | `NOT NULL` | Expected `768` (`NFR-QUAL-001` pending benchmark). |
| `height_px` | `INTEGER` | `NOT NULL` | Expected `1024`. |
| `provenance_status` | `VARCHAR(32)` | `NOT NULL, DEFAULT 'pending', CHECK (provenance_status IN ('pending', 'c2pa_signed', 'iptc_only', 'unsigned'))` | `TQ-015` status. |
| `moderation_status` | `VARCHAR(24)` | `NOT NULL, DEFAULT 'passed', CHECK (moderation_status IN ('passed', 'blocked'))` | Pre-publish safety check result. |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` | Set to `created_at + INTERVAL '7 days'` (`ADR-014`). |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |
| `deleted_at` | `TIMESTAMPTZ` | `NULL` | |

#### `generation_cache`
| Column | PostgreSQL Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `cache_key` | `CHAR(64)` | `PK` | SHA-256 of `(user_id, person_repr_id, repr_version, garment_id, garment_version, customization_hash, provider, model_version, settings_json)`. Includes `user_id` so personal previews remain strictly single-tenant. |
| `user_id` | `UUID` | `NOT NULL, FK -> users(id) ON DELETE CASCADE` | |
| `result_id` | `UUID` | `NOT NULL` | Constrained via `FK (result_id, user_id) -> tryon_results(id, user_id) ON DELETE CASCADE` to prevent cross-user cache pointers. |
| `hit_count` | `INTEGER` | `NOT NULL, DEFAULT 0` | Telemetry for cache efficiency (`ADR-011`). |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` | Aligned with underlying result TTL. |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT NOW()` | |

#### `outfits` & `outfit_items`
- **`outfits`:** `id UUID PK`, `user_id UUID NOT NULL FK -> users(id) ON DELETE CASCADE`, `name VARCHAR(120) NOT NULL`, `person_profile_id UUID NOT NULL FK -> person_profiles(id) ON DELETE CASCADE` (trigger-enforced same-user or `is_sample_model`), `source_result_id UUID NULL` (`FK (source_result_id, user_id) -> tryon_results(id, user_id) ON DELETE SET NULL (source_result_id)` guaranteeing same-user result reference), `saved_image_s3_key TEXT NOT NULL` (`saved/{user_id}/{outfit_id}/render.webp`), `customization_json JSONB NOT NULL DEFAULT '{}'`, `notes TEXT NULL`, `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`, `updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`, `deleted_at TIMESTAMPTZ NULL`. Unique `(id, user_id)` supports composite FKs.
- **`outfit_items`:** `outfit_id UUID NOT NULL`, `user_id UUID NOT NULL` (`FK (outfit_id, user_id) -> outfits(id, user_id) ON DELETE CASCADE`), `slot VARCHAR(20) CHECK (slot IN ('upper_body', 'lower_body', 'outerwear'))`, `garment_id UUID NULL FK -> garments(id) ON DELETE SET NULL` (trigger-enforced same `user_id` or `is_system_catalog = TRUE`), `item_snapshot_json JSONB NOT NULL DEFAULT '{}'`. PK `(outfit_id, slot)`.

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

### 4.6 Complete Cross-Tenant Foreign-Key Enforcement Matrix
Every FK in the schema enforces tenant isolation via one of three mechanisms:
1. **Direct User-Owned FK:** `user_identities`, `refresh_tokens`, `revoked_access_tokens`, `user_preferences`, `consent_records`, `deletion_requests`, plus inherited 1:N child tables (`person_representations -> person_profiles`, `garment_assets -> garments`) where parent ownership is immutable and checked by repositories.
2. **Strict Composite Ownership FK:**
   - `tryon_jobs(person_repr_id, person_profile_id) -> person_representations(id, person_profile_id)`
   - `tryon_jobs(cached_result_id, user_id) -> tryon_results(id, user_id)` (`ON DELETE SET NULL (cached_result_id)`)
   - `tryon_results(job_id, user_id, person_profile_id, garment_id) -> tryon_jobs(id, user_id, person_profile_id, garment_id)`
   - `generation_cache(result_id, user_id) -> tryon_results(id, user_id)`
   - `outfits(source_result_id, user_id) -> tryon_results(id, user_id)` (`ON DELETE SET NULL (source_result_id)`)
   - `outfit_items(outfit_id, user_id) -> outfits(id, user_id)`
3. **Trigger-Enforced Nullable-Owner Shared/User Guard (`fn_guard_cross_tenant_refs()`):**
   - `tryon_jobs.person_profile_id`, `outfits.person_profile_id` → owner must match `user_id` OR `is_sample_model = TRUE`.
   - `tryon_jobs.garment_id`, `wardrobe_items.garment_id`, `outfit_items.garment_id` → if non-null, owner must match `user_id` OR `is_system_catalog = TRUE`.
   - `tryon_jobs.cached_result_id` → additional consistency check verifying cached result's `person_profile_id` & `garment_id` match parent job.

---

## 5. Indexing Strategy, Concurrency & Migrations

### 5.1 Critical Indexes & Partial Constraints
- `idx_users_active`: `CREATE INDEX idx_users_active ON users (id) WHERE deleted_at IS NULL;`
- `idx_refresh_family`: `CREATE INDEX idx_refresh_family ON refresh_tokens (token_family_id, user_id);`
- `idx_revoked_jti_expiry`: `CREATE INDEX idx_revoked_jti_expiry ON revoked_access_tokens (expires_at);`
- `uq_identities_provider_identifier`: `CREATE UNIQUE INDEX uq_identities_provider_identifier ON user_identities (provider, identifier);`
- `idx_profiles_user_active`: `CREATE INDEX idx_profiles_user_active ON person_profiles (user_id, created_at DESC) WHERE deleted_at IS NULL;`
- `uq_active_person_repr`: `CREATE UNIQUE INDEX uq_active_person_repr ON person_representations (person_profile_id) WHERE is_active = TRUE;`
- `idx_garments_owner_active`: `CREATE INDEX idx_garments_owner_active ON garments (owner_user_id, category, is_tryon_supported) WHERE deleted_at IS NULL;`
- `idx_jobs_user_status`: `CREATE INDEX idx_jobs_user_status ON tryon_jobs (user_id, queued_at DESC) INCLUDE (status, garment_id);`
- `uq_jobs_idempotency`: `CREATE UNIQUE INDEX uq_jobs_idempotency ON tryon_jobs (user_id, idempotency_key) WHERE idempotency_key IS NOT NULL;`
- `idx_results_unsaved_expiry`: `CREATE INDEX idx_results_unsaved_expiry ON tryon_results (expires_at) WHERE deleted_at IS NULL;`
- `idx_deletions_pending`: `CREATE INDEX idx_deletions_pending ON deletion_requests (sla_deadline_at) WHERE status IN ('pending', 's3_purged', 'failed_retry');`

### 5.2 Concurrency & Transaction Boundaries
- **Concurrent Signups (`ADR-003`):** Completely unblocked—no advisory lock or table lock on user count; unique constraint on `user_identities(provider, identifier)` handles identical-email races cleanly (`409 AUTH_EMAIL_ALREADY_EXISTS`).
- **Concurrent Login vs. Logout-All Race & Refresh Token Rotation (`Option B`):** Login/refresh acquire `FOR SHARE` on `users` when minting `refresh_tokens (issued_token_version = user.token_version)`, serializing cleanly with `logout-all`'s exclusive `UPDATE users`. Rotation runs inside `BEGIN; SELECT ... FROM refresh_tokens WHERE token_hash = :hash FOR UPDATE; ... COMMIT;`, rejecting any row where `issued_token_version != user.token_version`. Client apps use a single-flight lock; any duplicate arrival observes `used_at IS NOT NULL`, revokes the whole `token_family_id`, and atomically increments `users.token_version = token_version + 1, tokens_valid_after = clock_timestamp()`.
- **Cache-Hit & Cache-Miss Job Lifecycle (`ADR-011`, `ADR-012`):** Every accepted `POST /api/v1/tryon/jobs` request creates an auditable `tryon_jobs` record (unless replaying an identical `Idempotency-Key`, which returns the existing `tryon_jobs` row via `INSERT ... ON CONFLICT (user_id, idempotency_key)` + payload comparison):
  - **Cache Hit (`force_regenerate = FALSE`):** Inserts `tryon_jobs (status='succeeded', cache_hit=TRUE, cached_result_id=hit.result_id, completed_at=NOW())` and increments `generation_cache.hit_count` atomically inside one DB transaction without touching Taskiq.
  - **Cache Miss or `force_regenerate = TRUE`:** Inserts `tryon_jobs (status='queued', cache_hit=FALSE)` and commits **before** calling `JobDispatcher.enqueue_tryon_job(job.id)` so workers never read uncommitted rows. When two identical requests arrive concurrently before cache population, both execute cleanly under unlimited V1 generation rules (`FR-JOB-004`) and the completing job upserts `generation_cache`.

### 5.3 Alembic Migration Strategy **[Confirmed (`TECHNOLOGY_DECISIONS.md §3`)]**
- Use async Alembic (`env.py` with `asyncpg` + `run_sync`), explicit naming conventions (`pk_`, `fk_`, `uq_`, `ix_`, `ck_`) in SQLAlchemy `MetaData`, `lock_timeout = '3s'`, `statement_timeout = '15s'` on DDL sessions, and `CREATE INDEX CONCURRENTLY` (via `autocommit_block()`) on non-empty production tables.

---

## 6. Complete Executable Initial Schema DDL (PostgreSQL 16)

> **Validation Note:** The SQL below is dependency-ordered across all **18** core tables (`users` through `audit_logs`, including `revoked_access_tokens`), composite tenant-ownership constraints, partial indexes, and cross-tenant invariant triggers for PostgreSQL 16 (`Alembic` initial migration). **Note:** Live execution against a running PostgreSQL 16 instance has **not** yet been run in Phase 2 and remains the first `M1.1` CI verification gate.

```sql
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS citext;

-- 1. Core Users & Preferences
CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    display_name VARCHAR(100) NOT NULL,
    role VARCHAR(20) NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    is_adult_confirmed BOOLEAN NOT NULL CHECK (is_adult_confirmed = TRUE),
    adult_confirmed_at TIMESTAMPTZ NOT NULL,
    account_status VARCHAR(24) NOT NULL DEFAULT 'active'
        CHECK (account_status IN ('active', 'suspended', 'pending_deletion')),
    token_version INTEGER NOT NULL DEFAULT 1,
    tokens_valid_after TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at TIMESTAMPTZ NULL
);

CREATE TABLE user_identities (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider VARCHAR(32) NOT NULL DEFAULT 'password',
    identifier CITEXT NOT NULL,
    password_hash TEXT NULL,
    last_login_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_identities_provider_identifier UNIQUE (provider, identifier)
);

CREATE TABLE refresh_tokens (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_family_id UUID NOT NULL,
    token_hash CHAR(64) NOT NULL UNIQUE,
    issued_token_version INTEGER NOT NULL,
    user_agent VARCHAR(255) NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ NULL,
    revoked_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE revoked_access_tokens (
    jti UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE user_preferences (
    user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    location VARCHAR(120) NULL,
    preferred_categories TEXT[] NOT NULL DEFAULT '{}'::text[],
    preferred_styles TEXT[] NOT NULL DEFAULT '{}'::text[],
    theme VARCHAR(10) NOT NULL DEFAULT 'light' CHECK (theme IN ('light', 'dark')),
    image_privacy_mode VARCHAR(32) NOT NULL DEFAULT 'private_signed',
    show_ai_badges BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Person Profiles & Reusable Representations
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
    pending_upload_id UUID NULL,
    pending_upload_sha256 VARCHAR(64) NULL,
    pending_upload_expires_at TIMESTAMPTZ NULL,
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

CREATE TABLE person_representations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    person_profile_id UUID NOT NULL REFERENCES person_profiles(id) ON DELETE CASCADE,
    repr_version INTEGER NOT NULL DEFAULT 1,
    status VARCHAR(20) NOT NULL DEFAULT 'computing'
        CHECK (status IN ('computing', 'ready', 'failed', 'superseded')),
    canonical_s3_key TEXT NOT NULL,
    canonical_alt_s3_key TEXT NULL,
    pose_keypoints_s3_key TEXT NOT NULL,
    silhouette_mask_s3_key TEXT NOT NULL,
    face_mask_s3_key TEXT NULL,
    torso_bbox_json JSONB NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_person_repr_version UNIQUE (person_profile_id, repr_version),
    CONSTRAINT uq_person_repr_id_profile UNIQUE (id, person_profile_id)
);

-- 3. Garments, Extraction Assets & Wardrobe
CREATE TABLE garments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_user_id UUID NULL REFERENCES users(id) ON DELETE CASCADE,
    is_system_catalog BOOLEAN NOT NULL DEFAULT FALSE,
    name VARCHAR(160) NOT NULL,
    category VARCHAR(24) NOT NULL
        CHECK (category IN ('upper_body', 'lower_body', 'outerwear', 'other')),
    subcategory VARCHAR(48) NOT NULL,
    is_tryon_supported BOOLEAN NOT NULL DEFAULT FALSE,
    extraction_status VARCHAR(28) NOT NULL DEFAULT 'pending_upload'
        CHECK (extraction_status IN ('pending_upload', 'processing', 'needs_confirmation', 'ready', 'rejected')),
    pending_upload_id UUID NULL,
    pending_upload_sha256 VARCHAR(64) NULL,
    pending_upload_expires_at TIMESTAMPTZ NULL,
    user_confirmed_at TIMESTAMPTZ NULL,
    color VARCHAR(64) NULL,
    color_hex CHAR(7) NULL,
    pattern VARCHAR(32) NULL,
    sleeve_type VARCHAR(24) NULL,
    style_type VARCHAR(32) NULL,
    fit_type VARCHAR(24) NULL,
    brand VARCHAR(80) NULL,
    price_inr NUMERIC(10, 2) NULL,
    import_source VARCHAR(24) NOT NULL DEFAULT 'Upload',
    source_url TEXT NULL,
    garment_version INTEGER NOT NULL DEFAULT 1,
    predicted_attrs_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    rejection_reason TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at TIMESTAMPTZ NULL,
    CONSTRAINT ck_garment_catalog_owner CHECK (
        (is_system_catalog = TRUE AND owner_user_id IS NULL) OR
        (is_system_catalog = FALSE AND owner_user_id IS NOT NULL)
    )
);

CREATE TABLE garment_assets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    garment_id UUID NOT NULL REFERENCES garments(id) ON DELETE CASCADE,
    asset_role VARCHAR(28) NOT NULL
        CHECK (asset_role IN ('sanitized_original', 'isolated_clean', 'segmentation_mask', 'thumbnail')),
    s3_key TEXT NOT NULL,
    mime_type VARCHAR(32) NOT NULL,
    width_px INTEGER NOT NULL,
    height_px INTEGER NOT NULL,
    mask_iou_or_conf REAL NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE wardrobe_items (
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    garment_id UUID NOT NULL REFERENCES garments(id) ON DELETE CASCADE,
    added_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, garment_id)
);

-- 4. Try-On Jobs, Results, Generation Cache & Outfits
CREATE TABLE tryon_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    person_profile_id UUID NOT NULL REFERENCES person_profiles(id) ON DELETE CASCADE,
    person_repr_id UUID NOT NULL,
    garment_id UUID NOT NULL REFERENCES garments(id) ON DELETE CASCADE,
    idempotency_key VARCHAR(128) NULL,
    force_regenerate BOOLEAN NOT NULL DEFAULT FALSE,
    status VARCHAR(20) NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'processing', 'moderating', 'retrying', 'succeeded', 'failed', 'timed_out', 'cancelled')),
    cache_hit BOOLEAN NOT NULL DEFAULT FALSE,
    cached_result_id UUID NULL,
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
    estimated_cost_usd NUMERIC(10, 5) NULL,
    CONSTRAINT ck_tryon_jobs_cache_result CHECK (cache_hit = TRUE OR cached_result_id IS NULL),
    CONSTRAINT uq_jobs_owner_inputs UNIQUE (id, user_id, person_profile_id, garment_id),
    CONSTRAINT fk_jobs_repr_profile FOREIGN KEY (person_repr_id, person_profile_id)
        REFERENCES person_representations (id, person_profile_id) ON DELETE CASCADE
);

CREATE TABLE tryon_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id UUID NOT NULL UNIQUE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    person_profile_id UUID NOT NULL REFERENCES person_profiles(id) ON DELETE CASCADE,
    garment_id UUID NOT NULL REFERENCES garments(id) ON DELETE CASCADE,
    preview_s3_key TEXT NOT NULL,
    width_px INTEGER NOT NULL,
    height_px INTEGER NOT NULL,
    provenance_status VARCHAR(32) NOT NULL DEFAULT 'pending'
        CHECK (provenance_status IN ('pending', 'c2pa_signed', 'iptc_only', 'unsigned')),
    moderation_status VARCHAR(24) NOT NULL DEFAULT 'passed'
        CHECK (moderation_status IN ('passed', 'blocked')),
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at TIMESTAMPTZ NULL,
    CONSTRAINT uq_results_id_user UNIQUE (id, user_id),
    CONSTRAINT fk_results_job_owner_inputs FOREIGN KEY (job_id, user_id, person_profile_id, garment_id)
        REFERENCES tryon_jobs (id, user_id, person_profile_id, garment_id) ON DELETE CASCADE
);

ALTER TABLE tryon_jobs
    ADD CONSTRAINT fk_tryon_jobs_cached_result_owner
    FOREIGN KEY (cached_result_id, user_id)
    REFERENCES tryon_results (id, user_id)
    ON DELETE SET NULL (cached_result_id);

CREATE TABLE generation_cache (
    cache_key CHAR(64) PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    result_id UUID NOT NULL,
    hit_count INTEGER NOT NULL DEFAULT 0,
    expires_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_cache_result_owner FOREIGN KEY (result_id, user_id)
        REFERENCES tryon_results(id, user_id) ON DELETE CASCADE
);

CREATE TABLE outfits (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name VARCHAR(120) NOT NULL,
    person_profile_id UUID NOT NULL REFERENCES person_profiles(id) ON DELETE CASCADE,
    source_result_id UUID NULL,
    saved_image_s3_key TEXT NOT NULL,
    customization_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    notes TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at TIMESTAMPTZ NULL,
    CONSTRAINT uq_outfits_id_user UNIQUE (id, user_id),
    CONSTRAINT fk_outfits_source_result_owner FOREIGN KEY (source_result_id, user_id)
        REFERENCES tryon_results (id, user_id) ON DELETE SET NULL (source_result_id)
);

CREATE TABLE outfit_items (
    outfit_id UUID NOT NULL,
    user_id UUID NOT NULL,
    slot VARCHAR(20) NOT NULL CHECK (slot IN ('upper_body', 'lower_body', 'outerwear')),
    garment_id UUID NULL REFERENCES garments(id) ON DELETE SET NULL,
    item_snapshot_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (outfit_id, slot),
    CONSTRAINT fk_outfit_items_outfit_owner FOREIGN KEY (outfit_id, user_id)
        REFERENCES outfits (id, user_id) ON DELETE CASCADE
);

-- 5. Privacy Consent, 72h Deletion & Non-PII Audit Logs
CREATE TABLE consent_records (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    consent_type VARCHAR(40) NOT NULL,
    policy_version VARCHAR(24) NOT NULL,
    granted BOOLEAN NOT NULL,
    ip_prefix VARCHAR(45) NULL,
    granted_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE deletion_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    actor_user_hash CHAR(64) NOT NULL,
    target_type VARCHAR(24) NOT NULL
        CHECK (target_type IN ('account', 'person_profile', 'garment', 'outfit', 'tryon_result')),
    target_id UUID NOT NULL,
    s3_keys_to_purge JSONB NOT NULL DEFAULT '[]'::jsonb,
    status VARCHAR(24) NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 's3_purged', 'completed', 'failed_retry')),
    requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    sla_deadline_at TIMESTAMPTZ NOT NULL,
    s3_purged_at TIMESTAMPTZ NULL,
    kms_shredded_at TIMESTAMPTZ NULL,
    completed_at TIMESTAMPTZ NULL
);

CREATE TABLE audit_logs (
    id BIGSERIAL PRIMARY KEY,
    actor_user_hash CHAR(64) NULL,
    event_type VARCHAR(64) NOT NULL,
    resource_type VARCHAR(32) NULL,
    resource_id UUID NULL,
    outcome VARCHAR(24) NOT NULL CHECK (outcome IN ('success', 'denied', 'error')),
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 6. Cross-Tenant Invariant Guard for Shared Catalog/Sample & Cached Result References
CREATE OR REPLACE FUNCTION fn_guard_cross_tenant_refs()
RETURNS TRIGGER AS $$
DECLARE
    v_profile_owner UUID;
    v_profile_sample BOOLEAN;
    v_garment_owner UUID;
    v_garment_catalog BOOLEAN;
    v_res_user UUID;
    v_res_profile UUID;
    v_res_garment UUID;
BEGIN
    IF TG_TABLE_NAME IN ('tryon_jobs', 'outfits') THEN
        SELECT user_id, is_sample_model INTO v_profile_owner, v_profile_sample
        FROM person_profiles WHERE id = NEW.person_profile_id;
        IF NOT FOUND OR (NOT v_profile_sample AND v_profile_owner IS DISTINCT FROM NEW.user_id) THEN
            RAISE EXCEPTION 'Cross-tenant person_profile reference denied (%)', NEW.person_profile_id;
        END IF;
    END IF;

    IF TG_TABLE_NAME IN ('tryon_jobs', 'wardrobe_items', 'outfit_items') THEN
        IF NEW.garment_id IS NOT NULL THEN
            SELECT owner_user_id, is_system_catalog INTO v_garment_owner, v_garment_catalog
            FROM garments WHERE id = NEW.garment_id;
            IF NOT FOUND OR (NOT v_garment_catalog AND v_garment_owner IS DISTINCT FROM NEW.user_id) THEN
                RAISE EXCEPTION 'Cross-tenant garment reference denied (%)', NEW.garment_id;
            END IF;
        END IF;
    END IF;

    IF TG_TABLE_NAME = 'tryon_jobs' AND NEW.cached_result_id IS NOT NULL THEN
        SELECT user_id, person_profile_id, garment_id
        INTO v_res_user, v_res_profile, v_res_garment
        FROM tryon_results WHERE id = NEW.cached_result_id;
        IF NOT FOUND OR v_res_user IS DISTINCT FROM NEW.user_id
           OR v_res_profile IS DISTINCT FROM NEW.person_profile_id
           OR v_res_garment IS DISTINCT FROM NEW.garment_id THEN
            RAISE EXCEPTION 'Cached result input/owner mismatch (%)', NEW.cached_result_id;
        END IF;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_tryon_jobs_tenant_guard
    BEFORE INSERT OR UPDATE ON tryon_jobs
    FOR EACH ROW EXECUTE FUNCTION fn_guard_cross_tenant_refs();

CREATE TRIGGER trg_outfits_tenant_guard
    BEFORE INSERT OR UPDATE ON outfits
    FOR EACH ROW EXECUTE FUNCTION fn_guard_cross_tenant_refs();

CREATE TRIGGER trg_outfit_items_tenant_guard
    BEFORE INSERT OR UPDATE ON outfit_items
    FOR EACH ROW EXECUTE FUNCTION fn_guard_cross_tenant_refs();

CREATE TRIGGER trg_wardrobe_tenant_guard
    BEFORE INSERT OR UPDATE ON wardrobe_items
    FOR EACH ROW EXECUTE FUNCTION fn_guard_cross_tenant_refs();

-- 7. Key Partial & Unique Indexes
CREATE INDEX idx_users_active ON users (id) WHERE deleted_at IS NULL;
CREATE INDEX idx_refresh_family ON refresh_tokens (token_family_id, user_id);
CREATE INDEX idx_revoked_jti_expiry ON revoked_access_tokens (expires_at);
CREATE INDEX idx_profiles_user_active ON person_profiles (user_id, created_at DESC) WHERE deleted_at IS NULL;
CREATE UNIQUE INDEX uq_active_person_repr ON person_representations (person_profile_id) WHERE is_active = TRUE;
CREATE INDEX idx_garments_owner_active ON garments (owner_user_id, category, is_tryon_supported) WHERE deleted_at IS NULL;
CREATE INDEX idx_jobs_user_status ON tryon_jobs (user_id, queued_at DESC) INCLUDE (status, garment_id);
CREATE UNIQUE INDEX uq_jobs_idempotency ON tryon_jobs (user_id, idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX idx_results_unsaved_expiry ON tryon_results (expires_at) WHERE deleted_at IS NULL;
CREATE INDEX idx_deletions_pending ON deletion_requests (sla_deadline_at) WHERE status IN ('pending', 's3_purged', 'failed_retry');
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
