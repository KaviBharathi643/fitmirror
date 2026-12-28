# FitMirror — Architecture Decision Records (`ADR-001` to `ADR-022`)

> **Status:** Stage A Unrestricted Testing & Quality-First Revision Complete (Discovery Rounds 1–4 complete | `/swarm` research reconciled | Amended ADR history preserved | All account caps, generation quotas, credit/payment systems, and hard budget caps removed from active V1 scope | Future commercial controls deferred | Pending owner review before Stage B).
>
> **Documentation Rule:** Every ADR explicitly distinguishes **Confirmed Requirements** from **Proposed Recommendations** and **Pending External / Empirical Validation**. Historical decisions are preserved via explicit **Amendment History** notes rather than silently overwritten.

---

## Decision Index

| ID | Title | Status | Category |
| :--- | :--- | :--- | :--- |
| ADR-001 | Target Market & V1 Product Focus | Confirmed (Amended in Stage A) | Product |
| ADR-002 | Core Differentiation & Try-On Execution UX | Confirmed (Amended in Stage A) | Product / UX |
| ADR-003 | Initial-Release Authentication, Unrestricted Accounts & Security Safeguards | Confirmed (Amended) | Auth / Security |
| ADR-004 | Personal Photo Upload & Reusable Person Representation | Confirmed | Product / AI |
| ADR-005 | Garment Input & Cross-Platform URL Import Strategy | Confirmed | Product / Integration |
| ADR-006 | Phase 2 Documentation Boundary | Confirmed | Governance |
| ADR-007 | Person Representation Rules, Self-Only Testing & 18+ Gate | Confirmed Direction (Amended; Legal/Gate Validation Pending) | Product / Privacy |
| ADR-008 | V1 Upper-Body Scope & Garment Intelligence Pipeline | Confirmed Scope (Benchmark Pending) | Product / AI |
| ADR-009 | V1 Single-Garment Customization & Staged Development Sequence | Confirmed Scope (Amended; Benchmark Pending) | Product / AI |
| ADR-010 | AI Quality, `768×1024` Resolution, Latency & Fidelity Hierarchy | Proposed Targets (Benchmark-Dependent) | AI / Performance |
| ADR-011 | Generation Caching, Auto-Retry & Reliability Policy | Confirmed Policy (Amended; Benchmark Pending) | AI / Reliability |
| ADR-012 | Unlimited Testing Usage & Deferred Commercialization Policy | Confirmed V1 Policy (Amended) | Product / Roadmap |
| ADR-013 | Quality-First Infrastructure Sizing, Capacity & Cost Monitoring | Planning Assumptions (Amended) | Infrastructure |
| ADR-014 | Image Retention & 72-Hour Permanent Deletion SLA | Confirmed Policy (Infra & Legal Verification Pending) | Privacy / Ops |
| ADR-015 | Strict No-Training Policy on User Images | Confirmed | Privacy / Legal |
| ADR-016 | Private Signed-URL Access Control & Moderation | Confirmed Policy (Moderation Benchmark Pending) | Security |
| ADR-017 | Post-V1 Product Roadmap Priority Order | Confirmed | Roadmap |
| ADR-018 | Mobile-Ready Versioned REST API (`/api/v1/`) | Confirmed | Architecture |
| ADR-019 | Hybrid V1 AI Engine Path (Vertex AI Testing + FASHN VTON v1.5 Benchmark) | Recommended — Pending Governance, License & Benchmark Validation | AI Architecture |
| ADR-020 | India-Resident Storage (`ap-south-1`) & Cross-Border Inference Separation | Recommended — Pending Cost, KMS & Legal Validation | Infrastructure / Privacy |
| ADR-021 | AI-Generated Image Labeling & Provenance Strategy | Proposed Approach — Pending Formal Legal Verification | Compliance / UX |
| ADR-022 | Async CPU Task Queue (`Taskiq + Redis` Behind `JobDispatcher`) | Confirmed Architecture Direction | Backend Architecture |

---

## ADR-001: Target Market & V1 Product Focus
- **Status:** Confirmed (Round 1; Refocused in Stage A Stabilization)
- **Context:** FitMirror has long-term potential for both direct consumers and fashion retailers, but building multi-tenant B2B tooling, monetization systems, and full-catalog try-on in V1 adds complexity before core virtual try-on quality and usability are proven.
- **Options Considered:**
  1. Launch B2C consumer app first focusing purely on accuracy, reliability, and UX, deferring B2B integrations and monetization until core product validation.
  2. Launch B2B embeddable widget/SDK first for e-commerce merchants.
  3. Build B2C monetization and B2B tooling simultaneously in V1.
- **Decision:** Target **B2C individual online shoppers** for V1 (India launch context) and defer B2B retailer integrations and commercial monetization until after the core V1 application is built and validated. Focus V1 MVP strictly on proving: accurate facial identity & body proportion preservation, realistic garment appearance & segmentation, fast outfit switching, save/compare workflows, intuitive responsive UI/UX, and measurable quality, latency, reliability, and operating-cost telemetry.
- **Rationale:** Concentrating V1 on product quality and user experience avoids premature commercial constraints interfering with engineering and model validation.
- **Consequences:** Single-consumer account model in V1 with no payment/subscription/quota subsystems; B2B partner APIs and future monetization remain separately documented in post-V1 considerations.
- **Amendment History:**
  - *Original (Round 1):* Framed V1 MVP around demonstrating commercial viability and unit cost per generation alongside core UX.
  - *Amended (Stage A Stabilization):* Refocused V1 strictly on accuracy, reliability, and user experience, explicitly deferring monetization and commercial unit-cost constraints until after core product validation.

---

## ADR-002: Core Differentiation & Try-On Execution UX
- **Status:** Confirmed (Round 1; Refocused in Stage A)
- **Context:** Diffusion-based virtual try-on is compute-intensive; triggering redundant regeneration on every transient UI change increases wait times and degrades perceived responsiveness.
- **Options Considered:**
  1. Re-upload person photo and run full preprocessing + inference on every garment click.
  2. Cache reusable person representations, require explicit pre-generation confirmation, and cache identical generation outputs.
- **Decision:** Prioritize **realistic identity preservation**, **fast outfit switching**, and **responsive UX** as core differentiators. Users select profile, garment, and supported options **before** confirming generation; meaningful changes trigger a new async generation, with transparent status and failure reporting. Never promise instant switching unless empirical benchmarks prove it.
- **Rationale:** Separating one-time person preprocessing from per-garment inference and caching identical outputs improves repeat-switching speed while avoiding redundant compute.
- **Consequences:** Requires asynchronous job orchestration, status tracking, and deterministic cache keying (`ADR-011`).

---

## ADR-003: Initial-Release Authentication, Unrestricted Accounts & Security Safeguards
- **Status:** Confirmed (Round 1; Amended in Step 3 Corrections, `PQ-006`, and Unrestricted Testing Revision)
- **Context:** Initial V1 development and extensive owner-led multi-account, multi-user testing require low-friction onboarding without OTP, email verification, or OAuth providers, while maintaining strict user data isolation and API abuse protection—without any artificial cap on registered accounts.
- **Options Considered:**
  1. Full commercial auth (email OTP + Google OAuth) in initial V1.
  2. Cap registration at 5 active accounts with database-level enforcement.
  3. Open email/password registration with **no account cap**, strict user isolation, 18+ age gate, and conservative IP-based rate limiting / abuse protection.
- **Decision:**
  - **Confirmed Requirements:**
    - Anyone with access to the application may register using **email and password** (**no OTP**, **no email verification**, **no Google OAuth or Magic Link**, and **no mandatory invite code**).
    - **No maximum account limit / no active-account cap** in V1 (do not enforce a 5-account cap or replace it with another arbitrary account limit; support unrestricted multi-account testing).
    - Maintain strict user-level data isolation across all accounts and restrict access to **adults aged 18+** (`ADR-007`).
  - **Approved Security Controls (`PQ-006`):**
    - Apply **conservative IP-based registration rate limiting** and API abuse protection to throttle malicious bursts without permanently blocking legitimate users on shared IP networks or restricting legitimate multi-account testing.
- **Rationale:** Removes artificial account bottlenecks during development and multi-user testing while retaining essential authentication, isolation, and anti-abuse safeguards.
- **Consequences:** Simplifies PostgreSQL user signup (no serialized 5-user cap lock/trigger needed); retains `user_identities` clean abstraction for optional future auth methods and Redis sliding-window anti-abuse throttling.
- **Amendment History:**
  - *Original (Round 1):* Proposed a maximum of 5 registered accounts with email/password only.
  - *Amended (Step 3 Review & Corrections #2–#3):* Narrowed the limit to 5 *active* accounts (`deleted_at IS NULL`, reopening slots upon deletion) and removed an intermediate invite-code proposal.
  - *Amended (`PQ-006` Approval):* Added approved conservative IP-based registration rate limiting.
  - *Amended (Unrestricted Testing Revision):* **Removed the 5-account restriction completely** (no arbitrary account cap) so extensive multi-account, multi-user, and multi-scenario testing can proceed unhindered while preserving security safeguards.

---

## ADR-004: Personal Photo Upload & Reusable Person Representation
- **Status:** Confirmed (Round 1)
- **Context:** Asking users to upload and re-validate their personal photo for every garment test causes abandonment and repeated preprocessing cost.
- **Options Considered:**
  1. Stateless per-request upload (discard photo and masks after each try-on).
  2. Consent-gated persistent personal photo + cached reusable representation alongside built-in sample demo models.
- **Decision:** Allow users to upload personal photographs after **explicit consent**, persist reusable processed person representations across sessions, and retain built-in sample models for onboarding and demonstrations.
- **Rationale:** Supports fast repeat outfit switching (`ADR-002`) while letting new visitors explore FitMirror immediately via sample models.
- **Consequences:** Requires explicit Rule 5 consent capture, strict private storage, and profile deletion workflows (`ADR-014`).

---

## ADR-005: Garment Input & Cross-Platform URL Import Strategy
- **Status:** Confirmed (Round 1; Validated by `/swarm` Agents 3 & 5)
- **Context:** Users want to test garments from Amazon.in, Flipkart, Myntra, and other stores, yet `/swarm` verified that Amazon PA-API 5.0 is retired (`403`), Amazon Creators API requires 10 referred sales/30 days and **prohibits storing/caching Amazon product images on third-party servers**, Flipkart's self-serve Affiliate API closed in May 2018, and Myntra has no open public product API.
- **Options Considered:**
  1. Depend on automated headless scraping of Amazon.in, Flipkart, and Myntra.
  2. Support direct clothing image uploads + best-effort URL recognition with seamless manual upload fallback and zero scraping dependency.
- **Decision:** Support both direct image upload and shopping product URL import (Amazon, Flipkart, Myntra, others), **always** providing manual garment image upload as fallback whenever automated extraction is unavailable or fails. Never make FitMirror dependent on website scraping; evaluate future official retailer partnerships/feeds separately.
- **Rationale:** Protects service reliability, avoids anti-bot CAPTCHA breakages, and eliminates India IT Act §43/§66, ToS, and copyright exposure from scraping.
- **Consequences:** V1 URL import parses store/product metadata and fast-falls back to user-supplied image/screenshot upload; any permitted external image fetch requires strict SSRF IP-pinning.

---

## ADR-006: Phase 2 Documentation Boundary
- **Status:** Confirmed (Round 1)
- **Context:** Phase 1 interactive React/Vite prototype exists at `E:/dp/projects/fitcheck/`.
- **Options Considered:**
  1. Co-mingle Phase 2 specs with prototype edits.
  2. Isolate all Phase 2 specifications under `E:/dp/projects/fitcheck/docs/` with zero prototype code changes.
- **Decision:** Author all ten Phase 2 specification documents exclusively inside `E:/dp/projects/fitcheck/docs/`, leaving all Phase 1 frontend files, application code, and dependencies untouched until Phase 3 approval.
- **Rationale:** Preserves the reviewed Phase 1 prototype as a clean baseline while completing full architectural and legal due diligence.
- **Consequences:** Phase 1 prototype remains read-only throughout Phase 2.

---

## ADR-007: Person Representation Rules, Self-Only Testing & 18+ Gate
- **Status:** Confirmed Direction — Pending Legal & Gate Validation (Round 2; Amended in Step 3 Review #4)
- **Context:** Unconstrained uploads (sitting, crossed arms, side profiles, poor lighting) produce severe VTON artifacts. Preliminary legal research also flagged potential under-18 parental-consent duties (under India DPDP Rules, 2025 Rule 10) and third-party non-consensual portrait exposure without formal legal sign-off (`LQ-002`, `LQ-003`).
- **Options Considered:**
  1. Multi-photo 3D/multi-angle capture + allow third-party portraits + allow all ages in testing.
  2. Single clear front-facing standing photo, self-portraits only, adults 18+ only in initial testing, and distinct upper-body vs. full-body profile types.
- **Decision:**
  - Require **one clear, front-facing, standing photograph** per personal profile (arms slightly away from torso; face and target body area visible). Accept mirror selfies only if pose/visibility/quality checks pass; reject crossed arms, sitting, heavy occlusions, blur, or steep angles with actionable feedback.
  - Support **upper-body** and **full-body** profile types separately; never hallucinate missing body anatomy; only enable categories compatible with the profile's framing.
  - Allow users to maintain multiple named profiles **solely of themselves** during initial V1 testing; restrict registration and usage to **adults aged 18+**.
  - **Defer** uploading photographs of partners, friends, or family members until dedicated consent, authorization, and grievance-handling workflows are built and Indian legal requirements are externally verified (`LQ-003`).
- **Rationale:** Minimizes early legal exposure (pending formal counsel verification of DPDP Rules 2025 & IT Rules 2026) while maximizing VTON reliability from clean single-photo inputs.
- **Consequences:** Requires 18+ age declaration at signup, automated pose/visibility/occlusion/blur gates before GPU inference, and an explicit UI/policy restriction against third-party photos during V1 testing.
- **Amendment History:**
  - *Original (Round 2):* Proposed allowing named profiles for other individuals (partners/friends/family) with consent attestation in V1.
  - *Amended (Step 3 Review #4):* Restricted V1 testing to **adults 18+ and self-portraits only**, deferring third-party portrait support pending consent/grievance workflows and legal review.

---

## ADR-008: V1 Upper-Body Scope & Garment Intelligence Pipeline
- **Status:** Confirmed Product Scope — Pending Preprocessing Benchmark (Round 2)
- **Context:** Multi-category try-on (outerwear, trousers, full outfits) raises occlusion, boundary, and layering errors that degrade baseline quality.
- **Options Considered:**
  1. Launch with upper-body + lower-body + outerwear simultaneously.
  2. Launch V1 with **upper-body tops only**, deferring jackets, blazers, and bottoms until benchmark reliability is proven.
- **Decision:**
  - **V1 Supported Try-On Categories (Option 1):** **T-shirts, Shirts, Polo shirts, and Sweatshirts** only. Jackets, blazers, trousers, jeans, and other categories remain deferred.
  - Automatically predict garment category and attributes (color, sleeve length, pattern) and require **user confirmation / manual correction** prior to preprocessing.
  - On model-worn or cluttered product images: run automatic segmentation + quality checks, ask users to confirm ambiguous extractions, fall back to manual upload if needed, and reject images where the target garment cannot be cleanly isolated (never merge secondary items/accessories).
  - Allow usable **unsupported garment categories** to be saved in the user's wardrobe clearly labeled **Unavailable for virtual try-on**; reject blurry/unusable uploads.
- **Rationale:** Focuses V1 validation on the highest-reliability garment class while still honoring users' saved-wardrobe expectations.
- **Consequences:** Requires confidence-scored segmentation (`Grounded-SAM-2` + `BiRefNet`), attribute classification (`Florence-2` / `SigLIP 2`), and explicit `is_tryon_supported` gating in backend/UI.

---

## ADR-009: V1 Single-Garment Customization & Staged Development Sequence
- **Status:** Confirmed Product Scope — Pending VTON Benchmark (Round 2)
- **Context:** `/swarm` Agent 2 confirmed that single-pass VTON models condition on a fixed 2D garment reference and cannot reliably fold sleeves, tuck/untuck hems, or unfasten buttoned blazers without multi-stage editing or geometric controls that double cost/latency.
- **Options Considered:**
  1. Build sleeve folding, tucking, blazer states, and multi-garment layering in V1.
  2. Focus V1 on single upper-body garment swap + switching + save/compare, following a 6-stage sequence.
- **Decision:** Limit V1 to **single upper-body garment replacement, garment switching, and saving/comparing looks**. Defer sleeve length/folding, tucked/untucked states, blazer open/closed/buttoned states, multi-garment layering, and simultaneous upper+lower swap. Follow the 6-stage progression: (1) Reliable single upper-body replacement → (2) Identity preservation → (3) Fast garment switching → (4) Lower-body support → (5) Multi-garment combinations → (6) Advanced outfit customization.
- **Rationale:** Protects quality/distortion baseline in V1 and avoids unnecessary generation latency until multi-layer/state-editing pipelines are benchmarked.
- **Consequences:** V1 schema stores forward-compatible `garment_slots` and `customization_hash` without exposing unsupported controls in live V1 inference.
- **Amendment History:**
  - *Original (Round 2):* Included GPU cost escalation alongside distortion risk in rationale.
  - *Amended (Stage A Stabilization):* Centered rationale on visual quality, distortion avoidance, and latency until multi-layer/state-editing pipelines pass empirical benchmarking.

---

## ADR-010: AI Quality, `768×1024` Resolution, Latency & Fidelity Hierarchy
- **Status:** Proposed Targets — Benchmark-Dependent (Round 3; Clarified in Stage A Review)
- **Context:** Output resolution, latency, VRAM, and detail fidelity are tightly coupled in diffusion models and remain unverified on FitMirror's actual test corpus.
- **Options Considered:**
  1. Target 1024px+ / <5s real-time SLA regardless of feasibility.
  2. Set `768×1024` initial resolution, `10–20s` normal latency (`<15s` preferred, `90s` timeout), and a strict fidelity hierarchy as **proposed benchmark-dependent targets**.
- **Decision (Proposed / Benchmark-Dependent Targets — Not Verified Guarantees):**
  - **Proposed Initial Resolution:** `768 × 1024` preserving original aspect ratio; higher resolution deferred pending empirical quality/VRAM benchmarks.
  - **Proposed Latency & Timeout Targets:** `< 15 s` preferred, `10–20 s` normal target, `90 s` proposed hard timeout with live job status and retry UI. All values require empirical testing (`TQ-009A`, `TQ-009B`).
  - **Fidelity Priority Order:** (1) User facial identity → (2) Body shape and proportions → (3) Skin tone → (4) Overall garment appearance → (5) Small garment details (logos, buttons, micro-patterns). Significant identity/proportion distortion counts as an unsuccessful result; micro-text/logos are best-effort, not guaranteed.
  - **Reliability Separation:** API uptime, external AI provider availability, and successful generation rate are tracked as separate provisional metrics (`NFR-AVAIL-001`).
- **Rationale:** Aligns product expectations with realistic diffusion inference speeds and places user identity and proportions strictly ahead of secondary garment micro-details.
- **Consequences:** Vertex AI `virtual-try-on-001` supports `768×1024` natively (third-party benchmark ~11–12.5s + unverified Mumbai→Singapore E2E RTT); `FASHN VTON v1.5` (`576×864` native) requires empirical `768×1024` sharpness, latency, and identity evaluation before any production cutover.

---

## ADR-011: Generation Caching, Auto-Retry & Reliability Policy
- **Status:** Confirmed Policy — Benchmark & Implementation Validation Pending (Round 3; Amended in Stage A)
- **Context:** Re-running GPU inference for identical `(profile, garment)` inputs adds unnecessary wait time, while transient worker or provider failures must never penalize users or disrupt their experience.
- **Options Considered:**
  1. Re-run inference on every request without caching or retries.
  2. Deterministic output caching + explicit manual Regenerate + 1 proposed automatic technical retry + zero user penalty on failure.
- **Decision:** Cache successful results keyed by `(person_repr_id, garment_id, customization_hash, model_version, generation_settings)` and reuse cached outputs freely. Provide a manual **Regenerate** option to bypass cache whenever users want a fresh sample. Propose **1 automatic retry** for transient technical failures (subject to timeout/latency tuning during testing); technical failures and timeouts must never penalize users or count as completed outputs. Persist full job status and history.
- **Rationale:** Improves switching speed via cache hits, protects user trust during transient failures, and prevents stale renders across model upgrades.
- **Consequences:** Requires idempotent job keys, `force_regenerate` flag, clean async state transitions (`queued → processing → succeeded / failed / timed_out`), and dead-letter error tracking. No credit-ledger or quota-rollback subsystem is included in V1.
- **Amendment History:**
  - *Original (Round 3):* Included credit-protection language and a proposed atomic quota reservation/rollback ledger for future billing.
  - *Amended (Stage A Stabilization):* Removed credit-ledger and quota-rollback subsystems completely from V1 scope (`ADR-012`), retaining caching, manual regeneration, proposed 1× technical retry, and zero user penalty on failures.

---

## ADR-012: Unrestricted V1 Usage & Deferred Commercialization Policy
- **Status:** Confirmed V1 Policy (Round 3; Amended in Step 3, Stage A Stabilization & Unrestricted Revision)
- **Context:** Building and thoroughly testing an accurate, reliable, and intuitive virtual try-on application comes first. Any account caps, generation quotas, credit systems, payment requirements, or subscription tiers interfere with development and multi-scenario testing.
- **Options Considered:**
  1. Enforce daily/monthly/total generation limits, account caps, or credit/billing hooks in V1.
  2. Guarantee **unlimited generations and unrestricted accounts** in V1, remove all quotas, credit systems, and payment/subscription requirements from active V1 scope, and keep future commercial features strictly disabled/deferred.
- **Decision:**
  - **Confirmed V1 Policy:**
    - **No account cap** (`ADR-003` amended): multiple registered accounts and multiple profiles per account are fully supported.
    - **Generations per user: Unlimited** (no daily, monthly, or total generation limits; no per-user usage restrictions).
    - **No payment or subscription system** in V1.
    - **No credit system, credit deduction, reservation, or rollback mechanism** in V1.
    - **Manual regeneration**, **cached-result reuse**, and **concurrent / repeated generation testing** remain available freely.
    - **Technical failures and timeouts** must never penalize users.
    - **Administrative GPU/API spending alerts and infrastructure monitoring** remain enabled strictly for operational visibility, not as user-facing restrictions.
  - **FUTURE COMMERCIAL FEATURES — DISABLED / DEFERRED:**
    - Any future commercial controls (Freemium tiers, monthly subscriptions, credit packs, usage quotas, billing/payment workflows, or account caps) remain **inactive, unimplemented, and non-mandatory** for V1 architecture until explicitly authorized by the product owner after core V1 development and testing.
- **Rationale:** Keeps V1 engineering, database schema, APIs, and UX laser-focused on identity preservation, garment fidelity, reliability, and unrestricted testing.
- **Consequences:** Zero quota, credit, payment, or subscription tables/endpoints in V1 (`DATABASE_SCHEMA.md` and `API_SPECIFICATION.md` remain focused exclusively on core try-on workflows).
- **Amendment History:**
  - *Original (Round 3):* Proposed a 5 successful generations/user/day testing limit and Freemium/Pro/Credit-Pack subsystem readiness.
  - *Amended (Step 3 Correction #1):* Replaced the 5/day cap with **unlimited generations** for the 5 active test users.
  - *Amended (Stage A Stabilization):* Removed disabled quota/credit ledger scaffolding and commercial pricing mechanics from active V1 scope entirely, keeping monetization strictly deferred.
  - *Amended (Unrestricted Testing Revision):* Removed the 5-active-account cap reference as well (`ADR-003`) and grouped all future commercial concepts strictly under **FUTURE COMMERCIAL FEATURES — DISABLED / DEFERRED**.

---

## ADR-013: Quality-First Infrastructure Sizing, Capacity & Cost Monitoring
- **Status:** Planning Assumptions — Pending Cost & Capacity Verification (Round 3; Amended in Step 3 & Stage A)
- **Context:** Treating an estimated monthly figure (such as `$100/month`) as a hard architectural restriction risks forcing cold-start penalties, lower-quality models, or premature service cutoffs. Quality, reliability, and user experience take priority while keeping realistic operating costs visible.
- **Options Considered:**
  1. Constrain V1 architecture strictly to hard `$100/mo` testing and `$300–$1,000/mo` budget ceilings with automatic cutoffs.
  2. Size infrastructure for quality, reliability, and independent AI worker scalability without hard budget restrictions, while running cost monitoring and administrative billing alerts.
- **Decision:**
  - **Budget & Monitoring Policy (No Hard Budget Restrictions):**
    - **Remove** the previous `$100/month` target (and `$300–$1,000/month` ceilings) as hard architectural restrictions.
    - **Enable** cost monitoring, usage telemetry, and administrative GPU/API spending alerts.
    - **Never** impose user-facing generation limits, daily/total quotas, or automatic generation shutdown based solely on reaching an estimated budget target.
    - Any emergency infrastructure shutdown must be an explicitly documented operational safeguard (e.g., runaway loop protection), never a user generation quota.
  - **Capacity & Scalability Planning Assumptions (Not Guaranteed Forecasts):**
    - **V1 Testing & Multi-Account Usage:** Unrestricted registered accounts, multiple profiles per account, repeated/concurrent generations, and extensive quality/latency/failure-recovery testing.
    - **Scalability Baseline:** Architecture supports `500–2,000 MAU`, `~500 daily generations`, and `5–10 concurrent jobs` via independently scalable AI workers without re-architecture. Queue backpressure thresholds remain **configurable** and calibrated from empirical capacity evidence rather than arbitrary fixed thresholds.
- **Rationale:** Ensures infrastructure choices optimize for identity fidelity, `10–20s` latency targets, and reliability while maintaining full transparency into actual operating costs.
- **Consequences:** `TECHNOLOGY_DECISIONS.md` documents realistic Low / Expected / High operating cost scenarios strictly for informational monitoring rather than pass/fail architecture gates.
- **Amendment History:**
  - *Original (Round 3):* Stated a `<$100/mo` strict spend cap during testing and `$300–$1,000/mo` early commercial budget targets.
  - *Amended (Step 3 Final Correction):* Clarified `<$100/mo` was a target with admin alerts and no automatic generation shutdown.
  - *Amended (Stage A Stabilization):* Removed `$100/mo` and `$300–$1,000/mo` as architectural restrictions/targets completely, prioritizing quality, reliability, and configurable evidence-based backpressure.

---

## ADR-014: Image Retention & 72-Hour Permanent Deletion SLA
- **Status:** Confirmed Policy — Pending Infrastructure & Legal Verification (Round 4; Clarified in Stage A)
- **Context:** Personal portraits and representations require disciplined lifecycle hygiene, while `/swarm` Agents 3, 4, and 5 identified object versioning, unsaved-to-saved promotion bugs, and PostgreSQL PITR snapshot retention as critical engineering boundaries for a 72-hour deletion SLA.
- **Options Considered:**
  1. Indefinite retention of all previews and logs; soft-delete only.
  2. Tiered retention with 7-day auto-expiry on unsaved previews, immediate temp purge, and 72-hour permanent deletion SLA across all storage layers with transparent backup disclosure.
- **Decision:**
  - **Retention Rules:** Retain original photos, processed representations/masks, saved try-on results, and saved wardrobe items until user deletion; auto-delete **unsaved generated previews after 7 days**; delete temporary processing files immediately after job completion.
  - **Five-Layer Deletion Clarification (72h Operational Target):**
    1. **Primary Object Storage (S3):** Immediately block signed-URL issuance on deletion request and queue hard `DeleteObject` across originals, representations, masks, and cached renders within 72 hours.
    2. **Object Versions & Incomplete Uploads:** Disable bucket versioning on portrait/cache buckets (or enforce `<= 24h` noncurrent-version and incomplete-multipart expiration rules) so old object bytes cannot persist past deletion.
    3. **Primary Database Records:** Soft-revoke (`deleted_at`) at `T=0`, followed by cascading hard deletion of profile/garment/job/outfit PII rows within 72 hours; retain only minimal non-PII deletion verification records and operational security logs (potential 1-year log-retention overlap under DPDP Rule 6(1)(e) requires external legal verification `LQ-002`).
    4. **Database Backups / PITR Snapshots:** Because PostgreSQL PITR/WAL snapshots cannot safely purge individual historical rows within 72 hours, raw image bytes/tensors are **never** stored in PostgreSQL, and exact backup expiry windows must be explicitly disclosed rather than promising instant physical erasure from immutable backups.
    5. **Encryption Keys (Proposed Evaluation `TQ-013`):** Evaluate per-profile KMS DEK envelope encryption ("crypto-shredding") so destroying a profile's DEK within 72 hours renders any remaining encrypted PII/object-key references in backups unreadable—subject to engineering feasibility validation.
- **Rationale:** Balances strict erasure commitments with honest distributed-storage and database-recovery engineering, while keeping legal interpretations open for counsel sign-off (`LQ-002`).
- **Consequences:** Saving an unsaved preview requires physically copying/promoting the S3 object from `unsaved/` to `saved/` before clearing `expires_at`; requires a scheduled 72h deletion reconciliation worker.

---

## ADR-015: Strict No-Training Policy on User Images
- **Status:** Confirmed (Round 4)
- **Context:** Consumer trust and DPDP purpose limitation require strict assurance that shopper photos are never harvested into model datasets.
- **Options Considered:**
  1. Opt-out training clause or free community inference endpoints.
  2. Strict unconditional zero-training policy across internal models and third-party providers.
- **Decision:** **Never** use users' uploaded personal photographs or generated try-on images to train or fine-tune AI models (no automatic training, no hidden consent, no sharing with external providers permitted to train). Use only appropriately licensed models and datasets.
- **Rationale:** Protects consumer trust, simplifies DPDP consent notices, and enforces strict legal hygiene (`ADR-019`).
- **Consequences:** Bans free/consumer AI demos; requires verified GCP Vertex AI paid-tier zero-training governance before processing real photos and commercial-safe open weights (`Apache-2.0`/`MIT`).

---

## ADR-016: Private Signed-URL Access Control & Moderation
- **Status:** Confirmed Policy — Pending Moderation Benchmark (Round 4)
- **Context:** Personal portraits and AI try-on images must never leak via guessable/public URLs or be abused for NSFW/non-consensual imagery.
- **Options Considered:**
  1. Public CDN URLs with obscurity-based paths.
  2. Private S3 buckets + short-lived signed URLs + strict ownership checks + pre/post moderation.
- **Decision:** Keep all personal photos and generated images strictly private behind backend user-level authorization and **short-lived signed URLs** (`Cache-Control: private, no-store`, never permanent public URLs). Validate and moderate both uploaded images and generated outputs to reject prohibited, abusive, or non-consensual content with clear user error messages.
- **Rationale:** Mitigates unauthorized asset access, hotlinking, and NCII/deepfake abuse.
- **Consequences:** APIs return short-lived signed URLs with `expires_at`; upload worker must sanitize via decode+re-encode and run self-hosted `Apache-2.0` safety classifiers.

---

## ADR-017: Post-V1 Product Roadmap Priority Order
- **Status:** Confirmed (Round 4)
- **Context:** Clear sequencing prevents scope creep during V1 while guiding future architecture readiness.
- **Options Considered:**
  1. Ad-hoc post-V1 expansion.
  2. Fixed 7-item priority roadmap.
- **Decision:** Execute post-V1 capabilities in priority order: (1) Mobile app (Android & iOS) → (2) Lower-body & multi-garment layering → (3) Advanced outfit customization → (4) Shopping platform integrations & retailer partnerships → (5) Size & fit recommendations → (6) Social sharing & collaborative lookbooks → (7) Live camera/video virtual try-on (treated as a separate advanced AI R&D track).
- **Rationale:** Matches commercial demand (mobile-first Indian shoppers) with incremental AI risk.
- **Consequences:** V1 API and DB schemas must accommodate mobile clients and multi-slot garments without implementing those features in V1.

---

## ADR-018: Mobile-Ready Versioned REST API (`/api/v1/`)
- **Status:** Confirmed (Round 4)
- **Context:** Priority #1 post-V1 (`ADR-017`) is native/cross-platform mobile apps on Android and iOS.
- **Options Considered:**
  1. Web-specific cookie/BFF routes coupled to React state.
  2. Client-agnostic, versioned REST API under `/api/v1/`.
- **Decision:** Design V1 backend API under `/api/v1/` with frontend/backend independence, token-based auth (JWT access + rotating refresh tokens), uniform error envelopes, cursor pagination, `Idempotency-Key` support, and async job status endpoints—without building the mobile app in V1.
- **Rationale:** Eliminates backend rewrites when Priority #1 mobile development begins.
- **Consequences:** Requires consistent API contracts, OpenAPI spec discipline, and decoupled domain services.

---

## ADR-019: Hybrid V1 AI Engine Path (Vertex AI Testing + `FASHN VTON v1.5` Benchmark)
- **Status:** Recommended — Pending Governance, License & Benchmark Validation (Step 3 Decision #1; Amended in Stage A)
- **Context:** `/swarm` Agent 2 verified that `CatVTON`, `IDM-VTON`, `OOTDiffusion`, and `Leffa` carry `CC BY-NC*` weights and/or `VITON-HD`/`DressCode` non-commercial dataset restrictions. Meanwhile, Google Vertex AI `virtual-try-on-001` provides native `768×1024` in Singapore (`asia-southeast1`) with zero cold starts—but has a verified **March 15, 2027 retirement date**—while `FASHN VTON v1.5` (`Apache-2.0`, proprietary dataset, `segmentation_free=True`) offers pixel-space quality and full deployment control if `fashn-human-parser` (NVIDIA SegFormer NC) is stripped and `768×1024` quality passes benchmarking.
- **Options Considered:**
  1. Self-host `FASHN VTON v1.5` immediately from Day 1 of testing.
  2. Start V1 testing on Vertex AI `virtual-try-on-001` (`asia-southeast1`) behind a `TryOnProvider` abstraction while running a parallel `FASHN VTON v1.5` L4/A10G benchmark spike focused on quality, identity preservation, and latency.
- **Decision:** Adopt **Option 2 (Hybrid)** as the recommended path subject to empirical benchmarking and governance verification, paired with an `Apache-2.0`/`MIT` auxiliary stack (`DWPose ONNX`, `MediaPipe`, `OpenCV YuNet`, `BiRefNet`, `Grounded-SAM-2`, `Florence-2`, `Marqo`/`Falconsai` NSFW — each pending `TQ-004` transitive dependency audit) and strict exclusion of all `CC BY-NC*` and `AGPL-3.0` (`NudeNet`, `Ultralytics YOLO`) dependencies. Verify Vertex AI Singapore CDPA zero-training/retention terms (`TQ-009A`) before processing real user photos.
- **Rationale:** De-risks initial V1 latency and cold starts immediately, preserves strict identity/proportion fidelity, and ensures technical independence ahead of `virtual-try-on-001`'s March 15, 2027 retirement.
- **Consequences:** Requires `TryOnProvider` adapter interface, parallel Phase 3 benchmark milestone evaluating quality/latency/VRAM/cost, and strict CI license-audit checks (ensuring `fashn-human-parser` is excluded via `--no-deps` or custom packaging).
- **Amendment History:**
  - *Original (Step 3 Decision #1):* Positioned `FASHN VTON v1.5` benchmark primarily around commercial unit-cost optimization.
  - *Amended (Stage A Stabilization):* Reclassified explicitly as `Recommended — Pending Governance, License & Benchmark Validation`, centering cutover criteria on identity preservation, body proportions, garment fidelity, latency, and avoiding Vertex AI's March 15, 2027 retirement.

---

## ADR-020: India-Resident Storage (`ap-south-1`) & Cross-Border Inference Separation
- **Status:** Recommended — Pending Cost, KMS & Legal Validation (Step 3 Decision #6; Clarified in Stage A)
- **Context:** Keeping persistent portraits and metadata inside India aligns with anticipated data-residency expectations, whereas Vertex AI `virtual-try-on-001` runs in Singapore (`asia-southeast1`) rather than Mumbai. However, final residency/cross-border legal sufficiency and KMS costs remain unverified (`LQ-002`, `TQ-010`, `TQ-013`).
- **Options Considered:**
  1. Store all objects on global/APAC-hinted storage (Cloudflare R2 `apac`) alongside US/EU serverless GPUs.
  2. Recommend primary objects, database, and API tier in **AWS Mumbai (`ap-south-1`)** while explicitly documenting ephemeral cross-border inference in **Singapore (`asia-southeast1`)**.
- **Decision:** Recommend **AWS S3 `ap-south-1` (Mumbai)** (private buckets, short-lived signed URLs) and Mumbai-hosted PostgreSQL/Redis/FastAPI as the preferred initial deployment region, **subject to live cost (`TQ-010`), KMS feasibility (`TQ-013`), and DPDP legal verification (`LQ-002`)** (not a rigid lock if verified constraints justify adjustment). Evaluate per-profile KMS DEK encryption for crypto-shredding; explicitly distinguish persistent storage location from ephemeral Singapore Vertex AI inference in consent notices.
- **Rationale:** Targets verifiable single-country storage residency while keeping cross-border inference transparent pending external legal review.
- **Consequences:** Slightly higher S3 egress beyond 100 GB/mo free tier compared to R2 (estimated, pending `TQ-010`); requires explicit Singapore disclosure in user consent UI.

---

## ADR-021: AI-Generated Image Labeling & Provenance Strategy
- **Status:** Proposed Approach — Pending Formal Legal Verification of `G.S.R. 120(E)` (Step 3 Decision #5; Clarified in Stage A)
- **Context:** Preliminary regulatory research identified India MeitY's IT Amendment Rules, 2026 (`G.S.R. 120(E)`, notified Feb 10, 2026, effective Feb 20, 2026) regarding Synthetically Generated Information (SGI) labeling and provenance metadata. Legal applicability to private authenticated B2C try-on previews remains unverified by counsel (`LQ-001`).
- **Options Considered:**
  1. Omit all labels and metadata everywhere.
  2. Visually clean private in-app previews (with UI badge) + provenance metadata & context-appropriate labeling on downloads/exports/public shares, subject to formal legal verification.
- **Decision:** Display an **`AI-Generated Preview`** badge in the UI for private in-app previews; evaluate embedding machine-readable provenance metadata (**C2PA JUMBF + IPTC `DigitalSourceType`** *after* final encoding per `TQ-015`) and visible labeling on downloaded/exported images where legally required; include visible AI-generated disclosure on any future publicly shared images. Treat all regulatory interpretations of `G.S.R. 120(E)` as **preliminary and unverified** until Indian legal counsel reviews the official Gazette rules (`LQ-001`).
- **Rationale:** Respects clean in-app try-on aesthetics while preparing C2PA/IPTC technical readiness without asserting unverified legal conclusions.
- **Consequences:** Requires post-compression C2PA signing verification (`TQ-015`) and external legal sign-off (`LQ-001`) before commercial/public launch.

---

## ADR-022: Async CPU Task Queue (`Taskiq + Redis` Behind `JobDispatcher`)
- **Status:** Confirmed Architecture Direction (Step 3 Decision #7)
- **Context:** `/swarm` Agent 3 verified `arq` is in maintenance-only mode (GitHub #510), whereas Celery imposes sync/async bridging friction against FastAPI's native `asyncio` + `asyncpg` stack.
- **Options Considered:**
  1. `arq` + Redis.
  2. `Celery` + Redis directly coupled to domain logic.
  3. `Taskiq` + Redis behind an internal `JobDispatcher` abstraction, decoupled from independently scalable GPU workers.
- **Decision:** Adopt **Taskiq + Redis** behind an internal **`JobDispatcher`** port/interface for async CPU/I/O tasks (upload validation/sanitization, URL fallback metadata, Vertex AI HTTP dispatch, C2PA signing, 72h deletion worker), keeping GPU inference workers independently scalable and preserving a clean swap path to Celery if future DAG workflows require it.
- **Rationale:** Native `asyncio` compatibility with FastAPI/SQLAlchemy 2.0, active maintenance, and zero lock-in to queue internals.
- **Consequences:** Domain services call `JobDispatcher.enqueue_*()` rather than Taskiq decorators directly.
