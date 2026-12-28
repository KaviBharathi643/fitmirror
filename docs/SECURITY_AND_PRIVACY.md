# FitMirror — Security & Privacy Architecture Specification (`SECURITY_AND_PRIVACY.md`)

> **Status:** Stage B Technical Blueprint (Documentation Only — Implementation Not Started).
>
> **Verification & Classification Standard:** Every control in this document is explicitly tagged as **[Confirmed]**, **[Recommended — Pending Validation]**, **[Pending Empirical Benchmark]**, or **[Pending Legal / Licensing Verification]**. No unverified Indian regulatory interpretation, KMS performance characteristic, or third-party AI data-processing guarantee is presented as an established fact.
>
> **Policy Baseline:** Preserves FitMirror's unrestricted V1 policy (`ADR-003`, `ADR-012`, `ADR-013`): **no account cap**, **unlimited generations**, **no payment/credit/quota enforcement**, and **no budget-based shutdowns**, while enforcing full authentication, user isolation, upload sanitization, SSRF/abuse defense, private storage, zero-training guarantees, and 72-hour deletion workflows.

---

## 1. Security & Privacy Architecture Overview

FitMirror processes sensitive personal full-body and upper-body photographs alongside user-imported garment assets. The security boundary enforces defense-in-depth across five layers:

```mermaid
flowchart TB
    CLIENT["Web / Future Mobile Client"] -->|TLS 1.2+ / HTTPS Only| EDGE["Edge Proxy / Load Balancer<br/>Conservative IP Throttling + Request Size Caps"]
    EDGE -->|JWT Bearer Validation| API["FastAPI Control Plane (/api/v1/)<br/>Strict user_id Isolation + Audit"]
    API -->|Pre-Signed PUT (Direct Upload, Short TTL)| S3_STAGING["Private S3 Quarantine Prefix (uploads/staging/)"]
    API -->|Pre-Signed GET (5–15 min TTL, Cache-Control: private, no-store)| S3_PRIV["Private S3 Buckets (ap-south-1 Recommended)"]
    API -->|Enqueue JobDispatcher| REDIS["Redis / Valkey (TLS + Auth)"]
    REDIS --> WORKER["Sandboxed Sanitization & AI Workers<br/>Magic-Byte + Pixel Cap + EXIF Strip + NSFW Gate"]
    WORKER -->|Verified Ephemeral Inference Only| AI["TryOnProvider (Vertex AI Singapore / FASHN Self-Hosted)"]
    WORKER -->|Encrypted Metadata + Signed URLs| PG["PostgreSQL 16 (TLS + Private Subnet)"]
```

---

## 2. Authentication & Authorization (`ADR-003`, `FR-AUTH-001`–`006`)

### 2.1 Registration & Login Policy **[Confirmed]**
- **Open V1 Registration (`FR-AUTH-001`, `FR-AUTH-003`):** Email and password registration is open to all valid requests with **no maximum account cap**, **no OTP**, **no email verification**, **no OAuth**, and **no invite codes**.
- **Superseded Cap (`FR-AUTH-002`):** Prior 5-active-account limit (`REGISTRATION_CLOSED`) is permanently removed and must not be implemented.
- **18+ Eligibility Gate (`ADR-007`, `FR-AUTH-005`):** Registration requires explicit affirmative `is_adult_confirmed = true` boolean attestation recorded with timestamp and policy version in `consent_records`. Requests with `is_adult_confirmed != true` return `422 Unprocessable Entity`.

### 2.2 Password Hashing & Credential Security **[Recommended — Pending Validation]**
- **Algorithm:** `Argon2id` (via `argon2-cffi`, `MIT`) with OWASP-aligned baseline parameters (`time_cost=3`, `memory_cost=65536` KiB / 64 MiB, `parallelism=4`, `hash_len=32`, `salt_len=16`), tuned during load testing so login verification completes in ~150–300 ms on control-plane CPUs without starving the event loop (executed in FastAPI's bounded threadpool).
- **Password Policy:** Minimum 10 characters, maximum 128 characters (preventing bcrypt/Argon2 DoS), checked against common breached-password prefixes locally (optional HaveIBeenPwned k-anonymity API check or static top-10k deny list — zero raw password transmission).
- **Constant-Time Login & Enumeration Control:** Unknown emails still execute a dummy `Argon2id` verification so login timing remains uniform. Failed logins return generic `401 AUTH_INVALID_CREDENTIALS` rather than revealing whether an email exists.
- **Account Lockout Protection (Abuse Only):** Temporary per-(email, IP) exponential backoff after consecutive failed logins (e.g., 5 failures → progressive cooldown; **never** permanently locking accounts or restricting legitimate generation activity).

### 2.3 JWT Access & Refresh Token Lifecycle **[Confirmed Architecture Direction (`ADR-018`) / Recommended TTLs]**
- **Stateless Access Tokens (`JWT`) + Monotonic `token_version` & Durable Authoritative Revocation (Zero Stale-Positive Cache):**
  - Signed with asymmetric **EdDSA (`Ed25519`)** or **`RS256`** (`Recommended — Pending Validation`) so future microservices or edge validators can verify signatures using public JWKS keys without sharing symmetric secrets.
  - **Recommended TTL:** `15 minutes`.
  - **Minimum Claims:** `sub` (`user_id` UUID), `role` (`user` | `admin`), `ver` (monotonic `users.token_version` integer), `jti` (UUID), `iat` (RFC 7519 integer UTC epoch seconds), `exp`, `iss` (`fitmirror-api`), `aud` (`fitmirror-clients`). Never embed PII (`email`, profile photos) in unencrypted JWT payloads.
  - **Clock-Skew-Immune Ordering (`token_version` Sole Ordering Mechanism — `No auth_guard Cache`):**
    - Application container wall-clocks can drift relative to RDS `clock_timestamp()`. To eliminate same-second and cross-host clock-skew failures completely, FitMirror uses **PostgreSQL's monotonic `users.token_version` integer as the sole revocation-ordering mechanism** (`users.tokens_valid_after` is retained strictly as an informational/audit timestamp, **not** compared against app-generated `iat` during token validation).
    - Global revocation events (`logout all`, refresh-token replay, suspension, account deletion) atomically execute `UPDATE users SET token_version = token_version + 1, tokens_valid_after = clock_timestamp()`. Every protected API request validates `user.deleted_at IS NULL AND user.account_status = 'active' AND jwt.ver == user.token_version` authoritatively against PostgreSQL (`< 0.5 ms` indexed PK lookup)—with zero stale-positive Redis `auth_guard` caching and zero clock-skew sensitivity.
  - **Durable Single-Session Revocation (`PostgreSQL revoked_access_tokens` + Redis Fast-Reject, Fail-Closed):**
    - Redis volatile/restart/failover loss **must never** silently re-authorize a single-session logged-out JWT. FitMirror stores single-session JWT revocations durably in **`revoked_access_tokens`** (`jti UUID PK, user_id, expires_at`) inside PostgreSQL and mirrors `SETEX revoked_jti:{jti}` (`TTL = remaining <= 15m`) to durable Redis (`AOF appendonly yes, everysec`) as an optional fast-reject cache:
      1. **Normal Single-Device Logout (`all_sessions = false`):** Inside one ACID PostgreSQL transaction, sets `revoked_at = NOW()` on that session's `refresh_token` AND inserts `jti` into `revoked_access_tokens` (`expires_at = jwt.exp`). Mirrors `SETEX revoked_jti:{jti}` to Redis (failing/retrying cleanly if Redis is unreachable without relying solely on Redis durability).
      2. **Protected Request Verification (Authoritative Single DB Query + Fail-Closed Outages):** After Ed25519 signature & `exp` validation, middleware checks Redis `EXISTS revoked_jti:{jti}` (if `1`, immediate `401 AUTH_TOKEN_REVOKED`; if Redis errors/times out, **fail closed `503 SERVICE_UNAVAILABLE`**). When Redis returns `0`, middleware executes one authoritative PostgreSQL PK query checking `users (account_status = 'active', deleted_at IS NULL, token_version == jwt.ver)` **AND** `NOT EXISTS (SELECT 1 FROM revoked_access_tokens WHERE jti = :jti AND expires_at > NOW())`. Even if Redis restarts or loses volatile memory after failover, PostgreSQL `revoked_access_tokens` guarantees the logged-out `jti` is still rejected (`401`). If PostgreSQL is unavailable, all protected endpoints **fail closed (`503 SERVICE_UNAVAILABLE`)**.
      3. **Logout All Sessions (`all_sessions = true`), Refresh-Token Replay, Suspension, and Account Deletion:** Atomically increment `users.token_version = token_version + 1` and mark `revoked_at = NOW()` across user `refresh_tokens`, immediately revoking all devices via PostgreSQL with zero dependence on Redis keys.
  - **Opaque Rotating Refresh Tokens (`refresh_tokens` Table — Option B Without Self-FK + `issued_token_version`):**
    - Cryptographically random 256-bit secret generated via `secrets.token_urlsafe(32)`, stored **only as a SHA-256 hash** (`token_hash`) in PostgreSQL `refresh_tokens` with `(id, user_id, token_family_id, token_hash, issued_token_version, expires_at, used_at, revoked_at, created_at)`.
    - **Recommended TTL:** `30 days`.
    - **Login vs. Logout-All Race Prevention (`FOR SHARE` + `issued_token_version`):** During `/register`, `/login`, and `/refresh`, the transaction acquires `SELECT id, account_status, deleted_at, token_version FROM users WHERE id = :uid FOR SHARE` before inserting `refresh_tokens (..., issued_token_version = user.token_version)`. Under PostgreSQL MVCC, `logout-all` (`UPDATE users ...` + `UPDATE refresh_tokens ...`) acquires an exclusive row lock on `users`, serializing cleanly with `login`; even if an older transaction commits first, any refresh token minted at an earlier `token_version` carries `issued_token_version < user.token_version` and is rejected on `/refresh` (`401 AUTH_TOKEN_REVOKED`). Single-session `logout (all_sessions=false)` does **not** increment `users.token_version`, preserving multi-device sessions cleanly.
    - **Atomic Rotation & Replay Detection:** `POST /api/v1/auth/refresh` locks the token row (`SELECT ... FROM refresh_tokens WHERE token_hash = :hash FOR UPDATE`) and `users` (`FOR SHARE`):
      1. Missing row or `expires_at <= NOW()` → `401 AUTH_TOKEN_INVALID_OR_EXPIRED`.
      2. `used_at IS NOT NULL OR revoked_at IS NOT NULL` → **Replay detected!** Atomically sets `revoked_at = COALESCE(revoked_at, NOW())` across all rows sharing `token_family_id`, increments `users.token_version = token_version + 1` (`tokens_valid_after = clock_timestamp()`), logs `auth.token.reuse_revoked` to `audit_logs`, and returns `401 AUTH_TOKEN_REUSE_DETECTED`.
      3. `rt.issued_token_version != user.token_version` or `user.account_status != 'active'` or `user.deleted_at IS NOT NULL` → revokes row and returns `401 AUTH_TOKEN_REVOKED` / `403 ACCOUNT_SUSPENDED`.
      4. Active valid token → marks `used_at = NOW()`, inserts fresh `refresh_tokens` sharing `token_family_id` and `issued_token_version = user.token_version`, and mints JWT with `ver = user.token_version`.
    - **Concurrent Refresh Requests:** Frontend/mobile API clients MUST use an in-memory **single-flight refresh lock**; duplicate server arrivals serialize under `FOR UPDATE`, where the second sees `used_at IS NOT NULL` and revokes the family (`401`).
    - **Transport:** Web client stores access token in memory + refresh token in `HttpOnly; Secure; SameSite=Lax` cookie **or** explicit JSON bearer/refresh pair for native iOS/Android clients (`ADR-018`); CSRF `Origin`/double-submit checks protect cookie flows.
  - **Required Verification Test Scenarios (`M1.1`):**
    1. *Single-session logout:* Session A logs out (`all_sessions=false`) → `revoked_access_tokens` + `revoked_at` reject Session A immediately (`401`), while Session B stays active.
    2. *Logout all + Same-second + App-container clock skew:* Simulate API container clock `-2000 ms` behind RDS, run `logout-all` → immediate `login` within `<10 ms`; old JWT (`ver=1`) fails (`401`), new JWT (`ver=2`) succeeds immediately without false `iat` rejection.
    3. *Concurrent `login` racing `logout-all`:* Parallel `login` and `logout-all` coroutines serialize via `users` row lock + `issued_token_version`, guaranteeing zero unrevoked orphan `refresh_tokens` survive `logout-all` (while `all_sessions=false` leaves other devices untouched).
    4. *Redis data loss / flush + failover:* Flush/restart Redis (`FLUSHALL`) after `logout (all_sessions=false)` → subsequent protected request still sees `is_jti_revoked = TRUE` in PostgreSQL `revoked_access_tokens` and rejects (`401`), never silently re-authorizing a logged-out JWT.
    5. *PostgreSQL or Redis outage fail-closed:* Stopping Redis or PostgreSQL causes protected endpoints to return `503 SERVICE_UNAVAILABLE` rather than failing open on JWT signatures.
    6. *Account suspension, deletion & refresh-token replay:* Suspension/deletion/replay immediately invalidate active JWTs (`ver` bump / status check) and refresh families (`401`/`403`).

### 2.4 Role-Based Access Control (RBAC) & User-Level Isolation **[Confirmed]**
- **Roles (`PROJECT_MASTER_SPEC.md §3`):**
  - `user` (**Registered User (V1)**): Can manage only resources owned by `current_user.id`. Can run unlimited try-ons, regenerations, concurrent jobs, saves, and comparisons.
  - `admin` (**System Admin / Operator**): Can access infrastructure metrics, queue telemetry, spend alerts, moderation escalation hashes, and non-PII deletion audit logs. **Cannot** browse or issue signed URLs for arbitrary users' private personal portraits or try-on outputs (`FR-PRIV-002` / `ADR-016` principle of least privilege — diagnostic image access is blocked unless explicitly escalated for legal/safety takedown under dual-logged audit).
- **Mandatory Ownership Enforcement (`FR-AUTH-006`):** Every repository method and query taking a resource ID (`profile_id`, `garment_id`, `job_id`, `result_id`, `outfit_id`, `deletion_id`) MUST include `WHERE id = :resource_id AND user_id = :current_user_id AND deleted_at IS NULL`. Never trust client-supplied `user_id` fields in request bodies. Returning `404 NOT_FOUND` (rather than `403`) on missing-or-unowned resource UUIDs prevents cross-tenant resource enumeration.

---

## 3. Secure Image Upload & Moderation Pipeline (`ADR-007`, `ADR-016`, `TQ-006`, `TQ-007`)

No user-uploaded file may ever reach AI inference workers, database preview URLs, or other users' browsers without passing through a **quarantine-then-sanitize** workflow.

### 3.1 Direct-to-S3 Quarantine Upload Flow **[Recommended — Unverified Implementation PoC Required (`M1.3`)]**
Client-declared `content_type` or `byte_size` values are **never trusted** on their own. FitMirror enforces object size, ownership, and file integrity across four mandatory checkpoints:
1. **Ticket Binding & Signed `PUT` *(PoC Required in `M1.3`)*:** Client calls `POST /api/v1/profiles/{id}/photo/upload-url` (or `/garments/upload-url`) declaring preliminary `content_type` (`image/jpeg`, `image/png`, `image/webp`), `byte_size` (`1,024 .. 15,728,640` bytes / `15 MB` max), and optional `sha256_base64`. API records `pending_upload_id = upload_id` (plus `pending_upload_sha256` if `sha256_base64` was provided, and 5-min ticket expiry) on the owning `person_profile`/`garment` row and mints a **5-minute single-object pre-signed S3 `PUT`** whose SigV4 signature **cryptographically binds**:
   - Exact staging key: `staging/{user_id}/{upload_id}`
   - Exact `Content-Type` (`image/jpeg` | `image/png` | `image/webp`)
   - Exact **`Content-Length`** (`byte_size`) inside signed headers, plus `x-amz-checksum-sha256` (when `sha256_base64` is supplied, so S3 itself rejects mismatched bytes at `PUT` time) & required `x-amz-server-side-encryption`.
   - **Important Implementation PoC Requirement (Not Yet Tested):** Because no live AWS S3 bucket or credentials exist in Phase 2, `boto3` (`generate_presigned_url('put_object', ...)`) behavior—specifically ensuring `botocore` signs both `content-length` and `content-type` into `X-Amz-SignedHeaders`, that browser `fetch()` CORS preflight + `PUT` succeeds without `Content-Length` signature mismatches across target browsers (since `Content-Length` is a browser-managed header), and that S3 rejects mismatched sizes—**must be verified in an `M1.3` proof-of-concept before locking upload code**. If browser/proxy CORS behavior interferes with signed `Content-Length` on `PUT`, FitMirror must switch immediately to **`S3 Presigned POST` (`generate_presigned_post` with `["content-length-range", 1024, 15728640]`)**, which enforces byte ranges natively on S3 forms.
2. **Direct Binary Transfer:** Client uploads bytes directly to S3 staging (avoiding buffering multi-megabyte binary payloads through FastAPI workers).
3. **Mandatory Server-Side `S3 HeadObject` Verification (`/confirm`):** Before enqueueing any Taskiq worker, `POST .../confirm` synchronously verifies:
   - `upload_id` matches the caller-owned resource's unexpired `pending_upload_id` (preventing cross-user or stale upload replay),
   - `S3 HeadObject` succeeds on `staging/{user_id}/{upload_id}`,
   - Actual **`HeadObject.ContentLength`** falls strictly within `1,024 .. 15,728,640` bytes (`<= 15 MB`),
   - Actual `HeadObject.ContentType` and `HeadObject.ChecksumSHA256` (matched against persisted `pending_upload_sha256` whenever provided; returning `409 UPLOAD_CHECKSUM_MISMATCH` on discrepancy) match, clearing `pending_upload_id` and `pending_upload_sha256` atomically before dispatching `Taskiq`.
4. **Sandboxed Worker Verification:** The isolated validation container enforces a bounded read (`<= 15 MB`), ignores HTTP MIME headers, checks binary magic bytes, and full-decodes/re-encodes pixels (`§3.2`).

### 3.2 Binary Sanitization Controls **[Confirmed Direction / Deterministic Implementation]**
Inside an unprivileged container (no host filesystem access, strict memory/CPU cgroups, non-root UID):
1. **Magic-Byte Inspection:** Read header bytes and verify authentic `JPEG` (`FF D8 FF`), `PNG` (`89 50 4E 47`), or `WebP` (`RIFF....WEBP`) signatures—ignoring user-supplied filename extensions and untrusted MIME strings.
2. **Decompression-Bomb & Dimension Guard:** Set `Pillow.Image.MAX_IMAGE_PIXELS` (e.g., `25_000_000` pixels / ~25 MP cap) **[Recommended Security Safeguard — DoS Protection]** before calling `.verify()` and full decode. Reject images with short edge `< 512 px` (`TQ-006` calibration).
3. **Full Decode & Clean Re-Encode:** Decode raw raster pixels and re-encode cleanly into `WebP` or `JPEG` inside memory, unconditionally stripping **100% of EXIF, GPS coordinates, XMP, IPTC, ICC profiles (normalized to sRGB), embedded thumbnails, and polyglot trailing bytes**. Normalize orientation via EXIF Orientation tag *prior* to stripping so upright orientation is preserved.
4. **Compute Content Hash:** Record `SHA-256` of the canonical sanitized object for duplicate/malware integrity checks. Delete `staging/` object immediately (`finally:` cleanup block + S3 24-hour lifecycle fallback).

### 3.3 Person Photo & Garment Validation Gates (`AI_ENGINE_SPEC.md §2, §4`)
- **Person Photo Gates (`FR-PROF-003`, `Pending Gate Calibration TQ-006`):**
  - OpenCV blur/clipping check, `OpenCV YuNet` (`MIT`) + `MediaPipe Face Mesh` (`Apache-2.0`) confirming `face_count == 1` and front-facing pose, `MediaPipe Pose` / `DWPose ONNX` (`Apache-2.0`) rejecting crossed arms/sitting/chest-occluding mirror selfies.
  - Self-portrait & framing validation (`upper_body` vs `full_body`).
- **Safety & NSFW Screening (`FR-PRIV-004`, `Pending Benchmark TQ-004 / TQ-014`):**
  - Run `Apache-2.0` classifier (`Marqo/nsfw-image-detection-384` or `Falconsai/nsfw_image_detection`; explicitly excluding `NudeNet` due to `AGPL-3.0` copyleft).
  - Run **both** pre-inference (person & garment uploads) and post-inference (generated output before persisting to user-accessible prefixes).
  - Suspected underage/minor uploads trigger immediate quarantine purge + generic policy rejection (`422 MODERATION_REJECTED_AGE_OR_SAFETY`) without storing the rejected photo.

---

## 4. Private Storage, Signed URLs & Network Protection

### 4.1 Private Object Storage & Access Control (`ADR-016`, `ADR-020`)
- **Recommended Storage Architecture `[Recommended — Pending Validation]`:** Private AWS S3 buckets in **`ap-south-1` (Mumbai)** with `BlockPublicAcls=true`, `IgnorePublicAcls=true`, `BlockPublicPolicy=true`, `RestrictPublicBuckets=true`, and bucket policy enforcing `aws:SecureTransport = true` (TLS-only) and explicit KMS SSE requirements.
- **S3 Key Topology (Tenant-Isolated Prefixes):**
  - `staging/{user_id}/{upload_id}` — Unvalidated upload quarantine (**24h auto-expire lifecycle rule** + worker immediate delete).
  - `profiles/{user_id}/{profile_id}/original.webp` — Sanitized EXIF-free original photo.
  - `profiles/{user_id}/{profile_id}/repr/{version}/...` — Canonical resized image, DWPose JSON, BiRefNet masks.
  - `garments/{user_id}/{garment_id}/clean.webp` — Sanitized extracted garment image + segmentation mask.
  - `previews/unsaved/{user_id}/{job_id}.webp` — Generated try-on outputs (**7-day S3 lifecycle auto-expiration** aligned with `expires_at`).
  - `saved/{user_id}/{outfit_id}/{asset_id}.webp` — Physically copied (`CopyObject`) from `previews/unsaved/` when user clicks **Save Outfit** (prevents accidental 7-day deletion of saved outfits per `ADR-014`).
- **Short-Lived Signed URLs & Honest Exposure Window `[Confirmed Policy / Recommended 5–15 min TTL]`:**
  - Never expose permanent or static public URLs. API endpoints enforce strict `user_id == current_user.id AND deleted_at IS NULL` authorization before minting **every** pre-signed S3 `GET` URL (`ResponseCacheControl: "private, no-store, max-age=0"`, `X-Content-Type-Options: nosniff`).
  - **Tiered Recommended TTLs:** `5 minutes` for high-sensitivity personal portrait originals & `person_representations`; `10–15 minutes` (configurable) for generated try-on previews and saved outfits.
  - **Revocation Reality (No Claim of Instant S3 URL Invalidation):** Setting `deleted_at = NOW()` at `T=0` immediately stops the API from minting **any new** signed URLs. However, an **already-issued** AWS SigV4 pre-signed S3 URL remains cryptographically usable directly against S3 until the **earlier** of: (1) its short expiration (`<= 5–15 min`), OR (2) the async deletion worker completing physical `S3 DeleteObject` (typically seconds–minutes after `T=0`, strictly `<= 72h` SLA). Database soft-deletion alone does not instantly invalidate previously distributed pre-signed S3 URLs.
  - **V1 Proxy Trade-Off:** Proxying raw image streams through FastAPI/EC2 would double egress latency and memory overhead on mobile galleries, so V1 keeps direct S3 pre-signed `GET` with minimal `5–15 min` TTLs plus immediate async `DeleteObject` dispatch. If post-testing legal review (`LQ-002`) mandates zero post-deletion TTL window for portrait originals, an authenticated streaming API proxy (`/profiles/{id}/photo/stream`) or CloudFront signed-cookie key rotation can be enabled selectively for portrait originals without touching S3 bucket privacy.

### 4.2 Conservative IP-Based Rate Limiting & API Abuse Protection (`PQ-006`, `ADR-003`)
- **Confirmed Policy:** Abuse protection uses conservative Redis sliding-window rate limits to stop automated signup/upload/job flooding **without** penalizing legitimate users behind Indian CG-NAT/shared carrier IPs and **without** imposing daily/monthly/total generation quotas.
- **Recommended Baseline Controls `[Recommended — Calibrated via Testing]`:**
  - `POST /api/v1/auth/register`: Conservative per-IP sliding window + burst limit (e.g., configurable `10 req / 15 min` per `/24` or `/32` IP heuristic tuned so office/campus NATs aren't blocked) returning `429 RATE_LIMIT_EXCEEDED` with `Retry-After` header.
  - `POST /api/v1/auth/login`: Per-(IP + email) brute-force throttling.
  - `POST /api/v1/tryon/jobs` & Upload URLs: **Queue backpressure (`NFR-AVAIL-001`)** only when global worker queue depth/age exceeds capacity thresholds configured from Phase 3 capacity testing—never user-level daily/total caps.
  - Edge WAF / reverse proxy enforces max JSON body (`256 KB`), strict CORS allowlist (FitMirror frontend origins only), and security headers (`Strict-Transport-Security`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Content-Security-Policy`).

### 4.3 SSRF Prevention for Product URL Imports (`ADR-005`) **[Confirmed Safeguard]**
Users can paste URLs from Amazon.in, Flipkart, Myntra, or other stores (`FR-GARM-001`). Whenever FitMirror's backend inspects URL metadata (or performs any optional non-scraping OpenGraph metadata lookup):
1. **Strict Scheme & Host Rules:** Allow `https://` only; disallow userinfo (`user:pass@`), non-443 ports, raw IP literals (`127.0.0.1`, `169.254.169.254`, `[::1]`), `.local`, `.internal`.
2. **DNS Resolution & IP-Pinning Before Socket Connect:** Resolve hostname explicitly inside an egress-isolated worker/HTTP client, verify **all** returned A/AAAA IPs are globally routable public unicast addresses (explicitly rejecting RFC 1918, RFC 6598 CG-NAT, link-local IMDS `169.254.169.254`, loopback, multicast), and **connect directly to the validated IP** with `Host` header + TLS SNI verification while **disabling HTTP auto-redirects** (or re-validating every redirect hop `<= 3` hops) to defeat DNS rebinding.
3. **Egress Firewall & Fallback:** Enforce strict timeouts (`<= 3 s` connect, `<= 5 s` read, max response `1 MB`), block access from URL-parser workers to VPC metadata endpoints (`IMDSv2` required with hop limit = 1 on EC2/ECS), and fall back seamlessly to user manual image upload on any block (`403`/CAPTCHA/timeout).

---

## 5. Secrets Management, Encryption & Strict No-Training Policy

### 5.1 Secrets & Transport Encryption **[Recommended — Pending Validation]**
- Zero secrets in Git, `.env` images, frontend bundles, or logs. Store DB credentials, JWT Ed25519 private keys, Vertex AI service-account credentials, and Redis passwords in **AWS Secrets Manager / SSM Parameter Store (`ap-south-1`)** with IAM task-role least privilege and automatic key rotation support.
- Enforce TLS 1.2+ (prefer TLS 1.3) between client → ALB/edge → FastAPI → PostgreSQL RDS (`sslmode=verify-full`) → ElastiCache/Valkey → S3.

### 5.2 Encryption at Rest & Per-Profile KMS Evaluation (`ADR-014`, `TQ-013`)
- **Primary Encryption:** RDS PostgreSQL encrypted with AWS KMS CMK; Redis encrypted at rest; S3 buckets encrypted with SSE-KMS (`ap-south-1`).
- **Per-Profile KMS DEK Envelope Encryption `[Proposed — Pending TQ-013 Spike]`:** Evaluate issuing one KMS-wrapped Data Encryption Key (DEK) per `person_profile` (encrypting profile portrait S3 objects + sensitive portrait metadata fields) so revoking/scheduling deletion of that DEK crypto-shreds historical backups. `TQ-013` must validate AWS KMS API request quotas, IAM key-policy scalability (using encryption context `profile_id` with a single CMK or scoped KMS aliases rather than exhausting AWS per-account CMK limits), and latency overhead.

### 5.3 Strict No-Training Policy & Cross-Border Disclosure (`ADR-015`, `ADR-020`) **[Confirmed]**
- **Zero-Training Guarantee:** Uploaded personal photos, derived `person_representations`, garment assets, and generated try-on images are **never** used to train, fine-tune, evaluate externally, or improve third-party/internal models.
- **Third-Party Inference Isolation (`TQ-009A` Gate):** Before routing real user photos to Google Vertex AI `virtual-try-on-001` (`asia-southeast1` Singapore), FitMirror must verify GCP Cloud Data Processing Addendum (CDPA) zero-training and zero-retention project configuration (disabling GCP prompt/prediction data logging). Free/consumer AI demos are strictly prohibited.
- **Cross-Border Transparency (`ADR-020`, `LQ-002`):** Consent UI explicitly separates persistent storage location (`AWS Mumbai, ap-south-1`) from ephemeral inference location (`GCP Singapore, asia-southeast1` during Vertex AI testing).

---

## 6. Data Retention & 72-Hour Deletion Architecture (`ADR-014`, `FR-PRIV-001`, `FR-PRIV-002`)

### 6.1 Retention Schedule **[Confirmed Policy]**
| Asset / Data Category | Retention Period | Storage Location | Cleanup Trigger |
| :--- | :--- | :--- | :--- |
| Staging upload buffers (`staging/`) | Immediate delete after sanitization (max 24h fallback) | S3 Staging Prefix | Worker `finally` + S3 Lifecycle Rule |
| Temporary AI worker scratch files/tensors | Immediate upon job completion/failure | Worker ephemeral `/tmp` RAMDisk/disk | Worker `finally` + short container TTL |
| Original user photos & `person_representations` | Until user deletes profile or account | S3 `profiles/` + PostgreSQL | User deletion workflow (<= 72h purge) |
| Saved wardrobe garments & saved outfits | Until user deletes item, outfit, or account | S3 `garments/`, `saved/` + PG | User deletion workflow (<= 72h purge) |
| Unsaved generated try-on previews | **7 days** from creation | S3 `previews/unsaved/` + `tryon_results` | S3 7-day Lifecycle Rule + scheduled DB expiry sweep |
| Deletion verification audit tombstones | Minimum necessary non-PII record (`LQ-002` check) | PostgreSQL `deletion_requests` / `audit_logs` | Retained per verified legal/security retention duty |

### 6.2 Five-Layer 72-Hour Permanent Deletion SLA (`ADR-014`)
When a user triggers `DELETE /api/v1/profiles/{id}`, `DELETE /api/v1/outfits/{id}`, or `DELETE /api/v1/users/me`:
1. **T = 0 (Synchronous API Transaction):**
   - Set `deleted_at = NOW()` on target entity (and child records) inside PostgreSQL and insert a row into `deletion_requests` (`status = 'pending'`, `sla_deadline_at = NOW() + INTERVAL '72 hours'`).
   - If account deletion: revoke all `refresh_tokens`, set `users.account_status = 'pending_deletion'`, and atomically bump `users.token_version = token_version + 1, tokens_valid_after = clock_timestamp()` in PostgreSQL so existing access tokens fail immediately against the authoritative DB auth guard (zero Redis cache invalidation race per `§2.3`).
   - All APIs immediately reject requests referencing deleted resources (`404`) and stop minting **new** signed URLs; immediately dispatch high-priority `Taskiq` S3 purge (recognizing any already-minted S3 URL remains bounded by its `5–15 min` TTL or S3 deletion completion per `§4.1`).
2. **T < 1–72 Hours (Async Reconciliation Worker via `Taskiq` + Hourly Safety Sweep):**
   - **Layer 1 (Primary S3):** Batch `DeleteObjects` all S3 keys under originals, `repr/`, unsaved previews, saved outfit copies, and user-uploaded custom garments.
   - **Layer 2 (S3 Versioning & Multipart):** Portrait/preview buckets disable S3 versioning (or apply a mandatory `1-day` noncurrent-version + incomplete-multipart expiration rule) so stale bytes cannot hide as noncurrent versions.
   - **Layer 3 (Primary PostgreSQL):** Cascading `DELETE` removes PII rows (`person_profiles`, `person_representations`, `garments`, `tryon_jobs`, `tryon_results`, `outfits`, `users`, `user_identities`, `refresh_tokens`) after verifying S3 `DeleteObjects` returned empty errors, marking `deletion_requests.status = 'completed'` and `completed_at = NOW()`.
   - **Layer 4 (RDS PITR Backups & Snapshots — Honest Disclosure):** Raw image bytes and tensors are **never** stored in PostgreSQL. Because PostgreSQL WAL/PITR snapshots are immutable until expiry, FitMirror explicitly discloses the configured RDS backup retention window (e.g., 7 days) in its Privacy Policy rather than claiming instantaneous physical snapshot scrubbing.
   - **Layer 5 (KMS Crypto-Shredding — `Pending TQ-013`):** If per-profile DEK/envelope encryption passes `TQ-013`, destroy or zeroize stored encrypted DEK material (`person_profiles` key envelope / KMS key deletion schedule) within the 72h purge so residual backup ciphertext cannot be decrypted.
   - **SLA Breach Alerting:** Monitor `deletion_requests WHERE status != 'completed' AND sla_deadline_at < NOW() + INTERVAL '12 hours'`, paging operators before the 72-hour mark.

---

## 7. Logging, Audit Trails, Threat Model & Incident Response

### 7.1 Security Logging & Privacy-Preserving Audit Trails **[Confirmed Direction / Legal Check `LQ-002`]**
- **Structured JSON Logs (`audit_logs` + Central Log Sink):** Capture `event_type`, `actor_user_hash` (salted/pseudonymized after account deletion), `target_resource_type`, `target_resource_id`, `outcome`, `ip_prefix` (masked `/24` after short security window if advised by counsel), `correlation_id`, `timestamp`.
- **Forbidden in Logs:** Raw passwords, JWTs, refresh tokens, pre-signed S3 query signatures, full base64/binary images, raw `person_repr` keypoints/landmarks.
- **Retention Check (`LQ-002`):** Preliminary `/swarm` research noted India DPDP Rules 2025 Rule 6(1)(e) potentially requires minimum 1-year retention of certain access/processing logs; legal counsel must confirm how pseudonymous `audit_logs` harmonize with 72h user erasure.

### 7.2 Threat Model & Mitigations
| Threat Scenario | Attack Vector | Mitigation Controls |
| :--- | :--- | :--- |
| **IDOR / Cross-User Photo Theft** | Attacker modifies `profile_id` or `result_id` UUID on `GET` endpoints. | Strict `WHERE user_id = current_user.id` query scoping (`FR-AUTH-006`), opaque UUIDv4/v7 IDs, `404` uniform response. |
| **Signed URL Leakage / Hotlinking** | Shared browser history or already-minted S3 URL accessed after delete. | `5 min` (portraits) / `15 min` (previews) TTL, `Cache-Control: private, no-store`, TLS-only, `deleted_at` blocks new mints + immediate async S3 `DeleteObject` shrinks residual window (`§4.1`). |
| **Polyglot / Malicious Image / Zip Bomb** | Crafted 100 MP PNG or JPEG+PHP/script payload crashes worker or exploits parser. | Pre-signed S3 `PUT` exact `Content-Length` / `POST` size bound (`PoC pending M1.3`) + `S3 HeadObject` check, sandboxed container, magic-byte verify, `MAX_IMAGE_PIXELS` bomb guard, full pixel decode + clean re-encode stripping metadata. |
| **SSRF via E-Commerce URL Import** | User submits `http://169.254.169.254/latest/meta-data` or internal VPC IP to `/garments/import-url`. | `https`-only, DNS resolution check rejecting private/link-local/loopback ranges, IP-pinned connect, no auto-redirects, `IMDSv2` required on instances (`ADR-005`). |
| **NCII / Deepfake / Minor Abuse** | User uploads non-consensual explicit photo or minor portrait (`<18`). | 18+ attestation (`ADR-007`), self-portrait testing policy, pre- & post-generation NSFW detection (`Apache-2.0`), instant staging purge + account suspension hooks (`ADR-016`). |
| **Signup Bot / Resource Exhaustion Flood** | Script registers thousands of accounts or floods try-on endpoint. | Conservative IP sliding-window rate limiter on `/auth/register` (`PQ-006`), queue backpressure based on empirical capacity (`NFR-AVAIL-001`), administrative spend alerts (`ADR-013`). |
| **Refresh Token Theft / Replay** | Intercepted refresh token reused after legitimate client rotated it. | Stored as `SHA-256` hash only; reuse detection revokes whole `token_family_id` immediately (`§2.3`). |

### 7.3 Incident Response & Recovery **[Recommended — Pending Validation]**
1. **Detection & Containment:** CloudWatch/Prometheus alerts on abnormal `401/403` bursts, moderation block spikes, sudden KMS/S3 read anomalies, or SLA-approaching deletions; immediately revoke compromised refresh families or rotate affected secrets/IAM keys.
2. **Evidence & Eradication:** Preserve immutable audit log snapshot; quarantine compromised worker task/image; verify CVE patch or WAF rule.
3. **Notification (`LQ-002`):** Evaluate India CERT-In (6-hour incident reporting) and DPDP Board / user breach notification timelines with external counsel prior to public launch.

---

## 8. Unresolved Legal & Compliance Verification Checklist (`OPEN_QUESTIONS.md`)

1. **`LQ-001` — IT Amendment Rules, 2026 (`G.S.R. 120(E)`):** External counsel must verify whether authenticated private in-app try-on previews require visible SGI labels vs. metadata-only C2PA/IPTC (`ADR-021`) plus export/download labeling, and confirm Grievance Officer / takedown SLAs (2h/3h rules).
2. **`LQ-002` — DPDP Act 2023 & DPDP Rules 2025 (`G.S.R. 846(E)`):** Verify commencement dates, exact standalone Rule 5 consent notice copy covering AWS Mumbai storage + Singapore Vertex AI inference, 1-year Rule 6(1)(e) log retention vs. 72h purge, and 18+ self-attestation sufficiency.
3. **`LQ-003` — Third-Party Portrait Governance:** Legal checklist required post-V1 before ever lifting the self-portrait-only restriction.
4. **`LQ-004` — URL Import Boundaries:** Legal confirmation on Amazon.in/Flipkart/Myntra user-supplied reference links vs. future direct partner agreements.
5. **`TQ-004` & `TQ-009A`:** Transitive AI license SBOM audit (`fashn-human-parser` blocked) and verified Vertex AI CDPA zero-training/no-retention confirmation prior to real-photo testing.
6. **`TQ-013` & `TQ-015`:** KMS per-profile DEK crypto-shredding spike + post-compression `c2pa-python` manifest verification.
