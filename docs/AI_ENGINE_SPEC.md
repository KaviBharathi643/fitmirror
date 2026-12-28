# FitMirror — AI Engine & Inference Pipeline Specification (`AI_ENGINE_SPEC.md`)

> **Status:** Stage A Unrestricted Testing & Quality-First Revision Complete (Stage B documents not yet generated).
>
> **Honesty & Verification Boundary:** Proposed resolution (`768×1024`), latency targets (`<15s` / `10–20s` / `<1s` cache), `90s` timeout, proposed `1×` retry, optional face-preservation blending, and AI provider selections (`Vertex AI` vs. `FASHN VTON v1.5`) are **proposed or benchmark-dependent—not verified production guarantees (`TQ-006`, `TQ-007`, `TQ-009A`, `TQ-009B`, `TQ-016`)**. FitMirror never claims that face blending or similarity metrics guarantee identity preservation, nor does it guarantee sleeve folding, layering, or micro-logo reproduction.

---

## 1. End-to-End AI Pipeline Overview

```mermaid
flowchart LR
    U["User Upload (Photo / Garment)"] --> SAN["1. Sandboxed Sanitization<br/>Magic Bytes + Pixel Cap + EXIF Strip"]
    SAN --> PV["2. Person Validation Gate<br/>OpenCV Blur/Light + YuNet + MediaPipe + NSFW"]
    PV -->|Pass| PR["3. Reusable Person Repr Cache<br/>Canonical Crop + DWPose ONNX + BiRefNet Masks"]
    SAN --> GE["4. Garment Extraction & Class.<br/>Grounded-SAM-2 + BiRefNet + Florence-2/SigLIP2"]
    GE -->|Ambiguous| UC["User Crop / Category Confirm UI"]
    UC --> GR["Validated Garment Asset"]
    GE -->|Clear Support| GR
    PR --> CACHE{"Deterministic<br/>Cache Hit?"}
    GR --> CACHE
    CACHE -->|Hit & Not Regenerate| OUT["Return Private Signed URL"]
    CACHE -->|Miss| PROV["5. TryOnProvider Abstraction"]
    PROV -->|Testing Default| VTX["Google Vertex AI<br/>virtual-try-on-001 (Singapore)"]
    PROV -->|Benchmark / Production Cutover| FASHN["Self-Hosted FASHN VTON v1.5<br/>(Apache-2.0, segmentation_free=True)"]
    VTX --> POST["6. Output Safety + Quality Gate<br/>NSFW + Proportion/Face Check + C2PA Sign"]
    FASHN --> POST
    POST -->|Pass| S3["Store S3 ap-south-1 unsaved/ (7d TTL)"]
    S3 --> OUT
    POST -->|Technical Fail| RETRY["Auto-Retry Once (<=90s Timeout)"]
```

---

## 2. Person Image Validation Pipeline (`FR-PROF-003`, `TQ-006`)

All personal profile uploads (18+ adults, self-portraits only during V1 testing per `ADR-007`) execute in an isolated CPU/light-GPU sanitization container before any persistent storage or VTON inference:

| Gate Stage | Technology (`Verified License`) | Checks & Rejection Criteria | Threshold Status |
| :--- | :--- | :--- | :--- |
| **1. Binary Sanitization** | `Pillow` / `libvips` (`HPND` / `LGPL`) | Magic-byte check (`JPEG`/`PNG`/`WebP`), max byte size (e.g., 15 MB), decompression-bomb pixel cap, full decode & clean re-encode stripping all EXIF/GPS/XMP/ICC metadata. | Deterministic |
| **2. Resolution & Exposure** | `OpenCV` (`Apache-2.0`) | Reject short edge `< 512 px`, extreme motion blur (Laplacian variance), or severely clipped dark/overexposed scenes. | **Pending calibration (`TQ-006`)** |
| **3. Face & Framing** | `OpenCV YuNet` (`MIT`) + `MediaPipe Face Mesh` (`Apache-2.0`) | Confirm `face_count == 1` (reject multi-person crowd shots or faceless uploads), check yaw/pitch within front-facing tolerance, validate `upper_body` vs `full_body` landmark coverage (`hip/knee/ankle` visible for `full_body`). | **Pending calibration (`TQ-006`)** |
| **4. Pose, Arms & Mirror Selfie Gate** | `MediaPipe Pose` / `DWPose ONNX` (`Apache-2.0`) + `MediaPipe Hands` | Confirm standing upright alignment; detect crossed arms (wrists crossing torso midline) and arms tightly pressed over garment boundary; for mirror selfies, allow **only** when phone/hand occlusion over face/chest/collar is below threshold. | **Pending calibration (`TQ-006`)** |
| **5. Safety & Age Risk Gate** | `Marqo/nsfw-image-detection-384` or `Falconsai/nsfw_image_detection` (`Apache-2.0`) | Reject explicit/NSFW/lingerie uploads and flag suspected minor uploads (`ADR-007`, `ADR-016`). | **Pending calibration (`TQ-014`)** |

*Fallback:* Rejected images delete temporary buffers immediately and return an actionable UI prompt (e.g., *"Move arms slightly away from your sides"* or *"Phone covers part of the chest—hold phone to the side"*).

---

## 3. Person Preprocessing & Reusable Person Representation (`FR-PROF-004`, `ADR-002`)

### 3.1 Cached `person_repr` Payload (Keyed by `profile_id + repr_version`)
1. **Normalized Canonical Image:** Aspect-preserving resize/pad for target try-on (`768×1024` canonical + `576×864` view if needed by `FASHN VTON v1.5`), stripped of EXIF.
2. **DWPose Keypoints (`Apache-2.0`):** Body/hand/shoulder/hip coordinates cached as JSON/tensor; completely garment-agnostic.
3. **BiRefNet Foreground & Proposed Face/Hair Mask (`MIT`):** High-resolution silhouette + facial/hair region mask enabling evaluation of optional post-generation soft-alpha compositing (`TQ-016`). *(Note: Post-generation face blending is strictly **proposed/experimental**—it does not guarantee identity preservation and may introduce jawline/lighting seams if pose shifts slightly.)*
4. **Coarse Upper-Torso Region Metadata:** Validated bounding coordinates confirming `upper_body` or `full_body` framing eligibility.

### 3.2 Anti-Drift Invariant
FitMirror **never** chains outputs (`Person → Shirt A → Shirt B`). Every garment try-on conditions strictly on the cached **original** `person_repr` so facial features, skin tone, and body geometry never accumulate diffusion drift across outfit switches.

---

## 4. Garment Classification & Extraction Pipeline (`ADR-008`, `TQ-007`)

### 4.1 Extraction & Segmentation (Flat-Lay vs. Model-Worn)
1. **Sanitization & Safety:** Decode/re-encode + NSFW screening (`Apache-2.0`).
2. **Garment Isolation (`Grounded-SAM-2` + `BiRefNet`, `Apache-2.0` / `MIT`):**
   - For flat-lay/ghost-mannequin images: `BiRefNet` isolates the clean garment foreground from background.
   - For model-worn or cluttered e-commerce images (`Amazon.in`, `Flipkart`, `Myntra`): `Grounding DINO` prompts for the target apparel item, `SAM 2` extracts the pixel mask, and secondary items (trousers, handbags, watches, wearer skin/head) are excluded.
3. **Confidence Gate & User Confirmation (`ADR-008`):**
   - Evaluate detector confidence, mask area ratio (`0.08–0.75`), fragment count, and overlap with unrelated clothing/hand boxes.
   - High confidence → proceed to attribute prediction.
   - Ambiguous extraction (e.g., open jacket over target t-shirt, tucked top blending into jeans, heavy graphic overlays) → surface extracted crop/mask preview for **user confirmation or bounding-box adjustment**, or trigger **manual clean-image upload fallback**.
   - Un-isolatable/blurry photos → reject with clear message.

### 4.2 Category & Attribute Prediction
- **Models:** `Florence-2` (`MIT`) + `SigLIP 2` / `Marqo-FashionCLIP` (`Apache-2.0`).
- **Predicted Fields:** `category`, `subcategory` (`T-Shirt`, `Shirt`, `Polo Shirt`, `Sweatshirt` vs. unsupported `Jacket`, `Blazer`, `Trousers`, `Jeans`, `Dress`, `Kurta`), `color`, `sleeve_length`, `pattern`.
- **Mandatory User Confirmation (`ADR-008`):** Predictions pre-fill UI fields for user review/correction before marking the garment ready.
- **V1 Eligibility Gate:** Items confirmed as `T-shirt`, `Shirt`, `Polo shirt`, or `Sweatshirt` get `is_tryon_supported = true`. Usable unsupported garments get `is_tryon_supported = false` and save to My Wardrobe badged **Unavailable for virtual try-on**. *(Indian longline kurtas/tunics mislabeled as shirts are flagged for rejection or manual correction during `TQ-007` calibration.)*

---

## 5. V1 Single-Garment Try-On Architecture (`ADR-019`)

### 5.1 `TryOnProvider` Abstraction
Backend domain logic invokes an abstract `TryOnProvider` interface (`generate(person_repr, garment_asset, params) -> TryOnOutput`) so switching between Vertex AI and self-hosted `FASHN VTON v1.5` requires zero changes to API endpoints, caching, or frontend clients.

### 5.2 Testing-Stage Candidate: Google Vertex AI `virtual-try-on-001`
- **Region & Pricing:** `asia-southeast1` (Singapore); verified PayGo reference `~$0.06 / image` (`0` charge on failed non-200 calls).
- **Capabilities (Unverified on FitMirror Corpus):** Vendor documentation indicates `768×1024` aspect-preserving output; third-party benchmarks report ~11–12.5 s inference (excluding FitMirror's Mumbai→Singapore E2E RTT). Actual FitMirror identity preservation, garment fidelity, and E2E latency require empirical testing (`TQ-009A`).
- **Mandatory Governance Checks (`TQ-009A`):** Before processing real user photos, confirm GCP Cloud Data Processing Addendum (CDPA) zero-training/no-retention settings and document Singapore cross-border processing in DPDP Rule 5 consent notices (`ADR-020`).
- **Retirement Plan:** Google Cloud lists **`virtual-try-on-001` retirement on March 15, 2027**. FitMirror must validate `FASHN VTON v1.5` (or Vertex successor) well ahead of production scaling and that cutoff date.

### 5.3 Parallel Benchmark Candidate: Self-Hosted `FASHN VTON v1.5` (`Apache-2.0`)
- **Architecture & Licensing:** ~972M parameter pixel-space MMDiT (`Apache-2.0` code, `Apache-2.0` weights, proprietary non-VITON-HD/DressCode dataset).
- **Mandatory Dependency Strip (`TQ-004`):** Upstream `pyproject.toml` declares `fashn-human-parser>=0.1.1` (inherits non-commercial NVIDIA SegFormer license). FitMirror **must** deploy with `segmentation_free=True` and install without `fashn-human-parser` (blocking it in CI license checks).
- **Benchmark Plan (`TQ-009B`):** Evaluate on **L4 (24 GB)** and **A10G (24 GB)** GPUs across `>=50` diverse Indian test portraits (including gated mirror selfies) and `>=30` Amazon.in/Flipkart/Myntra tops:
  1. Compare native `576×864` (2:3) + permissive upscaler/crop vs. direct `768×1024` (3:4) output sharpness.
  2. Measure warm latency, Modal GPU-Snapshot cold-start restore time, and peak VRAM.
  3. Score against Vertex AI `virtual-try-on-001` across the 5-tier fidelity hierarchy (`ADR-010`).

---

## 6. Output Validation, Caching, Failure Handling & Evaluation

### 6.1 Output Validation & Provenance
1. **Safety Gate:** Run `Apache-2.0` NSFW classifier on the generated image before returning a signed URL; block anomalous skin-hallucination artifacts.
2. **Proposed Face-Preservation Check / Optional Blend (`TQ-016` — Unverified):** Compare generated face region against original portrait and optionally evaluate soft-alpha mask blending during benchmarking. **Crucial Limitation:** Neither automated face-similarity metrics nor face-region alpha blending **guarantee** identity preservation (blending can cause tone/lighting seams if head pose or neck lighting changes, and cosine similarity can miss subtle facial distortion). Human evaluation remains mandatory.
3. **Provenance (`ADR-021`, `TQ-015`):** Embed **C2PA JUMBF + IPTC `DigitalSourceType`** *after* final WebP/JPEG encoding (`c2pa-python`, `Apache-2.0`/`MIT`). Do not resize/re-encode post-signing.

### 6.2 Deterministic Caching (`ADR-011`)
- **Cache Key:** `SHA-256(user_id, person_repr_id, repr_version, garment_id, garment_version, customization_hash, provider_id, model_version, generation_settings_json)`. Including `user_id` enforces strict per-tenant isolation even when built-in sample models share `person_repr_id` (`DATABASE_SCHEMA.md §4.4`).
- Cache hits serve the existing S3 key directly (proposed `<1 s` API response target, zero inference cost) unless `force_regenerate = true` (manual **Regenerate**).

### 6.3 Proposed Failure Handling & Timeout Policy (`ADR-010`, `ADR-011`)
- **Proposed Hard Timeout:** `90 s` per job (`Taskiq` task timeout + provider HTTP timeout), subject to real-world latency tuning.
- **Proposed Auto-Retry:** Transient technical errors (`HTTP 429/503`, worker preemption, CUDA OOM) trigger **1 proposed automatic retry** before transitioning to `failed` / `timed_out` and alerting via DLQ.
- **User Experience:** Clear status messages (`queued`, `processing`, `retrying`, `failed`) + manual retry button; technical failures and timeouts never penalize the user or count as completed outputs.

### 6.4 Measurable Quality Evaluation Criteria & Real-World Testing Scope

| Criterion | Metric / Evaluation Method | Target / Acceptance Approach | Requires Real-World Testing (`TQ-*`) |
| :--- | :--- | :--- | :--- |
| **1. Facial Identity Preservation** | Blind human A/B rating (1–5) + commercially clean facial embedding distance (diagnostic only, not a guarantee) | Zero severe facial distortion; human score target calibrated during `TQ-016` | Diverse Indian skin tones, lighting, beards/glasses, mirror selfies (`TQ-009B`, `TQ-016`) |
| **2. Body Proportions & Skin Tone** | Blind human rating (shoulder/torso/waist fidelity & neck/arm skin-tone match) | No unintended slimming/widening or mismatched neck/arm skin tone | `upper_body` vs `full_body` framing corpus (`TQ-009B`, `TQ-016`) |
| **3. Garment Appearance & Segmentation** | Garment mask IoU + confirmation trigger rate + visual collar/color/pattern fidelity | Clean separation of target top without pants/hands/hair bleed | Amazon.in/Flipkart/Myntra model-worn product images (`TQ-007`) |
| **4. Upload Gate Precision** | False-reject rate on valid selfies vs false-accept rate on crossed-arm/occluded shots | Calibrate MediaPipe/DWPose/YuNet thresholds without frustrating real users | Real user standing & mirror-selfie test corpus (`TQ-006`) |
| **5. End-to-End Latency & Reliability** | P50 / P95 wall-clock latency + **Successful Generation Rate** (tracked separately from API & AI provider availability) | Evaluate against proposed `<15 s` preferred / `10–20 s` normal / `90 s` timeout | Mumbai client → S3 `ap-south-1` → Vertex AI Singapore vs `FASHN` L4/A10G (`TQ-009A/B`) |

- **Human Evaluation Rubric Weighting (`ADR-010` Priority Order):** Facial Identity (35%) > Body Proportions (25%) > Skin Tone Consistency (15%) > Overall Garment Appearance & Fit (15%) > Small Details (10%).

---

## 7. Honest Model Limitations & Post-V1 Customization Architecture

### 7.1 Documented Technical Limitations (Do Not Overpromise)
1. **Micro-Text & Small Logos:** Diffusion and pixel-space try-on models cannot guarantee crisp legibility of tiny chest text, intricate embroidery, or small brand labels, especially at `768×1024`.
2. **Garment-to-Body Extremes:** Trying a rigid, oversized heavy sweatshirt onto a slim photo (or vice versa) can introduce minor shoulder/collar seam softening.
3. **Mirror Selfies:** Phone/hand reflections, tilted camera angles, and asymmetric elbow bends degrade collar alignment more than tripod front-facing photos.
4. **No Dynamic State Edits in V1:** Single-pass VTON replicates the uploaded garment's existing state—it cannot convert a full-sleeve reference shirt into folded sleeves or turn a closed blazer open.

### 7.2 Post-V1 Architecture Readiness (`ADR-009`, `ADR-017`)
- **Lower-Body & Multi-Garment Layering (Stage 2 post-V1):** `FASHN VTON v1.5` supports `bottoms` and `one-pieces` under `Apache-2.0`; true multi-layer outfits (shirt + open blazer + trousers) will require sequential boundary-masked generation (~2× latency) or dedicated layered-VTON models, enabled seamlessly by V1's `garment_slots[]` array schema.
- **Sleeve Folding, Tucking & Blazer States (Stage 3 post-V1):** Will require controllable parse-mask boundary editing (shortening sleeve target masks, clipping hem at trouser waistband mask) or a two-stage VTON + localized state-editing model.
- **Live Camera / Video Try-On (Stage 7 post-V1):** Explicitly separated as an independent real-time R&D track requiring lightweight streaming/warping models unrelated to V1 diffusion pipelines.
