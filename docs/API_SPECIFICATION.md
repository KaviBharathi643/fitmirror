# FitMirror — REST API Specification (`/api/v1/`) (`API_SPECIFICATION.md`)

> **Status:** Stage B Technical Blueprint (Documentation Only — Backend Implementation Not Started).
>
> **Framework & Versioning:** FastAPI (`Python 3.11+`), client-agnostic versioned REST under `/api/v1/`, mobile-ready (`ADR-018`).
>
> **Unrestricted V1 Policy (`ADR-003`, `ADR-012`, `FR-JOB-004`, `NFR-AVAIL-001`):**
> - Open registration (`FR-AUTH-003` Confirmed; `FR-AUTH-002` Superseded) with **zero account cap**.
> - **Unlimited generations** per user, concurrent requests allowed, free cache reuse, free manual regeneration, and zero failure penalties.
> - **No quota, credit, payment, or subscription endpoints** in V1.
> - Rate limiting applies strictly to **conservative IP-based abuse protection** (`PQ-006`) and **configurable worker queue backpressure** calibrated from capacity evidence (`NFR-AVAIL-001`).

---

## 1. Global API Conventions

### 1.1 Base URL, Versioning & Headers
- **Base Path:** `https://{api-host}/api/v1` (URI path versioning per `ADR-018`; backward-compatible additive JSON fields only within `v1`).
- **Serialization:** JSON (`application/json`), UTF-8, `snake_case` field names, ISO-8601 UTC timestamps (`YYYY-MM-DDTHH:MM:SSZ`), UUID strings for IDs.
- **Standard Request Headers:**
  - `Authorization: Bearer <access_jwt>` (required on protected endpoints).
  - `X-Request-ID: <uuid>` (optional client trace ID; echoed in responses & logs).
  - `Idempotency-Key: <string>` (recommended on `POST /tryon/jobs`, `POST /outfits`, `POST /profiles`, `DELETE /users/me`; scopes `(user_id, key)` cleanly).
- **Security & Caching Response Headers (`ADR-016`):** Signed asset endpoints emit `Cache-Control: private, no-store, max-age=0`, `X-Content-Type-Options: nosniff`, `X-Request-ID`.

### 1.2 Standard Error Envelope
All `4xx`/`5xx` errors return a uniform Pydantic-validated payload:

```json
{
  "error": {
    "code": "GARMENT_NOT_TRYON_SUPPORTED",
    "message": "Only upper-body tops (T-shirts, shirts, polo shirts, sweatshirts) are enabled for V1 virtual try-on.",
    "details": [
      {
        "field": "garment_id",
        "issue": "subcategory 'Casual Blazers' has is_tryon_supported=false"
      }
    ],
    "request_id": "7f3c8e20-6f9e-4c4b-9e6a-0c8e882a1041",
    "retryable": false
  }
}
```

### 1.3 Cursor Pagination, Filtering & Sorting
Collection endpoints support cursor pagination (`cursor`, `limit` default `20`, max `100`):
```json
{
  "items": [],
  "page": {
    "next_cursor": "eyJjcmVhdGVkX2F0IjoiMjAyNi0xMi0yOFQxMTowMDowMFoifQ==",
    "has_more": true,
    "limit": 20
  }
}
```

### 1.4 Signed URLs, Direct Upload Enforcement, Async Polling & Rate-Limiting Policy
- **Direct Upload Enforcement (`SECURITY_AND_PRIVACY.md §3.1` — Unverified `M1.3` PoC Required):** Client requests `/upload-url` with `content_type`, `byte_size`, and optional `sha256_base64` (persisted as `pending_upload_sha256` when supplied and bound to `x-amz-checksum-sha256`). Server binds a 5-min `pending_upload_id` ticket to the resource and generates a pre-signed S3 `PUT` URL binding `Content-Type` + exact `Content-Length` *(subject to `M1.3` `boto3`/browser CORS PoC verification; falling back to `S3 Presigned POST` `content-length-range` if needed—not yet tested against live AWS S3)*. On `/confirm`, FastAPI synchronously verifies `pending_upload_id` ownership, `S3 HeadObject` (`1,024 .. 15,728,640` bytes), and `ChecksumSHA256` against `pending_upload_sha256` before dispatching the sanitization worker.
- **Signed Read URLs & Honest Exposure Window (`SECURITY_AND_PRIVACY.md §4.1`):** Responses return `{ "url": "...", "expires_at": "..." }` with `Cache-Control: private, no-store, max-age=0`. Recommended TTLs: **`5 min`** for personal portraits/representations and **`15 min`** for generated previews/saved outfits. Setting `deleted_at` at `T=0` immediately prevents issuing **new** signed URLs; any already-minted S3 URL remains valid up to its short TTL or earlier async S3 `DeleteObject`.
- **Async Polling (`GET /tryon/jobs/{job_id}`):** Recommended adaptive poll schedule: `1.5 s` for first `15 s`, then `2.5 s` up to `90 s` timeout (`Server-Sent Events` / WebSockets deferred optional enhancement). Honor `Retry-After` if `503 QUEUE_BACKPRESSURE` or `429 RATE_LIMIT_EXCEEDED` is returned.
- **Abuse-Only Rate Limiting (`PQ-006`, `NFR-AVAIL-001`):** Conservative IP throttling protects signup/login/auth against automated floods without blocking shared carrier NATs or testing accounts. Global queue backpressure thresholds remain **configurable** (`503 SERVICE_BUSY` + `Retry-After`) based on Phase 3 empirical worker benchmarks.

---

## 2. Authentication & Session Endpoints (`FR-AUTH`)

### 2.1 `POST /api/v1/auth/register`
- **Auth:** Public (Conservative IP rate limit `PQ-006`).
- **Purpose:** Open email + password registration with mandatory 18+ confirmation (`ADR-003`, `ADR-007`). **No account cap, OTP, or invite code.**
- **Request Body:**
```json
{
  "email": "shopper@example.com",
  "password": "StrongPassword#2026",
  "display_name": "Aarav Sharma",
  "is_adult_confirmed": true,
  "accepted_terms_version": "v1-2026-12"
}
```
- **Validation Rules:** Valid email syntax (`CITEXT` normalized); password 10–128 chars; `is_adult_confirmed === true`; `display_name` 2–100 chars.
- **Response (`201 Created`):**
```json
{
  "user": {
    "id": "uuid",
    "display_name": "Aarav Sharma",
    "email": "shopper@example.com",
    "role": "user",
    "is_adult_confirmed": true,
    "created_at": "2026-12-28T11:30:00Z"
  },
  "tokens": {
    "access_token": "<ed25519_jwt>",
    "refresh_token": "<opaque_256bit_secret>",
    "token_type": "bearer",
    "expires_in": 900
  }
}
```
- **Status Codes:** `201`, `409 AUTH_EMAIL_ALREADY_EXISTS`, `422 VALIDATION_ERROR` (e.g., underage `is_adult_confirmed=false`), `429 RATE_LIMIT_EXCEEDED`.
- **DB Entities:** `users`, `user_identities`, `user_preferences`, `refresh_tokens`, `consent_records`.

### 2.2 `POST /api/v1/auth/login`
- **Auth:** Public (per-(IP, email) anti-brute-force backoff).
- **Purpose:** Authenticate user and start a refresh token family.
- **Request Body:** `{ "email": "...", "password": "..." }`
- **Response (`200 OK`):** Same `{ user, tokens }` envelope as `2.1`.
- **Status Codes:** `200`, `401 AUTH_INVALID_CREDENTIALS`, `403 ACCOUNT_SUSPENDED`, `429 RATE_LIMIT_EXCEEDED`.
- **DB Entities:** `user_identities`, `users`, `refresh_tokens`, `audit_logs`.

### 2.3 `POST /api/v1/auth/refresh`
- **Auth:** Public (requires valid opaque `refresh_token` in body or `HttpOnly` cookie). Clients must wrap refresh calls in an in-memory single-flight lock (`SYSTEM_ARCHITECTURE.md §7`).
- **Purpose:** Atomically rotate refresh token (`Option B`: `FOR UPDATE` marks `used_at = NOW()` and inserts successor sharing `token_family_id` & `issued_token_version`, without self-FK). Replaying an already-used or revoked token atomically revokes the entire `token_family_id` and increments `users.token_version = token_version + 1` (sole monotonic ordering mechanism, avoiding app-vs-DB clock skew), immediately invalidating all active access tokens in PostgreSQL (`SECURITY_AND_PRIVACY.md §2.3`). Also verifies `rt.issued_token_version == user.token_version` so an in-flight `login` racing `logout-all` can never leave an orphan refresh token usable.
- **Request Body:** `{ "refresh_token": "<opaque_secret>" }`
- **Response (`200 OK`):** `{ "tokens": { "access_token": "...", "refresh_token": "...", "token_type": "bearer", "expires_in": 900 } }`
- **Status Codes:** `200`, `401 AUTH_TOKEN_INVALID_OR_EXPIRED`, `401 AUTH_TOKEN_REUSE_DETECTED`, `401 AUTH_TOKEN_REVOKED`, `403 ACCOUNT_SUSPENDED`, `503 SERVICE_UNAVAILABLE` (fail closed if DB unreachable).
- **DB Entities:** `refresh_tokens`, `users`, `audit_logs`.

### 2.4 `POST /api/v1/auth/logout`
- **Auth:** Bearer JWT (`current_user`).
- **Purpose:**
  - When `all_sessions = false`: inside one PostgreSQL transaction, sets `revoked_at = NOW()` on the presented `refresh_token` **and** inserts `jti` into `revoked_access_tokens` (`expires_at = jwt.exp`), then mirrors `SETEX revoked_jti:{jti}` (`<=15m` TTL) in durable Redis (`AOF`). Because PostgreSQL `revoked_access_tokens` is authoritative inside the single DB auth lookup, Redis failover/data loss never re-authorizes a logged-out JWT (protected endpoints fail closed `503` if PostgreSQL or Redis check errors). Leaves other devices' sessions intact.
  - When `all_sessions = true`: revokes all active user `refresh_tokens` and increments `users.token_version = token_version + 1` (`tokens_valid_after = clock_timestamp()` audit timestamp) in PostgreSQL, terminating **all** access tokens immediately with zero Redis cache dependency (`SECURITY_AND_PRIVACY.md §2.3`).
- **Request Body:** `{ "refresh_token": "...", "all_sessions": false }`
- **Response (`204 No Content`):** Empty body.
- **Status Codes:** `204`, `401 UNAUTHORIZED`, `503 SERVICE_UNAVAILABLE`.
- **DB Entities:** `refresh_tokens`, `revoked_access_tokens`, `users`, `audit_logs`.

---

## 3. User Profile & Preferences (`FR-AUTH`, Phase 1 `/profile` & `/settings`)

### 3.1 `GET /api/v1/users/me` & `PATCH /api/v1/users/me`
- **Auth:** Bearer JWT (`user`).
- **Purpose:** Retrieve or update authenticated user's `display_name`, `location`, `preferred_categories`, `preferred_styles`, and UI `settings` (`theme`, `image_privacy_mode`, `show_ai_badges`).
- **`PATCH` Request Body:**
```json
{
  "display_name": "Aarav S.",
  "preferences": {
    "location": "Bengaluru, India",
    "preferred_categories": ["upper_body"],
    "preferred_styles": ["Casual", "Smart Casual"],
    "theme": "light",
    "show_ai_badges": true
  }
}
```
- **Response (`200 OK`):** Merged user + preferences + non-PII counters (`saved_outfits_count`, `wardrobe_count`, `profiles_count`).
- **Status Codes:** `200`, `401`, `422 VALIDATION_ERROR`.
- **DB Entities:** `users`, `user_preferences`, `person_profiles`, `wardrobe_items`, `outfits`.

---

## 4. Personal Profile Management & Photo Upload (`FR-PROF`)

### 4.1 `GET /api/v1/profiles`
- **Auth:** Bearer JWT (`user`).
- **Purpose:** List user's personal self-portrait profiles plus built-in sample demo models (`include_samples=true`, default `true`). Supports `framing_type` filter (`upper_body` | `full_body`).
- **Response (`200 OK`):**
```json
{
  "items": [
    {
      "id": "uuid",
      "is_sample_model": false,
      "name": "Morning Studio Portrait",
      "framing_type": "upper_body",
      "validation_status": "ready",
      "active_repr_id": "uuid",
      "preview_url": { "url": "https://s3...", "expires_at": "2026-12-28T11:45:00Z" },
      "rejection_code": null,
      "rejection_message": null,
      "created_at": "2026-12-28T11:00:00Z"
    }
  ],
  "page": { "next_cursor": null, "has_more": false, "limit": 20 }
}
```
- **Status Codes:** `200`, `401`.
- **DB Entities:** `person_profiles`, `person_representations`.

### 4.2 `POST /api/v1/profiles`
- **Auth:** Bearer JWT (`user`).
- **Purpose:** Create a named personal profile after recording itemized consent (`ADR-004`, `ADR-007`, `ADR-020`). Strictly self-portrait attestation in V1 testing.
- **Request Body:**
```json
{
  "name": "Standing Casual Framing",
  "framing_type": "upper_body",
  "is_self_portrait_attested": true,
  "consents": [
    { "consent_type": "portrait_storage_india", "policy_version": "v1-2026-12", "granted": true },
    { "consent_type": "ephemeral_inference_singapore", "policy_version": "v1-2026-12", "granted": true },
    { "consent_type": "no_training_policy", "policy_version": "v1-2026-12", "granted": true }
  ]
}
```
- **Validation Rules:** `framing_type` in `['upper_body', 'full_body']`; `is_self_portrait_attested === true`; all required consents `granted === true`.
- **Response (`201 Created`):** Profile object with `validation_status: "pending_upload"`.
- **Status Codes:** `201`, `401`, `422 CONSENT_OR_SELF_ATTESTATION_REQUIRED`.
- **DB Entities:** `person_profiles`, `consent_records`.

### 4.3 `GET /api/v1/profiles/{profile_id}` & `PATCH /api/v1/profiles/{profile_id}`
- **Auth:** Bearer JWT (`user`, owner-scoped except read-only `is_sample_model=true` on `GET`).
- **Purpose:** Fetch single profile with signed preview URL & `validation_status`, or rename profile (`PATCH { "name": "..." }`).
- **Status Codes:** `200`, `401`, `404 NOT_FOUND`, `422`.
- **DB Entities:** `person_profiles`, `person_representations`.

### 4.4 `POST /api/v1/profiles/{profile_id}/photo/upload-url`
- **Auth:** Bearer JWT (`user`, owner-scoped).
- **Purpose:** Bind a 5-min `pending_upload_id` ticket (plus `pending_upload_sha256` if `sha256_base64` is supplied) to `person_profiles` and issue a pre-signed S3 `PUT` URL to `staging/{user_id}/{upload_id}` targeting SigV4 `Content-Type` and exact `Content-Length` *(subject to `M1.3` AWS SDK/browser CORS PoC verification; `ADR-016`, `SECURITY_AND_PRIVACY.md §3.1`)*.
- **Request Body:** `{ "content_type": "image/jpeg", "byte_size": 2480192, "sha256_base64": null }`
- **Validation Rules:** `content_type` in `['image/jpeg', 'image/png', 'image/webp']`; `1024 <= byte_size <= 15728640` (15 MB).
- **Response (`200 OK`):** `{ "upload_id": "uuid", "upload_url": "https://s3...", "required_headers": { "Content-Type": "image/jpeg", "Content-Length": "2480192" }, "expires_at": "..." }`
- **Status Codes:** `200`, `401`, `404`, `422 INVALID_UPLOAD_PARAMS`, `429 RATE_LIMIT_EXCEEDED`.
- **DB Entities:** `person_profiles`.

### 4.5 `POST /api/v1/profiles/{profile_id}/photo/confirm`
- **Auth:** Bearer JWT (`user`, owner-scoped).
- **Purpose:** Verify `upload_id == profile.pending_upload_id` (unexpired), run synchronous **`S3 HeadObject`** check validating object existence, actual `ContentLength` (`1,024 .. 15,728,640` bytes), and `ChecksumSHA256` against persisted `pending_upload_sha256` when supplied, clear upload ticket fields, and dispatch async `Taskiq` sanitization (`magic-byte` + EXIF strip), pose/mirror-selfie/NSFW validation, and reusable `person_representations` precomputation (`AI_ENGINE_SPEC.md §2–3`).
- **Request Body:** `{ "upload_id": "uuid" }`
- **Response (`202 Accepted`):** `{ "profile_id": "uuid", "validation_status": "validating", "poll_url": "/api/v1/profiles/{profile_id}/validation-status" }`
- **Status Codes:** `202`, `401`, `404`, `409 UPLOAD_TICKET_MISMATCH_OR_EXPIRED`, `409 UPLOAD_CHECKSUM_MISMATCH`, `409 STAGING_OBJECT_NOT_FOUND`, `413 PAYLOAD_TOO_LARGE`.
- **DB Entities:** `person_profiles`, `person_representations`.

### 4.6 `GET /api/v1/profiles/{profile_id}/validation-status`
- **Auth:** Bearer JWT (`user`, owner-scoped).
- **Purpose:** Poll validation gate outcome (`pending_upload` | `validating` | `ready` | `rejected` | `failed`). On `rejected`, returns `rejection_code` + actionable guidance.
- **Response (`200 OK`):** `{ "profile_id": "uuid", "validation_status": "ready", "active_repr_id": "uuid", "rejection_code": null, "rejection_message": null }`
- **Status Codes:** `200`, `401`, `404`.
- **DB Entities:** `person_profiles`, `person_representations`.

### 4.7 `DELETE /api/v1/profiles/{profile_id}`
- **Auth:** Bearer JWT (`user`, owner-scoped).
- **Purpose:** Immediately revoke access (`deleted_at = NOW()`) and enqueue 72-hour permanent purge across S3 + PostgreSQL + optional KMS DEK (`ADR-014`). Rejects sample models (`403`).
- **Response (`202 Accepted`):** `{ "deletion_request_id": "uuid", "status": "pending", "sla_deadline_at": "2026-12-31T11:30:00Z" }`
- **Status Codes:** `202`, `401`, `403`, `404`.
- **DB Entities:** `person_profiles`, `person_representations`, `deletion_requests`, `audit_logs`.

---

## 5. Garment Library, Upload, URL Import & Classification (`FR-GARM`)

### 5.1 `GET /api/v1/garments` & `GET /api/v1/garments/{garment_id}`
- **Auth:** Bearer JWT (`user`).
- **Purpose:** List/filter/search system catalog garments + authenticated user's own uploaded/imported garments. Replaces static `SAMPLE_GARMENTS` + `customGarments` merge in `useAppStore.ts`.
- **Query Params:** `q` (name/brand/color search), `category` (`upper_body|lower_body|outerwear`), `subcategory`, `tryon_supported` (`true|false`), `color`, `source`, `scope` (`all|catalog|mine`), `sort` (`newest|name_asc|price_asc|price_desc`), `cursor`, `limit`.
- **Response (`200 OK`):** Items include `id`, `name`, `category`, `subcategory`, `is_tryon_supported`, `extraction_status`, `color`, `color_hex`, `pattern`, `sleeve_type`, `style_type`, `price_inr`, `brand`, `import_source`, `source_url`, and signed `image_url` (`clean` extracted asset or fallback sanitized image).
- **Status Codes:** `200`, `401`, `404` (`GET` by ID).
- **DB Entities:** `garments`, `garment_assets`.

### 5.2 `POST /api/v1/garments/upload-url` & `POST /api/v1/garments/{garment_id}/confirm-upload`
- **Auth:** Bearer JWT (`user`).
- **Purpose:** Bind a 5-min `pending_upload_id` ticket (plus optional `pending_upload_sha256`) to a new `garments` draft (or `draft_garment_id` from `/import-url`) and issue a pre-signed S3 `PUT` URL targeting `Content-Type` + exact `Content-Length` *(subject to `M1.3` AWS SDK/browser CORS PoC)*. On `/confirm-upload`, synchronously verify `pending_upload_id`, **`S3 HeadObject`** size (`1,024 .. 15,728,640` bytes), and `ChecksumSHA256` against `pending_upload_sha256` when supplied, then dispatch async sanitization (`magic-byte` + EXIF strip) + `Grounded-SAM-2` / `BiRefNet` + `Florence-2` / `SigLIP 2` extraction & classification (`AI_ENGINE_SPEC.md §4`).
- **Upload-URL Request Body:** `{ "content_type": "image/jpeg", "byte_size": 1843200, "sha256_base64": null, "draft_garment_id": null }`
- **Upload-URL Response (`200 OK`):** `{ "garment_id": "uuid", "upload_id": "uuid", "upload_url": "https://s3...", "required_headers": { "Content-Type": "image/jpeg", "Content-Length": "1843200" }, "expires_at": "..." }`
- **Confirm Request Body:** `{ "upload_id": "uuid", "crop_bbox": [x1, y1, x2, y2] }` (`crop_bbox` normalized `0..1` optional user override for cluttered/model-worn fallback).
- **Response (`202 Accepted`):**
```json
{
  "garment_id": "uuid",
  "extraction_status": "processing",
  "poll_url": "/api/v1/garments/uuid"
}
```
- **When extraction completes (`GET /api/v1/garments/{garment_id}`):** Returns `extraction_status: "needs_confirmation"` (or `"ready"` / `"rejected"`), signed `isolated_image_url`, `mask_preview_url`, extraction confidence, predicted attributes, and computed `is_tryon_supported` flag.
- **Status Codes:** `200`/`202`, `401`, `404`, `409 UPLOAD_TICKET_MISMATCH_OR_EXPIRED`, `409 UPLOAD_CHECKSUM_MISMATCH`, `409 STAGING_OBJECT_NOT_FOUND`, `413 PAYLOAD_TOO_LARGE`, `422`.
- **DB Entities:** `garments`, `garment_assets`.

### 5.3 `POST /api/v1/garments/import-url`
- **Auth:** Bearer JWT (`user`).
- **Purpose:** Recognize e-commerce platform (`Amazon`, `Flipkart`, `Myntra`, `Other`) and parse non-scraping product metadata if accessible via SSRF-hardened HTTPS fetch (`ADR-005`), **always** returning seamless `manual_upload_required` guidance if blocked, CAPTCHA-gated, or ToS-restricted. Never scrapes aggressively.
- **Request Body:** `{ "source_url": "https://www.myntra.com/..." }`
- **Response (`200 OK`):**
```json
{
  "draft_garment_id": "uuid",
  "detected_source": "Myntra",
  "extraction_outcome": "manual_upload_required",
  "prefilled_metadata": {
    "name": "Olive Oxford Casual Shirt",
    "brand": null,
    "source_url": "https://www.myntra.com/..."
  },
  "message": "Automated image retrieval is disabled/blocked for this retailer. Please upload a clean product image or screenshot to continue."
}
```
- **Status Codes:** `200`, `401`, `422 INVALID_OR_DISALLOWED_URL` (blocks non-HTTPS/private IP/SSRF targets), `429 RATE_LIMIT_EXCEEDED`.
- **DB Entities:** `garments`, `audit_logs`.

### 5.4 `POST /api/v1/garments/{garment_id}/confirm-classification`
- **Auth:** Bearer JWT (`user`, owner-scoped).
- **Purpose:** User confirms or corrects AI-predicted garment attributes (`ADR-008`) and accepts extracted isolation mask before using garment in try-on or saving to Wardrobe. Server authoritatively computes `is_tryon_supported = (subcategory IN ['T-Shirts', 'Formal Shirts', 'Casual Shirts', 'Polo Shirts', 'Sweatshirts'])`.
- **Request Body:**
```json
{
  "name": "Ivory Supima Crew T-Shirt",
  "category": "upper_body",
  "subcategory": "T-Shirts",
  "color": "Ivory",
  "color_hex": "#F5F2EB",
  "pattern": "Solid",
  "sleeve_type": "Half Sleeve",
  "style_type": "Minimalist",
  "brand": "Studio Sample",
  "price_inr": 1499,
  "confirm_extracted_mask": true,
  "add_to_wardrobe": true
}
```
- **Response (`200 OK`):** Updated `Garment` with `extraction_status: "ready"`, authoritative `is_tryon_supported`, and optional `wardrobe_added: true`.
- **Status Codes:** `200`, `401`, `404`, `409 GARMENT_NOT_EXTRACTED`, `422`.
- **DB Entities:** `garments`, `wardrobe_items`.

### 5.5 `PATCH /api/v1/garments/{garment_id}` & `DELETE /api/v1/garments/{garment_id}`
- **Auth:** Bearer JWT (`user`, owner-scoped).
- **Purpose:** Edit metadata or delete user-uploaded garment (`72h` permanent S3/DB purge via `deletion_requests`, returning `202`).
- **Status Codes:** `200`/`202`, `401`, `403` (cannot delete system catalog item), `404`.
- **DB Entities:** `garments`, `garment_assets`, `deletion_requests`.

---

## 6. Wardrobe Management (`FR-WARD`, Phase 1 `wardrobeService`)

### 6.1 `GET /api/v1/wardrobe`
- **Auth:** Bearer JWT (`user`).
- **Purpose:** List user's pinned wardrobe garments with filters (`q`, `category`, `color`, `tryon_supported`, `cursor`, `limit`). Includes usable unsupported garments clearly tagged `is_tryon_supported: false` (`"Unavailable for virtual try-on"` per `FR-GARM-005`).
- **Status Codes:** `200`, `401`.
- **DB Entities:** `wardrobe_items`, `garments`, `garment_assets`.

### 6.2 `PUT /api/v1/wardrobe/{garment_id}` & `DELETE /api/v1/wardrobe/{garment_id}`
- **Auth:** Bearer JWT (`user`).
- **Purpose:** Idempotently add (`PUT` → `200`/`201`) or unpin (`DELETE` → `204`) a system catalog item or user's own confirmed garment in My Wardrobe.
- **Status Codes:** `200`, `201`, `204`, `401`, `404`, `409 GARMENT_REJECTED`.
- **DB Entities:** `wardrobe_items`, `garments`.

---

## 7. Virtual Try-On Jobs, Results & Manual Regeneration (`FR-TRYON`, `FR-JOB`)

### 7.1 `POST /api/v1/tryon/jobs`
- **Auth:** Bearer JWT (`user`). Supports `Idempotency-Key` header.
- **Purpose:** Initiate single upper-body virtual try-on generation (`ADR-008`, `ADR-009`). **Unlimited generations & concurrent requests allowed (`FR-JOB-004`).** Every accepted non-replayed request persists an auditable `tryon_jobs` row—including cache hits (`status = "succeeded"`, `cache_hit = true`, `cached_result_id = hit.result_id`).
- **Request Body:**
```json
{
  "person_profile_id": "uuid",
  "garment_id": "uuid",
  "force_regenerate": false,
  "generation_settings": {
    "target_resolution": "768x1024",
    "provider_preference": "default"
  }
}
```
- **Execution, Idempotency & Concurrency Rules:**
  1. **Ownership & Eligibility:** `person_profile` must belong to user (or be a system sample) with `validation_status == 'ready'` + active `person_representation`. `garment` must be owned by user (or system catalog) with `extraction_status == 'ready'` AND `is_tryon_supported === true` (else `422 GARMENT_NOT_TRYON_SUPPORTED`).
  2. **Idempotency Replay:** If `Idempotency-Key` matches an existing row in `tryon_jobs (user_id, idempotency_key)`: if `(person_profile_id, garment_id, force_regenerate)` match, immediately return that existing `job_id` (`200`/`202`, header `X-Idempotency-Replayed: true`) with zero duplicate enqueueing; if payload differs, return `409 IDEMPOTENCY_KEY_CONFLICT`.
  3. **Cache Hit (`force_regenerate == false`):** Lookup `generation_cache JOIN tryon_results` (`expires_at > NOW() AND deleted_at IS NULL`). On hit, atomically insert a `tryon_jobs` row (`status = 'succeeded'`, `cache_hit = true`, `cached_result_id = hit.result_id`, `completed_at = NOW()`), increment `generation_cache.hit_count`, commit, and return `200 OK` with `job_id`, `status: "succeeded"`, `cache_hit: true`, and `result`.
  4. **Cache Miss or `force_regenerate == true`:** Check configurable queue backpressure (`NFR-AVAIL-001`), insert `tryon_jobs` (`status = 'queued'`, `cache_hit = false`), commit, dispatch via `JobDispatcher`, and return `202 Accepted`. Concurrent identical requests with distinct/absent `Idempotency-Key` headers execute independently without restriction.
- **Response (`200 OK` on Cache Hit OR `202 Accepted` on Enqueued Async Job):**
```json
{
  "job_id": "uuid",
  "status": "queued",
  "cache_hit": false,
  "person_profile_id": "uuid",
  "person_repr_id": "uuid",
  "garment_id": "uuid",
  "provider": "vertex_ai",
  "poll_url": "/api/v1/tryon/jobs/uuid",
  "result": null,
  "queued_at": "2026-12-28T11:32:00Z"
}
```
*(When `cache_hit: true`, `status: "succeeded"` and `result` is populated inline with a short-lived signed preview URL; `GET /api/v1/tryon/jobs/{job_id}` returns the identical structure via `cached_result_id`.)*
- **Status Codes:** `200` (cache hit or terminal idempotent replay), `202` (queued or in-flight idempotent replay), `401`, `404`, `409 PROFILE_NOT_READY`, `409 IDEMPOTENCY_KEY_CONFLICT`, `422 GARMENT_NOT_TRYON_SUPPORTED`, `503 QUEUE_BACKPRESSURE` (only if global capacity threshold exceeded `NFR-AVAIL-001`, with `Retry-After`).
- **DB Entities:** `tryon_jobs`, `generation_cache`, `tryon_results`, `person_profiles`, `person_representations`, `garments`.

### 7.2 `GET /api/v1/tryon/jobs/{job_id}` & `GET /api/v1/tryon/jobs`
- **Auth:** Bearer JWT (`user`, owner-scoped).
- **Purpose:** Poll job status (`queued | processing | moderating | retrying | succeeded | failed | timed_out | cancelled`) or list generation history (`status` filter, cursor pagination).
- **Response (`200 OK` when `succeeded`):**
```json
{
  "job_id": "uuid",
  "status": "succeeded",
  "cache_hit": false,
  "attempt_count": 1,
  "provider": "vertex_ai",
  "model_version": "virtual-try-on-001",
  "duration_ms": 13420,
  "error": null,
  "result": {
    "id": "uuid",
    "width_px": 768,
    "height_px": 1024,
    "preview_url": { "url": "https://s3...", "expires_at": "..." },
    "ai_disclosure_badge": "AI-Generated Preview",
    "provenance_status": "c2pa_signed",
    "expires_at": "2027-01-04T11:32:14Z"
  }
}
```
- **Status Codes:** `200`, `401`, `404`.
- **DB Entities:** `tryon_jobs`, `tryon_results`.

### 7.3 `POST /api/v1/tryon/jobs/{job_id}/regenerate`
- **Auth:** Bearer JWT (`user`, owner-scoped).
- **Purpose:** Convenience manual **Regenerate** endpoint (`FR-JOB-003`, `ADR-011`) reusing `(person_profile_id, garment_id)` from `job_id` while setting `force_regenerate = true` to bypass cache. Never restricted by quotas.
- **Response (`202 Accepted`):** New `job_id` envelope.
- **Status Codes:** `202`, `401`, `404`, `422`, `503 QUEUE_BACKPRESSURE`.
- **DB Entities:** `tryon_jobs`.

### 7.4 `POST /api/v1/tryon/jobs/{job_id}/cancel`
- **Auth:** Bearer JWT (`user`, owner-scoped).
- **Purpose:** Cancel a `queued` job before worker execution starts.
- **Status Codes:** `200`, `401`, `404`, `409 JOB_ALREADY_TERMINAL`.
- **DB Entities:** `tryon_jobs`.

### 7.5 `GET /api/v1/tryon/results/{result_id}` & `GET /api/v1/tryon/results/{result_id}/export-url`
- **Auth:** Bearer JWT (`user`, owner-scoped).
- **Purpose:** Fetch preview signed URL (`/results/{id}`) or downloadable export asset (`Content-Disposition: attachment`, C2PA + context-appropriate labeling per `ADR-021` / `LQ-001` via `/export-url`).
- **Status Codes:** `200`, `401`, `404` (including expired `>7d` unsaved preview).
- **DB Entities:** `tryon_results`.

---

## 8. Saved Outfits & Side-by-Side Comparison (`FR-OUTFIT`, Phase 1 `outfitService`)

### 8.1 `GET /api/v1/outfits` & `POST /api/v1/outfits`
- **Auth:** Bearer JWT (`user`, owner-scoped).
- **Purpose:** List saved outfits or permanently save an unsaved `tryon_result` as a named Outfit. Saving atomically copies S3 object from `previews/unsaved/` → `saved/` (`ADR-014`) before committing `outfits` + `outfit_items` rows.
- **`POST` Request Body:**
```json
{
  "name": "Casual Weekend Crew",
  "tryon_result_id": "uuid",
  "notes": "Clean shoulder fit for daily wear"
}
```
- **Response (`201 Created`):** Saved outfit record with `saved_image_url`, `person_profile_id`, `garment_slots`, `customization_json`, `notes`, `created_at`.
- **Status Codes:** `200` (`GET`), `201` (`POST`), `401`, `404 RESULT_NOT_FOUND_OR_EXPIRED`, `422`.
- **DB Entities:** `outfits`, `outfit_items`, `tryon_results`, `garments`.

### 8.2 `GET /api/v1/outfits/{outfit_id}`, `PATCH /api/v1/outfits/{outfit_id}`, `DELETE /api/v1/outfits/{outfit_id}`
- **Auth:** Bearer JWT (`user`, owner-scoped).
- **Purpose:** View single saved outfit (used when reopening in Try-On workspace), rename or update `notes` (`PATCH { "name": "...", "notes": "..." }`), or delete saved outfit (`DELETE` → `202` queuing 72h permanent purge of `saved/` S3 object).
- **Status Codes:** `200` (`GET`/`PATCH`), `202` (`DELETE`), `401`, `404`, `422`.
- **DB Entities:** `outfits`, `outfit_items`, `deletion_requests`.

### 8.3 `GET /api/v1/outfits/compare?ids=uuid1,uuid2[,uuid3]`
- **Auth:** Bearer JWT (`user`, owner-scoped).
- **Purpose:** Hydrate 2–3 saved outfits side-by-side (`FR-OUTFIT-001`, matching Phase 1 `CompareOutfitsPage`), returning signed saved preview URLs, person metadata, garment items (`name`, `category`, `subcategory`, `color`, `color_hex`, `brand`, `price_inr`), and creation timestamps.
- **Validation Rules:** 1 to 3 unique valid UUIDs owned by user (allowing UI slot replacement when 1–3 selected).
- **Status Codes:** `200`, `401`, `404 ONE_OR_MORE_OUTFITS_NOT_FOUND`, `422 INVALID_COMPARE_COUNT`.
- **DB Entities:** `outfits`, `outfit_items`.

---

## 9. Account Deletion, SLA Status & Health Endpoints

### 9.1 `DELETE /api/v1/users/me` & `GET /api/v1/deletions/{deletion_id}`
- **Auth:** Bearer JWT (`user`).
- **Purpose:** Trigger full permanent account deletion (`FR-PRIV-002`, 72h SLA across S3 portraits, `repr/`, custom garments, unsaved previews, saved outfits, refresh tokens, and PII database rows) returning a non-PII `deletion_request_id` receipt (`202 Accepted`), or check status of a pending deletion (`GET` for profile/outfit deletions before account removal).
- **Response (`202 Accepted`):**
```json
{
  "deletion_request_id": "uuid",
  "target_type": "account",
  "status": "pending",
  "sla_deadline_at": "2026-12-31T11:35:00Z",
  "backup_disclosure": "Primary storage and database records purge within 72 hours; immutable encrypted database backups expire automatically on their rolling retention schedule."
}
```
- **Status Codes:** `200` (`GET`), `202` (`DELETE`), `401`, `404`.
- **DB Entities:** `users`, `refresh_tokens`, `deletion_requests`, `audit_logs`.

### 9.2 `GET /api/v1/healthz` & `GET /api/v1/readyz`
- **Auth:** Public (internal ALB / orchestrator probes; rate-limited externally).
- **Purpose:**
  - `/healthz`: Lightweight liveness check (`200 { "status": "ok" }`).
  - `/readyz`: Dependency readiness verifying PostgreSQL `SELECT 1` and Redis `PING` (`200` ready / `503` degraded). Exposes **zero** secrets or internal metrics publicly.

---

## 10. Phase 1 Frontend (`src/services/*`) → Backend `/api/v1/` Mapping

| Phase 1 Prototype Interface | Phase 2+ API Replacement |
| :--- | :--- |
| `ITryOnService.renderOutfit(request)` ([mockTryOnService.ts](file:///E:/dp/projects/fitcheck/src/services/mockTryOnService.ts)) | `POST /api/v1/tryon/jobs` → adaptive polling on `GET /api/v1/tryon/jobs/{job_id}` (or `POST /jobs/{id}/regenerate`). |
| `ITryOnService.simulateGarmentDetection(src, hint)` | `POST /api/v1/garments/import-url` + `POST /upload-url` → `/confirm-upload` → `/confirm-classification`. |
| `wardrobeService` ([wardrobeService.ts](file:///E:/dp/projects/fitcheck/src/services/wardrobeService.ts)) | `GET /api/v1/wardrobe`, `PUT /api/v1/wardrobe/{garment_id}`, `DELETE /api/v1/wardrobe/{garment_id}`. |
| `outfitService` ([outfitService.ts](file:///E:/dp/projects/fitcheck/src/services/outfitService.ts)) | `GET/POST /api/v1/outfits`, `PATCH/DELETE /api/v1/outfits/{id}`, `GET /api/v1/outfits/compare`. |
| `useAppStore` person/profile/settings slices ([useAppStore.ts](file:///E:/dp/projects/fitcheck/src/store/useAppStore.ts)) | `GET/POST /api/v1/profiles`, `GET/PATCH /api/v1/users/me`. |

---

## 11. `FUTURE COMMERCIAL FEATURES — DISABLED / DEFERRED`

No `/api/v1/billing`, `/subscriptions`, `/credits`, or `/quotas` endpoints exist in V1 (`ADR-012`). If authorized post-V1 (`PROJECT_ROADMAP.md` Phase 4), they will be introduced additively under separate route modules without breaking existing `/api/v1/` try-on contracts.
