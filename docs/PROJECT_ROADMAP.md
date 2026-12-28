# FitMirror — Implementation & Quality Roadmap (`PROJECT_ROADMAP.md`)

> **Status:** Stage B Technical Blueprint (Documentation Only — Implementation Not Started).
>
> **Scheduling Rule:** This roadmap uses strictly **dependency-based milestones** (no fabricated calendar delivery dates). Progression from implementation → quality validation → feature expansion → future commercialization enforces FitMirror's core product rule: **build a genuinely accurate, reliable, unrestricted V1 application first (`ADR-001`, `ADR-012`)**.

---

## Dependency Overview

```mermaid
flowchart LR
    G0["Phase 2 Docs Approved<br/>+ Legal/License Gates Started"] --> P1["IMPLEMENTATION PHASE 1<br/>Build Working Product<br/>(M1.1 -> M1.7)"]
    P1 --> P2["IMPLEMENTATION PHASE 2<br/>AI Accuracy, Benchmarks & Tuning<br/>(M2.1 -> M2.4)"]
    P2 --> P3["IMPLEMENTATION PHASE 3<br/>Additional Post-V1 Features<br/>(M3.1 -> M3.6)"]
    P2 --> P4["IMPLEMENTATION PHASE 4<br/>FUTURE COMMERCIAL FEATURES<br/>DISABLED / DEFERRED (M4.1)"]
```

---

## Pre-Implementation Entry Gate (`M0` — Governance & Legal Prerequisites)

| Gate ID | Prerequisite Item (`OPEN_QUESTIONS.md`) | Blocking Scope |
| :--- | :--- | :--- |
| **`M0-A`** | Owner approval of all 10 Phase 2 specification documents (`Stage A` + `Stage B`). | Before `M1.1` backend coding starts |
| **`M0-B`** | Verify GCP Vertex AI CDPA zero-training/no-retention terms (`TQ-009A`) & run SBOM license check (`TQ-004`). | Before routing real portraits to Vertex AI / packaging models |
| **`M0-C`** | External Indian counsel sign-off on DPDP Act 2023 / Rules 2025 Consent Notice (`LQ-002`) & IT Rules 2026 SGI scope (`LQ-001`). | Advisory before multi-user external testing; mandatory before public launch |
| **`M0-D`** | AWS `ap-south-1` live rate + KMS per-profile DEK spike (`TQ-010`, `TQ-013`). | Before staging/testing cloud provisioning |

---

## IMPLEMENTATION PHASE 1 — BUILD A WORKING PRODUCT

Build and integrate the complete, unrestricted V1 application (supporting unlimited accounts, unlimited generations, multiple profiles per account, full error recovery, and real AI inference behind `TryOnProvider`).

### `M1.1` — Backend Foundation, Database & Open Auth
- **Dependencies:** `M0-A`
- **Deliverables:**
  - Modular FastAPI monolith (`/api/v1/`) with Pydantic error envelopes, `healthz`/`readyz`, structured logging, and config management.
  - PostgreSQL 16 + async SQLAlchemy 2.0 + initial Alembic migrations covering all 18 core schema tables (`users`, `user_identities`, `refresh_tokens`, `revoked_access_tokens`, `user_preferences`, `person_profiles`, `person_representations`, `garments`, `garment_assets`, `wardrobe_items`, `tryon_jobs`, `tryon_results`, `generation_cache`, `outfits`, `outfit_items`, `consent_records`, `deletion_requests`, `audit_logs`, plus seeded built-in sample models & representations and 31 system catalog garments).
  - Argon2id auth, Ed25519 JWT access + Option B rotating refresh tokens (`token_family_id`, `issued_token_version`, `used_at`, `revoked_at`) with `FOR SHARE`/`FOR UPDATE` locking, sole monotonic PostgreSQL `users.token_version` ordering + durable `revoked_access_tokens` & AOF Redis `revoked_jti` fast-reject (no stale-positive `auth_guard` cache, fail-closed `503`), 18+ attestation, conservative IP registration rate limit (`PQ-006`), strict `user_id` data isolation & complete DB composite FKs / cross-tenant triggers (`FR-AUTH-006`).
  - Zero account caps, zero OTP/OAuth, zero quota/credit/payment tables (`ADR-003`, `ADR-012`).
- **Acceptance Criteria:** Unrestricted concurrent signups succeed cleanly; full DDL executes cleanly on live PostgreSQL 16; cross-user resource/cache/outfit/result references fail at both service and DB constraint layers; refresh replay revokes token family + bumps `token_version`; `logout`, `logout all`, suspension, and deletion revoke JWTs immediately even across container clock skew, concurrent `login`/`logout-all`, and Redis restart/data loss; Redis or PostgreSQL outage fails closed (`503`) on protected routes; rate limiter stops scripted bursts without blocking normal multi-account QA.
- **Testing Requirements:** Async `pytest` suite covering all 6 core revocation/concurrency scenarios (single-session `logout`, `logout-all` within `<10 ms` + simulated `-2000 ms` app-container clock skew, concurrent `login` racing `logout-all` leaving zero orphan refresh tokens, Redis `FLUSHALL`/restart fallback via PostgreSQL `revoked_access_tokens`, Redis/Postgres outage fail-closed `503`, concurrent `FOR UPDATE` refresh replay), IDOR & live PostgreSQL 16 constraint/trigger cross-tenant isolation across all FKs (`cached_result_id`, `source_result_id`, `outfit_items`, `tryon_results`), and full Alembic upgrade/downgrade tests.
- **Risks:** Blocking async event loop on Argon2id CPU hashing → mitigate via bounded threadpool executor.
- **Completion Condition:** All auth/isolation integration tests pass in CI against Dockerized Postgres & Redis.

### `M1.2` — Secure S3 Storage, Taskiq Queue & Privacy/Deletion Skeleton
- **Dependencies:** `M1.1`, `M0-D`
- **Deliverables:**
  - Private S3 storage adapter (`ap-south-1` recommended) with short-lived pre-signed `PUT`/`GET` URLs (`Cache-Control: private, no-store`), `staging/` 24h cleanup, `previews/unsaved/` 7-day lifecycle rule, and noncurrent-version disabled/24h rule.
  - `JobDispatcher` port implemented with `Taskiq + Redis` (`ADR-022`), DLQ logging, and admin cost/health telemetry alerts.
  - Profile, garment, outfit, and full-account deletion endpoints triggering `deleted_at = NOW()` at `T=0` and async 72h purge worker (`ADR-014`).
- **Acceptance Criteria:** Deleted accounts immediately reject token refreshes, existing JWTs (`token_version`), all API reads (`404`), and **new** signed-URL issuance (while any already-minted S3 URLs expire cleanly within `5–15 min` TTL or earlier async S3 `DeleteObject`); worker verifies `DeleteObjects` and hard-deletes PII rows while leaving non-PII `deletion_requests` / `audit_logs` tombstones.
- **Testing Requirements:** E2E test simulating upload → delete → immediate `404` access check → worker purge verification against LocalStack/MinIO and real test S3 bucket.
- **Risks:** S3 partial-delete errors or backup misconceptions (`TQ-013`) → mitigate with idempotent retry sweeps + explicit backup expiry disclosures.
- **Completion Condition:** 72h deletion workflow passes end-to-end automated verification.

### `M1.3` — Personal Profiles, Sanitization & Validation Gates
- **Dependencies:** `M1.2`
- **Deliverables:**
  - Consent-gated profile creation (`upper_body` / `full_body`, self-portrait attestation), direct S3 upload PoC (validating `boto3` SigV4 `Content-Length` + `Content-Type` `PUT` with browser CORS, or switching to `S3 Presigned POST` `content-length-range` if warranted), `pending_upload_id` + optional `pending_upload_sha256` checksum + `S3 HeadObject` verification on `/confirm`, and sandboxed CPU sanitization worker (magic-byte check, pixel bomb cap, full decode & EXIF/GPS strip).
  - Baseline validation gate (`OpenCV` blur/light, `YuNet` + `MediaPipe` front-face & standing pose, mirror-selfie check, `Apache-2.0` NSFW filter) + precomputation of reusable `person_representations` (`768×1024` canonical portrait, `DWPose ONNX`, `BiRefNet` masks).
- **Acceptance Criteria:** Unsuitable photos (crossed arms, multi-person, blurry, chest-occluding mirror selfies) reject cleanly with actionable messages and zero persistent retention; valid photos transition to `ready` with cached `person_repr`.
- **Testing Requirements:** Unit + integration tests with benign malformed/EXIF-laden polyglot files, cropped framing mismatches, and sample valid standing portraits.
- **Risks:** Over-aggressive gate rejecting legitimate Indian lighting/selfie angles → tune initial safe baselines in `M1.3`, then calibrate rigorously in `M2.1`.
- **Completion Condition:** Profile upload → sanitization → `person_repr` caching completes deterministically on staging worker.

### `M1.4` — Garment Pipeline, URL Import Fallback & Wardrobe
- **Dependencies:** `M1.2`
- **Deliverables:**
  - SSRF-hardened `POST /api/v1/garments/import-url` (Amazon/Flipkart/Myntra recognition + instant manual upload fallback, zero scraping dependency per `ADR-005`).
  - Garment extraction worker (`Grounded-SAM-2` + `BiRefNet` + `Florence-2`/`SigLIP 2`) + attribute prediction + user crop/category confirmation workflow (`ADR-008`).
  - `is_tryon_supported` server enforcement (V1 upper-body tops only; usable unsupported items saved cleanly to Wardrobe badged *Unavailable for virtual try-on*).
- **Acceptance Criteria:** Private IP/IMDS URLs blocked at SSRF gate; ambiguous model-worn photos enter `needs_confirmation` for manual crop/confirm; Wardrobe CRUD works for both system catalog and custom uploads.
- **Testing Requirements:** SSRF DNS-rebinding & private-IP security tests; classification confirmation tests; Wardrobe filter/search tests.
- **Risks:** E-commerce page blocks on URL paste → expected behavior triggers clean instant fallback without user frustration.
- **Completion Condition:** Users can upload/import, confirm attributes, pin/unpin garments, and filter Wardrobe reliably.

### `M1.5` — Virtual Try-On Async Engine, Cache & Saved Outfits
- **Dependencies:** `M1.3`, `M1.4`, `M0-B`
- **Deliverables:**
  - `TryOnProvider` implementation for Vertex AI `virtual-try-on-001` (`asia-southeast1`), post-generation NSFW screening, `c2pa-python` post-encode signing (`TQ-015`), and S3 `previews/unsaved/` write (`7d` TTL).
  - Deterministic `generation_cache` hit/miss lookup persisting auditable `tryon_jobs` rows for **both** cache hits (`cached_result_id`) and misses, `Idempotency-Key` replay/conflict handling, `force_regenerate` manual Regenerate (`ADR-011`), proposed 1× transient retry & `90s` timeout handling, configurable queue backpressure (`NFR-AVAIL-001`).
  - Save Outfit (`S3 CopyObject` `previews/unsaved/` → `saved/`), rename/delete outfits, and side-by-side 2–3 Compare Outfits endpoint.
- **Acceptance Criteria:** Cache hits serve existing outputs in `<1s` without calling AI provider; cache misses complete async lifecycle without blocking FastAPI; unlimited concurrent/repeated jobs execute cleanly with zero quota barriers.
- **Testing Requirements:** Mocked + live Vertex AI integration tests covering timeout, simulated transient 503 auto-retry, cache hit/bypass, post-gen safety block, and Save/Compare hydration.
- **Risks:** Vertex AI rate limit (`HTTP 429`) or Mumbai→Singapore latency variance → mitigated by configurable backpressure + retry telemetry.
- **Completion Condition:** Full async try-on → cache → save → compare flow succeeds end-to-end.

### `M1.6` — Frontend Integration (Phase 1 SPA Connection)
- **Dependencies:** `M1.1`–`M1.5`
- **Deliverables:**
  - Replace LocalStorage prototype services in React frontend (`ITryOnService`, `wardrobeService`, `outfitService`, auth/profile/deletion UI) with `/api/v1/` API client + single-flight JWT refresh + direct S3 upload UX + async polling progress + `AI-Generated Preview` badge (`ADR-021`).
  - Gracefully gray out/disable V1-deferred controls (`Sleeves`, `Tucking`, `Blazers`, `Trousers`, `Layering`) with clear "Coming Post-V1" indicators while retaining full interactive V1 top try-on.
- **Acceptance Criteria:** All 9 frontend routes function cleanly against live FastAPI backend on desktop, tablet, and mobile viewports with zero console errors.
- **Testing Requirements:** Playwright / browser E2E suite covering signup → consent → profile upload → garment confirm → generate → regenerate → cache hit → save → compare → delete.
- **Risks:** Stale signed URLs on long browser idle tabs → mitigate via lazy URL refresh on `403` image load error.
- **Completion Condition:** Complete user journey verified in headless & manual browser QA.

### `M1.7` — Unrestricted Testing Environment Deployment
- **Dependencies:** `M1.6`, `M0-B`, `M0-C` (advisory)
- **Deliverables:**
  - Deployed Dockerized Modular Monolith + CPU/GPU workers + AWS Mumbai RDS/Redis/S3 + Prometheus/Grafana dashboards tracking API uptime, AI provider uptime, Successful Generation Rate, P50/P95 latency, and admin billing alerts.
- **Acceptance Criteria:** Multi-account, multi-profile QA accessible over HTTPS with operational monitoring active and zero artificial account or generation caps.
- **Testing Requirements:** Smoke suite, TLS/security-header scan, SSRF penetration check, and recovery drill (worker restart mid-job).
- **Completion Condition:** Staging/testing URL live and ready for extensive owner & QA testing.

---

## IMPLEMENTATION PHASE 2 — AI ACCURACY AND QUALITY

Systematic evaluation and optimization of try-on accuracy, segmentation precision, and latency across realistic Indian test portraits and garments (`TQ-006`, `TQ-007`, `TQ-009A/B`, `TQ-016`).

### `M2.1` — Curated Evaluation Benchmark & Validation Gate Calibration (`TQ-006`, `TQ-007`)
- **Dependencies:** `M1.7`
- **Deliverables:**
  - Diverse evaluation corpus (with explicit model-release consent): `>= 50` adult portraits spanning diverse Indian skin tones, lighting, glasses, facial hair, `upper_body` vs `full_body`, and clean vs. occluded mirror selfies; `>= 30` Amazon.in/Flipkart/Myntra model-worn & flat-lay tops (including ambiguous kurtas/layered jackets).
  - Calibrated `MediaPipe`/`DWPose`/`YuNet` thresholds minimizing false rejections on valid mirror selfies while blocking crossed-arm/occluded inputs (`TQ-006`).
  - Calibrated `Grounded-SAM-2` + `BiRefNet` confidence threshold maximizing clean garment extraction and triggering crop UI accurately (`TQ-007`).
- **Acceptance Criteria:** Documented false-accept / false-reject ROC curves and target segmentation IoU benchmarks approved by Tech Lead.
- **Testing Requirements:** Offline automated regression suite locking upload-gate precision/recall and garment mask IoU on corpus.
- **Completion Condition:** Calibration config promoted to testing deployment.

### `M2.2` — Vertex AI vs. `FASHN VTON v1.5` Empirical Benchmark (`TQ-009A`, `TQ-009B`)
- **Dependencies:** `M2.1`, `M0-B`
- **Deliverables:**
  - Self-hosted `FASHN VTON v1.5` (`Apache-2.0`, `segmentation_free=True`, CI-verified zero `fashn-human-parser` dependency) benchmarked on L4 (24 GB) & A10G (24 GB) GPUs (`768×1024` vs `576×864` + permissive upscaling).
  - Side-by-side latency (`P50`, `P95`, Modal/warm cold-start restore), VRAM footprint, and Successful Generation Rate report comparing Vertex AI (`asia-southeast1`) vs. `FASHN VTON v1.5`.
- **Acceptance Criteria:** Measured proof of whether target `10–20s` normal (`<15s` preferred) latency and `768×1024` sharpness are achieved under `5–10` concurrent bursts.
- **Testing Requirements:** Load test simulating `5–10` concurrent try-on jobs to calibrate `NFR-AVAIL-001` queue backpressure thresholds.
- **Completion Condition:** Written benchmark report reviewed by Product Owner selecting primary commercial engine well ahead of Vertex AI's March 15, 2027 retirement.

### `M2.3` — Blind Human Quality Evaluation & Identity Optimization (`TQ-016`)
- **Dependencies:** `M2.2`
- **Deliverables:**
  - Structured blind human A/B evaluation across all `50+` test portraits weighted per `ADR-010`: **Facial Identity (35%) > Body Proportions (25%) > Skin Tone (15%) > Garment Appearance (15%) > Small Details (10%)**.
  - Empirical test of optional post-generation soft-alpha face-preservation blending (`BiRefNet` face mask) verifying whether it preserves facial identity *without* jawline/lighting seams (kept disabled unless proven strictly superior).
  - Regression test checks guaranteeing zero anti-drift degradation across 10 sequential outfit switches per portrait.
- **Acceptance Criteria:** Zero unaddressed severe facial distortion or body-proportion drift on clean front-facing inputs; transparent documentation of remaining garment-extreme edge cases (`AI_ENGINE_SPEC.md §7.1`).
- **Completion Condition:** Quality benchmark signed off by Product Owner before scaling user volume.

### `M2.4` — Reliability, Provenance & Production Cutover Readiness (`TQ-015`, `NFR-AVAIL-001`)
- **Dependencies:** `M2.3`, `M0-C` (Full Legal Sign-Off `LQ-001`, `LQ-002`)
- **Deliverables:**
  - Verified `c2pa-python` + IPTC provenance integrity via `c2patool` post-compression; verified export labeling per `LQ-001`.
  - Tuned 1× retry & timeout thresholds backed by real P99 latency logs; verified 72h deletion audit pass and KMS DEK decision (`TQ-013`).
- **Acceptance Criteria:** `NFR-AVAIL-001` provisional SLOs ratified; security audit checklist clean; production deploy verified under `5–10` concurrent burst test.
- **Completion Condition:** FitMirror V1 passes production-quality readiness gate.

---

## IMPLEMENTATION PHASE 3 — ADDITIONAL FEATURES (POST-V1 EXPANSION)

Capabilities executed strictly in the confirmed `ADR-017` & `ADR-009` priority order **only after** Phase 1–2 reliability and quality are proven:

| Milestone | Scope (`ADR-017`, `ADR-009`) | Key Dependencies & Risks |
| :--- | :--- | :--- |
| **`M3.1`** | **Native / Cross-Platform Mobile App (Android & iOS)** consuming `/api/v1/` (`ADR-018`) | Depends on `M2.4`; low backend risk due to mobile-ready API. |
| **`M3.2`** | **Lower-Body Support & Multi-Garment Layering** (Jeans, Chinos, Trousers, Jackets, Blazers via `outfit_items` slots) | Depends on `M2.4` + multi-stage boundary-mask AI R&D (~2× latency risk). |
| **`M3.3`** | **Advanced Outfit Customization** (Sleeve folding, tucked/untucked hem, open/closed/buttoned blazer controls) | Depends on `M3.2` + parse-mask controllable editing benchmark. |
| **`M3.4`** | **Third-Party Portraits (`LQ-003`) & Direct Retailer Catalog Partnerships (`LQ-004`)** | Requires dedicated legal consent/grievance ops (`LQ-003`) & merchant image license agreements (`ADR-005`). |
| **`M3.5`** | **Size & Fit Recommendations + Social Sharing / Collaborative Lookbooks** | Sizing requires real user garment-measurement calibration; public shares require visible AI disclosure (`ADR-021`). |
| **`M3.6`** | **Live Camera / Video Virtual Try-On (Separate R&D Track)** | Treated strictly as an independent real-time video warping R&D track. |

---

## IMPLEMENTATION PHASE 4 — `FUTURE COMMERCIAL FEATURES — DISABLED / DEFERRED`

> **Strict Rule (`ADR-012`):** All commercial limits, monetization, and multi-tenant B2B controls remain **disabled, unimplemented, and non-mandatory** until the product owner explicitly authorizes Phase 4 after core accuracy and UX are validated.

### `M4.1` — Commercialization, Quotas & Billing Evaluation (Authorized Future Work Only)
- **Dependencies:** `M2.4` (Proven core product quality & measured operating cost/generation telemetry from live infrastructure) + **Explicit Product Owner Authorization**.
- **Potential Evaluation Scope (Inactive Until Authorized):**
  - Freemium, monthly subscription (INR), and optional credit pack structures (`subscription_plans`, `user_subscriptions`, `credit_wallets`).
  - Atomic quota/credit reservation and failure-rollback logic (preserving zero charge on technical failures).
  - Payment gateway integration (Razorpay / Stripe India recurring mandates & GST invoicing).
  - Rate/tier controls or optional commercial B2B retailer SDKs/APIs.
- **Acceptance Criteria (When Authorized):** Zero regression to V1 zero-penalty reliability, legal/tax compliance sign-off, and backward-compatible API rollout.
