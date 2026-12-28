# FitMirror — Master Product & Requirements Specification (`PROJECT_MASTER_SPEC.md`)

> **Status:** Stage A Unrestricted Testing & Quality-First Revision Complete (Discovery Rounds 1–4 complete | `/swarm` research reconciled | `ADR-001`–`ADR-022` & `PQ-006` incorporated | All account caps, generation quotas, credit/payment systems, and hard budget caps removed | Future commercial controls explicitly deferred | Stage B documents awaiting review & approval).
>
> **Scope Boundary:** This document specifies V1 product requirements, user journeys, business rules, and acceptance criteria. Confirmed decisions are explicitly separated from proposed recommendations and unbenchmarked targets.

---

## 1. Product Vision, Problem Statement & Objectives

### 1.1 Problem Statement
Online apparel shoppers in India face high fit uncertainty, inconsistent sizing, and visual guesswork when purchasing clothing across platforms such as Amazon.in, Flipkart, and Myntra. Existing virtual try-on tools frequently alter the user's face or body proportions, require repetitive photo re-uploads, depend on fragile e-commerce scraping, or fail to support saved looks and cross-platform outfit comparison.

### 1.2 Product Vision
**FitMirror** is a B2C AI-powered virtual fashion try-on studio that enables online shoppers to upload a personal photograph once, reuse a validated person representation across sessions, try on garments from direct uploads or shopping links, save favorite looks, and compare outfit combinations side-by-side—while preserving user facial identity, body proportions, and strict image privacy.

### 1.3 V1 Product Goals
1. **Identity-First Try-On Fidelity:** Preserve user facial identity, accurate body proportions, and skin tone above secondary garment micro-details (`ADR-010`).
2. **Realistic Garment Appearance & Segmentation:** Isolate upper-body garments cleanly from flat-lay and model-worn photos while preserving realistic drape, color, and design (`ADR-008`).
3. **Reusable Person Representation & Fast Outfit Switching:** Eliminate repeated photo uploads and redundant preprocessing across garment switches (`ADR-002`, `ADR-004`).
4. **Friendly, Responsive UI/UX:** Deliver an intuitive, responsive web interface with clear upload validation, async progress tracking, and simple save/compare workflows (`ADR-002`, `ADR-018`).
5. **Privacy-by-Design & Zero Training:** Maintain strict private storage, short-lived signed URLs, 72-hour permanent deletion, and a zero-training guarantee (`ADR-014`–`ADR-016`).
6. **Reliability & Operational Observability:** Instrument generation quality, success rate, latency, queue health, and operating costs without imposing artificial account limits, user quotas, or commercial restrictions (`ADR-001`, `ADR-003`, `ADR-012`, `ADR-013`).

---

## 2. Target Market, Scope & Explicit Exclusions

### 2.1 Target Market & Product Focus (`ADR-001`, `ADR-012`)
- **Primary Audience:** B2C individual online fashion shoppers.
- **Launch Market Context:** **India first** (Indian apparel shopping workflows, India DPDP Act 2023 & IT Rules 2026 compliance evaluation, regional latency optimization).
- **Commercialization & B2B:** Monetization, pricing tiers, quotas, and B2B retailer integrations are **explicitly deferred** until the core V1 application is built, tested, and validated.

### 2.2 V1 Supported Scope
- **Initial Authentication:** Open email + password registration with **no account cap**, no OTP/email verification/OAuth, no invite code, conservative IP-based registration rate limiting, and strict user data isolation (`ADR-003`).
- **Age & Portrait Scope (Testing):** Adults **18+ only**, **self-portraits only** (`ADR-007`), supporting multiple accounts and multiple personal profiles per account.
- **Supported Try-On Garments (`ADR-008`):** Upper-body tops only — **T-shirts, Shirts, Polo shirts, Sweatshirts**.
- **Supported Profile Framing:** Distinct `upper_body` and `full_body` personal profiles (1 clear front-facing standing photo each; gated mirror selfies allowed), with built-in sample models for demos (`ADR-004`, `ADR-007`).
- **Core Workflows & Extensive Testing Capabilities:** Single upper-body try-on generation, fast garment switching via cached representations & deterministic output cache, unlimited generations, manual Regenerate, concurrent & repeated generation requests, varying resolution/quality test inputs, failure/recovery verification, Save Outfit, Compare Outfits, Wardrobe management, URL import with manual upload fallback, Profile, and 72h deletion (`ADR-008`–`ADR-014`).
- **Mobile-Ready API:** Client-agnostic `/api/v1/` REST contracts ready for future iOS/Android apps (`ADR-018`).

### 2.3 Explicit V1 Exclusions
- **No** jackets, blazers, formal trousers, jeans, chinos, dresses, sarees, footwear, or accessories in live AI try-on (usable unsupported items may be saved to Wardrobe clearly badged as try-on unavailable per `ADR-008`).
- **No** sleeve folding, tucked/untucked toggling, blazer open/closed/buttoned edits, multi-garment layering, or simultaneous top+bottom swaps (`ADR-009`).
- **No** third-party portrait uploads (friends/family/partners) during initial V1 testing (`ADR-007`).
- **No** maximum account limits or arbitrary registration caps (`ADR-003`).
- **No** payment systems, subscriptions, credit systems, credit reservations/deductions/rollbacks, or daily/monthly/total generation quotas in V1 (`ADR-012`).
- **No** automatic generation shutdown based on reaching an estimated budget target (`ADR-013`).
- **No** dependency on scraping Amazon.in, Flipkart, or Myntra (`ADR-005`).
- **No** mobile app build, size recommendation engine, public social sharing, or live video try-on in V1 (`ADR-017`, `ADR-018`).
- **No** training or fine-tuning of AI models on user photos or generated outputs (`ADR-015`).

---

## 3. User Roles & Permissions

| Role | Description | Key Permissions & Constraints |
| :--- | :--- | :--- |
| **Registered User (V1)** | Individual user registered via email + password (18+; unrestricted account creation). | Register/login via email+password; create multiple personal self-portrait profiles; upload/import garments; run **unlimited** try-ons (no daily/monthly/total caps, no credit deduction); manually regenerate, run concurrent/repeated generations, or reuse cached looks freely; save/rename/delete outfits; compare outfits; request permanent profile/item/account deletion. Cannot access other users' data, admin telemetry, or third-party portrait uploads. |
| **System Admin / Operator** | Internal engineering/operations administrator. | Monitor infrastructure health, queue depth, generation quality/latency metrics, and administrative GPU/API spend alerts (without user-facing account/quota shutdowns); review moderation escalations and deletion audit verifications without inspecting private images unnecessarily (`ADR-012`–`ADR-016`). |

### `FUTURE COMMERCIAL FEATURES — DISABLED / DEFERRED` (Not Active V1 Scope)
Future commercial roles and controls (such as Free/Pro/Credit-Pack shopper tiers, payment/subscription workflows, credit reservation/rollback, usage quotas, and account caps) are **strictly inactive, unimplemented, and non-mandatory** for V1 architecture until explicitly authorized by the product owner (`ADR-012`).

---

## 4. Functional Requirements (`FR-*`)

### 4.1 Authentication & Access Control (`FR-AUTH`)
| FR-ID | Requirement | Status |
| :--- | :--- | :--- |
| **FR-AUTH-001** | Support open email and password registration and login during initial V1 without OTP, email verification, Google OAuth, Magic Links, mandatory invite codes, or arbitrary account caps. | Confirmed (`ADR-003`) |
| **FR-AUTH-002** | **Superseded / Removed (`ADR-003` Amendment):** Prior 5-active-account cap and `REGISTRATION_CLOSED` limit removed completely; do not enforce any maximum account cap in V1. | Superseded (`ADR-003`) |
| **FR-AUTH-003** | Registration remains open for all valid requests without any account cap or slot restriction (subject only to conservative anti-abuse rate limiting and 18+ attestation). | Confirmed (`ADR-003`) |
| **FR-AUTH-004** | Apply conservative IP-based rate limiting on `/api/v1/auth/register` to throttle automated bursts without permanently blocking legitimate users sharing network IPs. | Confirmed (`ADR-003`, `PQ-006`) |
| **FR-AUTH-005** | Require explicit 18+ age attestation during V1 registration. | Confirmed (`ADR-007`) |
| **FR-AUTH-006** | Enforce strict user-level data isolation (`user_id` ownership verification) across all APIs, database queries, and signed-URL issuance. | Confirmed (`ADR-003`, `ADR-016`) |

### 4.2 Personal Profiles & Reusable Representation (`FR-PROF`)
| FR-ID | Requirement | Status |
| :--- | :--- | :--- |
| **FR-PROF-001** | Allow users to create multiple named personal profiles containing **only their own photographs** during V1 testing, each tagged as `upper_body` or `full_body` framing. | Confirmed (`ADR-007`) |
| **FR-PROF-002** | Require explicit itemized consent before processing or storing any personal photograph, clearly disclosing persistent storage location (recommended: India `ap-south-1`, pending validation) and ephemeral cross-border inference location (Singapore `asia-southeast1` during Vertex AI testing). | Confirmed / Legal Text Pending (`ADR-004`, `ADR-020`, `LQ-002`) |
| **FR-PROF-003** | Validate uploaded person photos via automated gates: single standing front-facing person, arms slightly away from torso, face & torso clearly visible, acceptable sharpness/lighting, NSFW/minor-safety pass; allow mirror selfies only when visibility/occlusion gates pass; reject unsuitable photos with actionable instructions. | Confirmed / Pending Gate Tuning (`ADR-007`, `TQ-006`) |
| **FR-PROF-004** | Precompute and cache reusable person representation artifacts (canonical EXIF-stripped image, pose keypoints, silhouette/face masks) per profile and reuse across compatible garment switches; never hallucinate missing legs/body regions. | Confirmed (`ADR-002`, `ADR-004`, `ADR-007`) |
| **FR-PROF-005** | Provide built-in sample models for immediate exploration and demos without requiring personal photo upload. | Confirmed (`ADR-004`) |

### 4.3 Garment Import, Intelligence & Wardrobe (`FR-GARM`, `FR-WARD`)
| FR-ID | Requirement | Status |
| :--- | :--- | :--- |
| **FR-GARM-001** | Support direct garment image upload and shopping product URL input (Amazon.in, Flipkart, Myntra, others) with seamless manual image/screenshot upload fallback when URL extraction is blocked or unsupported. Never depend on scraping. | Confirmed (`ADR-005`) |
| **FR-GARM-002** | Enforce V1 try-on eligibility strictly to upper-body tops: **T-shirts, Shirts, Polo shirts, and Sweatshirts** (`is_tryon_supported = true`). | Confirmed (`ADR-008`) |
| **FR-GARM-003** | Automatically predict garment category and attributes (color, sleeve length, pattern) and display predictions for user confirmation or manual correction prior to try-on preprocessing. | Confirmed (`ADR-008`) |
| **FR-GARM-004** | On model-worn or cluttered product photos, run automated garment isolation and quality scoring; prompt the user to confirm ambiguous extractions, fall back to manual upload if needed, and reject un-isolatable photos (never merging secondary garments or accessories). | Confirmed / Pending Benchmark (`ADR-008`, `TQ-007`) |
| **FR-GARM-005** | Allow usable unsupported garment categories (jackets, blazers, trousers, jeans, etc.) to be saved in My Wardrobe clearly labeled **Unavailable for virtual try-on**; reject blurry, corrupted, or NSFW garment uploads with clear error messages. | Confirmed (`ADR-008`, `ADR-016`) |
| **FR-WARD-001** | Provide Wardrobe search, category/color/try-on-readiness filters, garment detail views, and wardrobe add/remove persistence. | Confirmed (`ADR-001`, `ADR-008`) |

### 4.4 Virtual Try-On, Caching, Jobs & Outfits (`FR-TRYON`, `FR-JOB`, `FR-OUTFIT`)
| FR-ID | Requirement | Status |
| :--- | :--- | :--- |
| **FR-TRYON-001** | Support single upper-body garment replacement on the selected profile/sample model using selections confirmed by the user prior to generation. | Confirmed (`ADR-002`, `ADR-009`) |
| **FR-TRYON-002** | Enforce strict output priority: (1) Facial identity > (2) Body proportions > (3) Skin tone > (4) Overall garment appearance > (5) Small details. Flag or reject severe identity failures based on empirical quality evaluation criteria. | Proposed Target (`ADR-010`, `TQ-016`) |
| **FR-TRYON-003** | Display an `AI-Generated Preview` UI badge on private in-app previews; embed C2PA/IPTC provenance metadata (and visible labeling where legally required) on downloads/exports. | Proposed Approach / Legal Review Pending (`ADR-021`, `LQ-001`) |
| **FR-JOB-001** | Execute try-on asynchronously via `Taskiq + Redis` (`JobDispatcher`), tracking lifecycle states (`queued`, `processing`, `moderating`, `retrying`, `succeeded`, `failed`, `timed_out`) with live UI progress. | Confirmed (`ADR-002`, `ADR-022`) |
| **FR-JOB-002** | Cache successful generations deterministically by `(person_repr_id, garment_id, customization_hash, model_version, generation_settings)` and return cache hits without re-running AI inference. | Confirmed (`ADR-011`) |
| **FR-JOB-003** | Propose 1 automatic retry for transient technical failures (pending latency/timeout calibration); expose a manual **Regenerate** action bypassing cache; clearly communicate failures and provide user retry. | Confirmed Retry UX / Proposed 1× Policy (`ADR-011`) |
| **FR-JOB-004** | Guarantee **unlimited generations** for every registered user (zero daily, monthly, or total generation limits; zero credit reservation/deduction/rollback or quota enforcement; zero payment/subscription requirements); technical failures must never penalize users; maintain administrative infrastructure and spend monitoring alerts without automatic budget-based generation shutdown. | Confirmed (`ADR-011`, `ADR-012`, `ADR-013`) |
| **FR-OUTFIT-001** | Allow users to save generated try-on previews as named Outfits, rename/delete them, reopen them in the studio, and compare 2–3 saved outfits side-by-side. | Confirmed (`ADR-001`, `ADR-009`) |

### 4.5 Privacy, Retention, Deletion & API (`FR-PRIV`, `FR-API`)
| FR-ID | Requirement | Status |
| :--- | :--- | :--- |
| **FR-PRIV-001** | Enforce storage retention: personal photos, representations, saved outfits, and wardrobe garments retained until deleted; **unsaved previews auto-deleted after 7 days**; temporary processing files deleted immediately upon job completion. | Confirmed (`ADR-014`) |
| **FR-PRIV-002** | Execute permanent deletion within **72 hours** of profile/item/account deletion request: immediately revoke access & signed URLs, purge primary S3 objects (with versioning disabled/24h-expired) and primary DB PII rows, record minimal non-PII deletion audit logs, evaluate KMS DEK crypto-shredding (`TQ-013`), and disclose database backup/PITR expiry windows. | Confirmed Policy / Infra & Legal Review Pending (`ADR-014`, `LQ-002`, `TQ-013`) |
| **FR-PRIV-003** | Enforce strict zero-training compliance across storage, workers, and Vertex AI inference (`ADR-015`). | Confirmed (`ADR-015`) |
| **FR-PRIV-004** | Moderate uploaded person/garment images and generated outputs to block NSFW, minor, or abusive content with clear rejection messages. | Confirmed (`ADR-016`) |
| **FR-API-001** | Expose all backend features via versioned, mobile-ready REST endpoints under `/api/v1/` with JWT + rotating refresh auth, cursor pagination, `Idempotency-Key`, and uniform error envelopes. | Confirmed (`ADR-018`) |

---

## 5. Non-Functional Requirements (`NFR-*`)

| NFR-ID | Category | Measurable Criterion | Stage / Verification Status |
| :--- | :--- | :--- | :--- |
| **NFR-PERF-001** | Generation Latency | Proposed targets: preferred `< 15 s`, normal `10–20 s`, hard timeout `90 s`; cache hits targeted `< 1 s`. | **Proposed Target (Benchmark-Dependent)** — pending Vertex AI Singapore & `FASHN VTON v1.5` benchmarks (`TQ-009A/B`). |
| **NFR-QUAL-001** | Output Resolution | Proposed `768 × 1024` preserving aspect ratio without cropping identity features. | **Proposed Target (Benchmark-Dependent)** — native on Vertex AI; requires `FASHN VTON v1.5` spike (`TQ-009B`). |
| **NFR-SCAL-001** | Concurrency & Scalability | **V1 Testing:** Unrestricted registered accounts, multiple profiles/user, unlimited concurrent/repeated generations. **Scalability Baseline:** Maintainable architecture supporting `500–2,000 MAU`, `~500 daily generations`, and `5–10` concurrent jobs via independently scalable AI workers. | **Confirmed Testing / Planning Baseline (Not Guaranteed Forecast)** (`ADR-012`, `ADR-013`). |
| **NFR-COST-001** | Cost Monitoring & Alerts | Instrument realistic operating costs (API, GPU, storage, DB, bandwidth) with **administrative spending alerts and monitoring**. **No hard budget restriction** and **no automatic generation shutdown** based solely on exceeding an estimated budget target. | **Confirmed Policy** (`ADR-013`, `TQ-010`). |
| **NFR-SEC-001** | Image Access & Isolation | Private object storage (recommended: AWS S3 `ap-south-1`, pending validation); short-lived signed URLs (`5–15 min` proposed TTL); `Cache-Control: private, no-store`; zero permanent public URLs. | **Confirmed Access Control / Recommended Region** (`ADR-016`, `ADR-020`). |
| **NFR-PRIV-001** | Deletion & Retention SLA | Immediate access revocation; temp files purged immediately; unsaved previews purged at 7 days; permanent purge across primary S3/DB (and version/multipart cleanup) within **72 hours**; backup expiry disclosed; operational log alignment (preliminary DPDP Rule 6(1)(e) check) verified via external legal review. | **Confirmed Policy / Infra & Legal Review Pending** (`ADR-014`, `LQ-002`, `TQ-013`). |
| **NFR-REL-001** | Fault Tolerance & Generation Success Rate | Proposed 1× automatic technical retry; idempotent job processing; technical failures never penalize users. Track **Successful Generation Rate** separately from API and provider uptime; baseline pass targets calibrated during testing. | **Confirmed Zero-Penalty Policy / Benchmark-Dependent Retry** (`ADR-011`). |
| **NFR-AVAIL-001** | Availability *(Provisional SLOs)* | **Provisional Targets (Not Approved SLAs):** API control-plane uptime `>= 99.0%` (testing) and `>= 99.5%` (post-testing); tracked **separately** from external **AI Provider Availability** and **Successful Generation Rate**. Queue backpressure thresholds remain **configurable** and calibrated from capacity evidence (no arbitrary static queue/HTTP 429 cutoff). | **Provisional / Proposed SLO** (pending owner review & `TQ-010` capacity evidence). |

---

## 6. V1 Unrestricted Focus vs. `FUTURE COMMERCIAL FEATURES — DISABLED / DEFERRED`

| Dimension | V1 Active Scope (Quality, Reliability & Unrestricted Testing) | `FUTURE COMMERCIAL FEATURES — DISABLED / DEFERRED` (Not Active Architecture) |
| :--- | :--- | :--- |
| **Authentication** | Open email + password; 18+ declaration; no OTP/OAuth; no invite code; conservative IP rate limit | Optional upgrade to email/phone OTP & Google/Apple OAuth via `user_identities` |
| **Account Limits** | **None** — unrestricted registered accounts and multiple profiles per account (`ADR-003`) | Any future access/tier limits remain disabled and unauthorized |
| **Generation Policy** | **Unlimited generations/user**; no daily/monthly/total limits; no credit deduction; free manual regenerate & concurrent/repeated testing | Commercial plans/quotas/credits (if ever introduced) remain inactive until explicitly authorized (`ADR-012`) |
| **Payment & Subscriptions** | **None** | Payment/subscription workflows disabled and excluded from V1 |
| **Cost & Infrastructure** | Quality-first sizing + administrative spend alerts; **no hard budget cap or auto-shutdown** | Scale independently for `500–2,000 MAU`, `~500/day`, `5–10` concurrent jobs (`ADR-013`) |
| **AI Engine** | Google Vertex AI `virtual-try-on-001` (`asia-southeast1`) + parallel `FASHN VTON v1.5` quality/latency benchmark | Production cutover to best-performing clean-licensed engine (mandatory before Mar 15, 2027 Vertex retirement) |
| **Portrait Scope** | Adults 18+, **self-portraits only** | Evaluate third-party portraits only after consent & grievance ops (`LQ-003`) |

---

## 7. Core User Journeys & Testing Scenarios

### Journey 1 — Open Registration & Security Safeguards
1. User opens FitMirror and submits email, password, and 18+ age confirmation.
2. API checks conservative IP rate limiter (`FR-AUTH-004`) to throttle malicious bursts without blocking legitimate shared-IP or multi-account testing.
3. PostgreSQL creates user + password identity (`user_identities`) with strict account isolation and issues JWT + refresh token (no account cap).

### Journey 2 — Consent, Self-Portrait Upload & Reusable Representation
1. User clicks **Add Personal Profile**, enters profile name & framing (`upper_body` or `full_body`), and reviews standalone itemized consent notice (purpose, India S3 storage, Singapore Vertex AI ephemeral inference, zero-training guarantee, 18+ self-portrait confirmation; notice wording pending legal review `LQ-002`).
2. Client uploads directly to S3 `ap-south-1` via pre-signed `PUT`.
3. Async validation worker sanitizes (magic-byte check, pixel cap, sandboxed re-encode stripping EXIF/GPS) and runs pose/face/occlusion/blur/NSFW gates.
4. On pass: computes & caches `person_representation` (`DWPose` + `BiRefNet`). On fail: deletes temp files and returns actionable reason (e.g., *"Arms crossed over chest—please upload a standing front-facing photo with arms slightly away from your torso"*).

### Journey 3 — Garment Import, Extraction & Classification
1. User uploads a garment photo or pastes an Amazon.in/Flipkart/Myntra URL.
2. If URL: backend extracts clean store/product title metadata if non-restricted and immediately prompts manual screenshot/image upload if blocked (no scraping).
3. Garment pipeline runs `Grounded-SAM-2` + `BiRefNet` + `Florence-2`/`SigLIP 2`:
   - Predicts category & attributes (color, sleeve, pattern) for user confirmation/edit.
   - If model-worn and ambiguous: shows extracted mask preview for user confirmation or crop/manual fallback.
   - If unsupported usable category (e.g., Blazer, Jeans): saves to Wardrobe clearly badged **Unavailable for virtual try-on**.

### Journey 4 — Try-On Execution, Caching & Regeneration
1. User selects a validated profile (or sample model) and a V1-supported top (`T-shirt`, `Shirt`, `Polo`, `Sweatshirt`), then clicks **Generate Try-On**.
2. Backend checks deterministic cache key `(person_repr_id, garment_id, customization_hash, model_version, generation_settings)`:
   - **Cache Hit (unless `force_regenerate=true`):** Immediately returns cached `TryOnResult` + signed URL (`0` GPU cost).
   - **Cache Miss:** Enqueues async job via `JobDispatcher` (`Taskiq + Redis`).
3. Worker dispatches to `TryOnProvider` (`Vertex AI`), runs post-generation NSFW/safety check, embeds C2PA/IPTC metadata, stores output in S3 `previews/unsaved/` (`7-day` TTL), and marks job `succeeded`.
4. Transient technical errors follow the proposed **1× automatic retry** (`ADR-011`); exceeding the proposed `90 s` timeout marks `timed_out` with a clear retry option. All generations remain unlimited with zero penalties on failures.

### Journey 5 — Save, Compare & 72-Hour Permanent Deletion
1. Clicking **Save Outfit** physically copies the S3 preview from `previews/unsaved/` to `saved/` and clears `expires_at` before creating `saved_outfits`.
2. Users compare 2–3 saved looks side-by-side (`Compare Outfits`).
3. Deleting a profile, saved item, or account immediately revokes access & signed URLs and queues permanent purge of S3 objects + DB records within **72 hours**, leaving only non-PII audit tombstones and disclosing PostgreSQL backup expiry windows.

---

## 8. Risk Summary & Post-V1 Roadmap

### Key Risks Tracked
- **Commercial AI License Contamination:** Mitigated by `ADR-019` strict `Apache-2.0`/`MIT` allowlist and stripping `fashn-human-parser`.
- **Vertex AI `virtual-try-on-001` March 15, 2027 Retirement:** Mitigated by `TryOnProvider` abstraction and parallel `FASHN VTON v1.5` benchmarking.
- **IT Amendment Rules, 2026 (`G.S.R. 120(E)`) SGI Labeling Ambiguity:** Flagged in `LQ-001` for Indian legal review prior to commercial launch.
- **72-Hour Deletion vs. RDS PITR Snapshots & S3 Versioning:** Mitigated by disabling/24h-expiring S3 versioning, `unsaved/` → `saved/` physical copy, KMS crypto-shredding evaluation (`TQ-013`), and explicit backup disclosure.
- **Amazon/Flipkart/Myntra URL Restrictions:** Mitigated by non-scraping architecture with manual upload fallback (`ADR-005`).

### Post-V1 Confirmed Roadmap (`ADR-017`, `ADR-009`)
1. Mobile Application (Android & iOS) consuming `/api/v1/`.
2. Lower-body garment support & multi-garment layering.
3. Advanced outfit customization (sleeve folding, tucking, blazer states).
4. Shopping platform integrations & direct retailer partnerships.
5. Size & fit recommendations.
6. Social sharing & collaborative lookbooks.
7. Live camera/video virtual try-on (separate R&D track).
