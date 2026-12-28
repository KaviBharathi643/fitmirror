# FitMirror — Open Questions & Unresolved Decisions (`OPEN_QUESTIONS.md`)

> **Status:** Stage A Final Stabilization Complete (Four discovery interview rounds completed | `/swarm` research completed | All unresolved legal, licensing, benchmarking, and SLO questions explicitly preserved | Pending review & approval before Stage B).

---

## Part A — Resolved Discovery & Policy Decisions

| ID | Topic | Final Resolution | ADR Ref |
| :--- | :--- | :--- | :--- |
| **OQ-001** | Person Photo Rules | Single clear front-facing standing photo; upper/full-body profile types; mirror selfies gated by pose/visibility/blur checks; no hallucinated anatomy. | ADR-007 |
| **OQ-002** | Multi-Profile Scope | Multiple named personal profiles supported for user's **own** photos in V1 testing; third-party portraits deferred. | ADR-007 |
| **OQ-003** | V1 Garment Scope | Upper-body tops only (**T-shirts, Shirts, Polo shirts, Sweatshirts**); jackets, blazers, bottoms deferred. | ADR-008 |
| **OQ-004** | Model-Worn Extraction | Automatic segmentation + quality validation + user confirmation on ambiguous extractions + manual upload fallback; unsupported usable garments saved to wardrobe as try-on disabled. | ADR-008 |
| **OQ-005** | V1 Customization Scope | Single upper-body garment swap, switching, and save/compare only in V1; sleeve folding, tucking, blazer states, layering, and multi-garment swaps deferred. | ADR-009 |
| **OQ-006** | AI Quality & Latency | Proposed targets: `768×1024`; `<15s` preferred / `10–20s` normal / `90s` timeout; priority: Face > Proportions > Skin Tone > Garment > Small Details; deterministic cache + proposed 1× auto-retry + zero user penalty on failure (all latency/quality values subject to empirical benchmarking). | ADR-010, ADR-011 |
| **OQ-007** | Product Focus & Deferred Commercialization | Active V1 prioritizes accuracy, reliability, and UX (India launch context). Monetization, pricing, subscriptions, and quotas are **deferred** until core product validation (`500–2,000 MAU`, `~500/day`, `5–10` concurrent retained as scalability assumptions). | ADR-001, ADR-012, ADR-013 |
| **OQ-008** | Retention, Deletion & No-Training | Retain photos/representations/saved items until user deletion; 7-day expiry on unsaved previews; immediate temp purge; 72h permanent deletion SLA w/ backup disclosure; strict no-training guarantee. | ADR-014, ADR-015, ADR-016 |
| **OQ-009** | Post-V1 Priorities & API | Priority: Mobile → Bottoms/Layering → Customization → Retailer Integrations → Sizing → Social → Video R&D. V1 REST API under `/api/v1/` is mobile-ready. | ADR-017, ADR-018 |
| **OQ-010** | Testing Generation Policy & Monitoring | **Maximum 5 active accounts**; **unlimited generations per user** (no daily, monthly, or total limit); no payment/subscription/credit deduction; manual regeneration & caching enabled; technical failures never penalize users; cost monitoring & admin alerts enabled with **no hard budget cap** and **no automatic generation shutdown**. | ADR-012, ADR-013 |
| **OQ-011** | 5-User Slot Reclamation | Limit applies strictly to **active** accounts (`deleted_at IS NULL`); deleting an account reopens its registration slot when `<5` active accounts remain. | ADR-003 |
| **OQ-012** | Open Registration (No Invite Code) | Anyone with access to the testing app may register until 5 active accounts exist; no mandatory shared invite code. | ADR-003 |
| **PQ-006** | IP-Based Registration Rate Limit | **Approved:** Conservative IP-based throttling against suspicious signup bursts without permanently blocking shared IP users; atomic 5-active-account DB lock remains authoritative. | ADR-003 |

---

## Part B — Unresolved Questions Requiring External Verification or Empirical Benchmarking

### 1. Legal & Regulatory Verification (External Indian Counsel Review Required)

| ID | Question / Risk Area | Owner | Blocking Phase | Validation Requirement |
| :--- | :--- | :--- | :--- | :--- |
| **LQ-001** | **IT Amendment Rules, 2026 (`G.S.R. 120(E)` — Preliminary Finding, Unverified by Counsel):** Verify official Gazette applicability and effective obligations (`Rule 2(1)(wa)` SGI definition, prominent labeling, metadata/provenance, expedited takedowns) and determine whether authenticated, unshared B2C virtual try-on previews require baked-in pixel labels or only upon download/export/public share. | Product Owner + Indian Tech Counsel | **Before Production / Commercial Launch** (Advisory check before Testing) | Formal written Indian legal opinion reviewing `G.S.R. 120(E)` official text and approving `SECURITY_AND_PRIVACY.md` labeling rules. |
| **LQ-002** | **DPDP Act, 2023 & DPDP Rules, 2025 (`G.S.R. 846(E)` — Preliminary Finding, Unverified by Counsel):** Verify commencement schedule, exact consent-notice wording for Singapore Vertex AI inference & India storage, whether operational security log retention (flagged as 1-year under Rule 6(1)(e) in `/swarm` research) accepts pseudonymous deletion audit tombstones alongside 72h primary purge, and legal adequacy of 18+ self-declaration. | Product Owner + Indian Privacy Counsel | **Before Real User Photo Testing & Production Launch** | Formal legal audit of Gazette `G.S.R. 846(E)` provisions + approved Privacy Notice, Deletion Disclosure, and Consent copy. |
| **LQ-003** | **Third-Party Portrait Deferral & Future Consent (`ADR-007`):** What verifiable consent, authorization, and NCII grievance-redressal controls are legally required before lifting the V1 self-portrait-only restriction post-testing? | Product Owner + Legal Counsel | **Post-V1 (Before Third-Party Profiles)** | Legal compliance checklist covering DPDP consent + IT Rules 2026 rapid takedowns. |
| **LQ-004** | **E-Commerce URL Import Boundaries (`ADR-005`):** Confirm copyright/ToS boundaries when users paste Amazon.in/Flipkart/Myntra URLs as outbound references while manually uploading garment screenshots, and establish requirements for future direct merchant/affiliate agreements (given Amazon Creators API prohibits storing Amazon images on S3). | Product Owner + Legal Counsel | **Before Commercial Launch / Partner Integrations** | Legal review of user-supplied reference workflow vs. partner catalog agreements. |

---

### 2. AI Model Licensing, Packaging & Governance Validation

| ID | Question / Validation Item | Owner | Blocking Phase | Validation Requirement |
| :--- | :--- | :--- | :--- | :--- |
| **TQ-004** | **Transitive License & Dataset Provenance Audit:** Confirm clean commercial compliance across code, weights, and transitive pip packages for `FASHN VTON v1.5` (explicitly excluding `fashn-human-parser` / NVIDIA SegFormer NC), `DWPose ONNX`, `MediaPipe`, `OpenCV YuNet`, `BiRefNet`, `Grounded-SAM-2`, `Florence-2`, `SigLIP 2`, and `Marqo`/`Falconsai` NSFW detectors. Also verify whether any secondary preprocessing checkpoints carry academic dataset terms conflicting with `ADR-015`. | AI Engineering Lead | **Before Phase 3 Self-Hosted Packaging** | Automated license SBOM check + manual inspection of upstream HF model cards and `LICENSE` files in container build. |
| **TQ-009A** | **Google Vertex AI `virtual-try-on-001` Governance & Retirement Plan:** Verify GCP Cloud Data Processing Addendum (CDPA) zero-training/no-retention behavior in `asia-southeast1` (Singapore), actual Mumbai→Singapore end-to-end API latency, and exact cutover plan ahead of Google's **March 15, 2027** deprecation/retirement date. | Backend / Cloud Lead | **Before 5-User Real-Photo Testing** | Signed/verified GCP project DPA configuration check + 20-sample latency test from Mumbai client/API. |
| **TQ-009B** | **`FASHN VTON v1.5` Empirical Benchmark Spike:** Measure actual L4 vs. A10G VRAM, cold-start restore time, warm latency, facial identity preservation, body proportion accuracy, and garment fidelity at `768×1024` (3:4) vs. native `576×864` (2:3) with `segmentation_free=True` and `fashn-human-parser` uninstalled. | AI Engineering Lead | **Parallel During Testing (Before Production Scaling)** | Benchmark report comparing `FASHN VTON v1.5` vs. Vertex AI across >=50 diverse Indian outfits & mirror selfies. |
| **TQ-006** | **Mirror-Selfie Pose & Occlusion Threshold Tuning:** Calibrate MediaPipe/DWPose/YuNet heuristics so clean side-hand mirror selfies pass while chest/collar phone occlusions, crossed arms, and blurry shots reject reliably. | AI Engineering Lead | **Phase 3 Upload Gate Milestone** | Precision/recall validation on test image corpus before opening to 5 testing users. |
| **TQ-007** | **Model-Worn Garment Isolation Confidence Threshold:** Measure `Grounded-SAM-2` + `BiRefNet` segmentation quality on Amazon.in/Flipkart/Myntra model-worn photos (including Indian kurtas/longline tops) and calibrate the confidence threshold that triggers user crop confirmation. | AI Engineering Lead | **Phase 3 Garment Pipeline Milestone** | IoU/visual QA pass across >=50 multi-item e-commerce product shots. |

---

### 3. Infrastructure, Cost & Security Engineering Validation

| ID | Question / Validation Item | Owner | Blocking Phase | Validation Requirement |
| :--- | :--- | :--- | :--- | :--- |
| **TQ-010** | **Realistic Operating Cost, Regional Residency & Latency Verification:** Measure live AWS Mumbai (`ECS/EC2`, `RDS`, `ElastiCache`, `S3`, `KMS`), GCP Vertex AI billing alerts, bandwidth/egress, cold-start behavior, India network RTT, and concurrent capacity—confirming verified prices/latencies separately from estimates and avoiding budget-triggered shutdowns. | Infrastructure Lead | **Before Phase 3 Cloud Provisioning** | AWS Pricing Calculator + GCP Billing Budget Alert verification; confirm S3 `ap-south-1` residency trade-offs (`ADR-020`). |
| **TQ-013** | **Five-Layer Deletion & Per-Profile KMS DEK Crypto-Shredding:** Confirm implementation feasibility, performance overhead, and key-deletion automation for per-profile AWS KMS envelope encryption vs. RDS PostgreSQL PITR backup expiry windows, S3 noncurrent-version/multipart expiration, and 72h purge verification. | Backend / Security Lead | **Phase 3 Security Implementation** | Architecture spike confirming KMS DEK lifecycle, S3 version-free/24h cleanup, and documented RDS PITR window. |
| **TQ-015** | **C2PA & IPTC Provenance Integrity Pipeline:** Verify `c2pa-python` compatibility with final WebP/JPEG encoding and ensure cryptographic hard bindings are generated *after* all resizing/compression steps so manifests validate cleanly. | Backend / AI Lead | **Phase 3 Output Pipeline** | Unit/integration test validating generated image manifests via C2PA tool (`c2patool`). |
| **NFR-AVAIL-001** | **Provisional Availability SLOs & Evidence-Based Queue Backpressure:** Confirm whether to retain provisional API availability targets (`99.0%` testing / `99.5%` post-testing) separately from external AI provider availability and successful generation rate, and calibrate **configurable** queue backpressure thresholds from real capacity testing (rather than arbitrary static limits). | Product Owner + Tech Lead | **Before Stage B (`API_SPECIFICATION.md`)** | Owner review of provisional SLO separation + Phase 3 concurrency benchmark to tune backpressure config. |
| **TQ-016** | **Identity Preservation, Face Blending & Quality Evaluation Spike:** Empirically verify on real test portraits whether optional post-generation face-preservation blending helps or introduces neck/lighting seams, and establish baseline automated + human blind evaluation pass criteria (without treating similarity scores or face blending as guarantees). | AI Engineering Lead | **Parallel During Testing (`TQ-009B`)** | Blind human evaluation rubric + real-world artifact audit across diverse skin tones, lighting, and mirror selfies. |
