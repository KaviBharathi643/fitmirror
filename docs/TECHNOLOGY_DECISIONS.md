# FitMirror — Technology Decisions & Cost Analysis (`TECHNOLOGY_DECISIONS.md`)

> **Status:** Stage A Unrestricted Testing & Quality-First Revision Complete (Stage B documents not yet generated).
>
> **Verification & Priority Standard:** Every stack selection below is classified strictly as **(1) Confirmed**, **(2) Recommended — Pending Validation**, **(3) Pending Empirical Benchmark**, or **(4) Pending Legal / Licensing Verification**. Unverified cloud prices, third-party latency benchmarks, and regional residency options are planning assumptions/recommendations—never mandatory requirements. Technology choices prioritize **facial identity preservation, body proportions, garment fidelity, reliability, extensive unrestricted testing, and UX** (`ADR-010`, `ADR-012`, `ADR-013`). Testing policy maintains: **no account cap**, **unlimited generations per user** (no daily/monthly/total quota), no payment/subscription/credit system, and **no hard budget cap or automatic budget-based shutdown**—with administrative cost monitoring and alerts enabled (`ADR-003`, `ADR-012`, `ADR-013`).

---

## 0. Technology Decision Classification Matrix

| Component | Selected / Candidate Technology | Classification Status | Outstanding Gate / Reference |
| :--- | :--- | :--- | :--- |
| **Frontend** | React 19 + Vite 6 + TypeScript + Tailwind CSS + Zustand | **1. Confirmed** | Phase 1 validated baseline (`ADR-018`) |
| **Backend Framework** | Python 3.11+ + FastAPI | **1. Confirmed** | Modular monolith `/api/v1/` (`ADR-018`) |
| **Database & Migrations** | PostgreSQL 16 + SQLAlchemy 2.0 (async) + Alembic | **1. Confirmed** | ACID consistency across users, profiles, garments, job states & deletions (`ADR-003`, `ADR-014`) |
| **Background CPU Queue** | Taskiq + Redis behind `JobDispatcher` | **1. Confirmed** | Async queue abstraction (`ADR-022`) |
| **Deployment Topology** | Dockerized Modular Monolith + Independent GPU/AI Workers | **2. Recommended — Pending Validation** | Queue backpressure & container validation (`TQ-010`) |
| **AI Runtime Framework** | PyTorch (`>=2.0`) + ONNX Runtime | **2. Recommended — Pending Validation** | Container snapshot & CUDA sizing (`TQ-009B`) |
| **Object Storage & Region** | AWS S3 (`ap-south-1`, Mumbai) + Mumbai DB/API | **2. Recommended — Pending Validation** *(and Legal Check)* | Live AWS cost (`TQ-010`), KMS (`TQ-013`), DPDP residency (`LQ-002`); non-mandatory if review warrants adjustment |
| **VTON Testing Provider** | Google Vertex AI `virtual-try-on-001` (`asia-southeast1`) | **3. Pending Empirical Benchmark** & **4. Legal/Gov Verification** | CDPA zero-retention + Mumbai→Singapore latency (`TQ-009A`); Mar 15, 2027 retirement |
| **VTON Self-Hosted Candidate** | `FASHN VTON v1.5` (`Apache-2.0`, `segmentation_free=True`) | **3. Pending Empirical Benchmark** & **4. Licensing Verification** | L4/A10G `768×1024` quality/latency (`TQ-009B`, `TQ-016`) + `fashn-human-parser` removal (`TQ-004`) |
| **Preprocessing, Segmentation, Safety & Provenance** | OpenCV, Pillow, `DWPose ONNX`, `MediaPipe`, `OpenCV YuNet`, `BiRefNet`, `Grounded-SAM-2`, `Florence-2`, `SigLIP 2`, `Marqo`/`Falconsai` NSFW, `c2pa-python` | **4. Pending Legal / Licensing Verification** & **3. Empirical Calibration** | Transitive pip/HF dataset SBOM audit (`TQ-004`) + threshold tuning (`TQ-006`, `TQ-007`, `TQ-015`) |

---

## 1. Frontend Stack

| Option | License (Verified) | Advantages | Disadvantages | Ops / Cost Impact | Recommendation |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **React 19 + Vite 6 + TypeScript + Tailwind CSS + Zustand** *(Phase 1 Baseline)* | MIT (React, Vite, Tailwind, Zustand); Apache-2.0 (TS) | Already validated in Phase 1 prototype; fast SPA builds; lightweight static hosting on S3/CloudFront/CDN; clean separation from `/api/v1/`. | Client-rendered SPA needs explicit SEO pages only if public marketing pages grow later. | Near-zero hosting cost (`~$0–$5/mo` static CDN). | **Recommended (Confirmed Baseline)** |
| **Next.js (App Router)** | MIT | Built-in SSR/SEO and BFF routes. | Requires rewriting Phase 1 Vite app; encourages coupling frontend BFF routes instead of mobile-ready `/api/v1/` (`ADR-018`). | Requires Node.js runtime or serverless SSR spend. | Not Selected |

**Rationale:** Reusing the Phase 1 React/Vite/TypeScript/Tailwind architecture keeps frontend/backend boundaries clean for future iOS/Android apps (`ADR-017`, `ADR-018`) with negligible hosting cost.

---

## 2. Backend Framework

| Option | License (Verified) | Advantages | Disadvantages | Ops / Cost Impact | Recommendation |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Python 3.11+ + FastAPI** | MIT | Native `asyncio` for S3 pre-signed URLs, Redis/Taskiq dispatch, and async PostgreSQL (`asyncpg`); built-in Pydantic/OpenAPI v3 generation for mobile SDKs; single language across backend and PyTorch AI workers. | Requires disciplined modular-monolith boundaries as codebase grows. | Low memory footprint (~150–300 MB/worker). | **Recommended** |
| **Django + DRF** | BSD-3-Clause | Mature admin & ORM. | Sync-first ORM/DRF ergonomics lag FastAPI for async job orchestration & OpenAPI typing. | Higher baseline RAM & sync worker concurrency overhead. | Not Selected |
| **Node.js (NestJS / Fastify)** | MIT | Strong TS sharing with React. | Splits language stack between API (TS) and AI/CV workers (Python), duplicating image/schema tooling. | Moderate; splits team tooling. | Not Selected |

---

## 3. Database & Migrations

| Option | License (Verified) | Advantages | Disadvantages | Ops / Cost Impact | Recommendation |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **PostgreSQL 16 + SQLAlchemy 2.0 (async) + Alembic** | PostgreSQL License (Permissive); MIT (SQLAlchemy, Alembic) | Strict ACID transactions + relational integrity across users, profiles, garments, job states, and 72h deletions (`ADR-014`); rich partial indexes & JSONB for job metadata. | Backup PITR retention (1–35 days) requires crypto-shredding/disclosure alignment for 72h deletion (`ADR-014`). | `db.t4g.micro` (`~$15–$18/mo` Mumbai est.) initial testing; `db.t4g.small` (`~$31–$38/mo` est.) scaled load. | **Recommended** |
| **MySQL 8** | GPLv2 (Server) / FOSS | Widely supported. | Lacks PostgreSQL's transactional DDL/partial index richness and lightweight `pg_advisory_xact_lock` ergonomics. | Similar RDS pricing. | Not Selected |
| **MongoDB / DynamoDB** | SSPL (MongoDB) / Proprietary (Dynamo) | Flexible documents. | Harder relational integrity across users, profiles, consent records, multi-slot garments, and deletion cascades; SSPL restriction on self-hosted Mongo. | Variable / vendor lock-in. | Not Selected |

---

## 4. AI Runtime Framework

| Option | License (Verified) | Advantages | Disadvantages | Ops / Cost Impact | Recommendation |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **PyTorch (`>=2.0`) + ONNX Runtime** | Modified BSD-3-Clause (PyTorch); MIT (ONNX Runtime) | Native ecosystem for `FASHN VTON v1.5`, `Grounded-SAM-2`, `BiRefNet`, `Florence-2`; ONNX Runtime speeds up CPU/GPU `DWPose` & `OpenCV YuNet` gates. | Large CUDA container images (~4–8 GB) require snapshot caching on GPU workers. | Zero license fee; standard GPU runtime footprint. | **Recommended** |
| **JAX / TensorFlow** | Apache-2.0 | Strong XLA compilation. | Poor upstream ecosystem support across open-weight VTON and segmentation models. | Higher engineering porting cost. | Not Selected |

---

## 5. Virtual Try-On (VTON) Models & Commercial License Audit

> **Critical Licensing Finding (`ADR-015`, `ADR-019`):** Code licenses (`MIT`/`Apache-2.0`) do **not** authorize commercial use when model weights or training datasets carry `CC BY-NC` or academic-only clauses.

| Model / API | Code License | Weights / Dataset License | VRAM & Latency (`768×1024`) | Identity & Fidelity Notes | Verified Cost vs. Estimate | Commercial Decision |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Google Vertex AI `virtual-try-on-001`** | Managed GCP API | Commercial GCP SaaS; GCP paid tier no-training policy (`TQ-009A` verification pending); **`asia-southeast1` (Singapore)** supported. *Official retirement: Mar 15, 2027.* | 0 local VRAM; **~11–12.5 s** *(3rd-party benchmark; Mumbai E2E RTT unverified)* | Native `768×1024` (3:4); strong fidelity & zero cold starts (pending FitMirror test). | **Verified Ref:** `~$0.06 / image` (`~$0.048` w/ CUD); `0` charge on non-200 errors. | **3. Pending Benchmark & 4. Governance Check** *(Testing Candidate)* |
| **FASHN VTON v1.5** (`fashn-AI/fashn-vton-1.5`) | **Apache-2.0** | **Apache-2.0** (~972M pixel-space MMDiT) + proprietary dataset (no VITON-HD/DressCode). *Must strip `fashn-human-parser` from `pyproject.toml` (`TQ-004`).* | `~8 GB bf16` at native `576×864` *(est. 8–12 GB at 768×1024)*; **~5 s H100** *(L4/A10G unverified)* | Pixel-space + `segmentation_free=True` avoids VAE blur; requires `768×1024` test (`TQ-009B`). | **Estimated:** `~$0.004–$0.006 / gen` compute on L4 (`~₹0.40`). | **3. Pending Benchmark & 4. Dependency Audit** |
| **FASHN.ai API (`v1.6`)** | Managed SaaS | Commercial SaaS; zero-training default unless opt-in; **3-day CDN retention**. | 0 local VRAM; **~5–15 s** vendor range | High fidelity up to 4K. | **Verified:** `$0.075 / image` (`0` charge on failure). | Secondary Backup (3-day retention & region check needed) |
| **Kling VTON API** | Managed API | Commercial gateways; API no-training claim, unclear purge/residency SLAs. | Variable queue latency | `keep_face` / `keep_pose` flags. | **Est. ~$0.07 / image** via gateways. | **Not Recommended** (DPDP governance & SLA risk) |
| **CatVTON** | `CC BY-NC-SA 4.0` | `CC BY-NC-SA 4.0` + **VITON-HD (`CC BY-NC`) / DressCode (Academic)** | `<8 GB`; ~4–6 s A100 | Softens small facial details (SD1.5 VAE). | N/A | **REJECTED (Non-Commercial)** |
| **IDM-VTON** | `CC BY-NC-SA 4.0` | `CC BY-NC-SA 4.0` + **VITON-HD / DressCode** | `≥16 GB`; ~15–18 s A100 *(~30–45 s L4 est.)* | Slow on L4; mask-sensitive. | N/A | **REJECTED (Non-Commercial + Slow)** |
| **OOTDiffusion** | `Apache-2.0` | `CC BY-NC-SA 4.0` + **VITON-HD / DressCode** | `12–16 GB+`; ~30–45 s A100 | Misses 10–20 s latency target. | N/A | **REJECTED (Non-Commercial + Slow)** |
| **Leffa** | `MIT` | No clean commercial grant; **VITON-HD / DressCode** + DensePose/OpenPose | `8–16 GB`; ~6 s A100 | Good flow alignment. | N/A | **REJECTED (Dataset & Preprocessor License Risk)** |
| **Kolors VTON** | Base T2I `Apache-2.0` | VTON weights **closed / unreleased** | N/A | N/A | N/A | **REJECTED (Closed Weights)** |

---

## 6. Image Processing, Garment Intelligence, Moderation & Provenance

| Role | Selected Stack (License Verified) | Explicitly Banned Alternatives (Reason) |
| :--- | :--- | :--- |
| **Sanitization, Blur & Exposure** | **OpenCV + Pillow (`Apache-2.0` / `HPND`)** — magic bytes, pixel cap, sandboxed re-encode stripping EXIF/GPS (<25 ms CPU). | Passing raw unsanitized uploads directly to GPU workers. |
| **Pose & Mirror-Selfie Gating** | **MediaPipe Pose & Face Mesh (`Apache-2.0`)** + **DWPose ONNX incl. YOLOX (`Apache-2.0`)** + **OpenCV YuNet (`MIT`)**. | **OpenPose** (CMU Non-Commercial); **DensePose** (Meta Non-Commercial); **InsightFace `buffalo_l`** weights (Non-Commercial); **Sapiens v1** (`CC BY-NC 4.0`). |
| **Garment Extraction & Face Lock** | **Grounded-SAM-2 (`Apache-2.0`: Grounding DINO + SAM 2)** + **BiRefNet (`MIT`)**. | **Ultralytics YOLOv8/v11** (`AGPL-3.0`); **`mattmdjaga/segformer_b2_clothes`** & **`fashn-human-parser`** (NVIDIA SegFormer Non-Commercial). |
| **Attribute Classification** | **Microsoft Florence-2 (`MIT`)** + **SigLIP 2 / Marqo-FashionCLIP (`Apache-2.0`)**. | Blindly trusting auto-labels without user confirmation (`ADR-008`). |
| **NSFW & Safety Screening** | **`Marqo/nsfw-image-detection-384`** or **`Falconsai/nsfw_image_detection` (`Apache-2.0`)**. | **NudeNet** (`AGPL-3.0` SaaS copyleft risk). |
| **Provenance Metadata** | **`c2pa-python` (`Apache-2.0` / `MIT` dual)** + IPTC `DigitalSourceType` applied post-compression (`TQ-015`). | Signing before resizing/re-encoding (breaks C2PA cryptographic hard bindings). |

---

## 7. Background Job Queue

| Option | License (Verified) | Advantages | Disadvantages | Operational Complexity | Recommendation |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Taskiq + Redis behind `JobDispatcher`** | **MIT** (Taskiq); Redis/Valkey (RSALv2/SSPLv1 or BSD-3 Valkey) | Native `asyncio` parity with FastAPI + SQLAlchemy 2.0 `asyncpg`; actively maintained; clean retry/timeout hooks; zero PyTorch bloat inside API workers. | Smaller ecosystem than Celery for complex multi-step DAGs. | Low; single Redis/Valkey instance (`~$0–$15/mo`). | **Recommended (`ADR-022`)** |
| **Celery + Redis** | BSD-3-Clause | Mature Beat/Flower tooling & complex DAG primitives. | Sync-first execution forces async/sync DB session bridging against FastAPI. | Medium. | Deferred Swap Target via `JobDispatcher` |
| **`arq` + Redis** | MIT | Simple asyncio syntax. | Officially in **maintenance-only mode** (GitHub #510). | Low, but poor long-term feature trajectory. | Not Selected |

---

## 8. Object Storage

| Option | Verified Storage Rate | Verified Egress Rate | Residency & Deletion Compliance (`ADR-014`, `ADR-020`) | Recommendation |
| :--- | :--- | :--- | :--- | :--- |
| **AWS S3 (`ap-south-1`, Mumbai)** | **~$0.025 / GB-mo** *(ref)* | **~$0.1093 / GB** *(ref after 100 GB/mo free tier)* | Targets single-country Indian residency; 7-day lifecycle expiration on `unsaved/`; versioning disabled/24h-expired; KMS (`ap-south-1`) crypto-shredding pending feasibility (`TQ-013`) & legal check (`LQ-002`). | **2. Recommended — Pending Validation** *(non-mandatory)* |
| **Cloudflare R2** | **~$0.0185 / GB-mo** | **$0.00 / GB** | `apac` hint is best-effort APAC (not strict India-locked); ideal later only if heavy cross-cloud GPU burst egress exceeds AWS free tier and legal approves APAC residency. | Not Selected for V1 |
| **GCP Cloud Storage (`asia-south1`)** | Comparable to S3 | Comparable regional egress | Viable if moving full stack to GCP Mumbai; adds multi-cloud IAM complexity alongside AWS DB/VPC. | Not Selected |

---

## 9. Cloud, GPU Infrastructure & Realistic Operating Cost Visibility

> **Transparency & No-Hard-Cap Rule (`ADR-013`, `TQ-010`):** AWS Mumbai, GCP, Modal, RunPod, and Vertex AI rates below combine verified public retail rates with **estimated** generation volumes, retry rates, and bandwidth. **There is no `$100/month` hard restriction and no `$300–$1,000/month` ceiling constraining architecture choices. Cost estimates are documented strictly for operational visibility and administrative spending alerts—never to compromise quality or trigger automatic user generation shutdowns (`ADR-012`, `ADR-013`).**

### 9.1 Verified Cloud Reference Rates (Excl. 18% Indian GST)
- **Vertex AI `virtual-try-on-001` (`asia-southeast1` Singapore):** `~$0.06 / image` (verified).
- **AWS `ap-south-1` (Mumbai):** RDS `db.t4g.micro` `~$15.33/mo` (`gp3` `~$0.131/GB-mo`), `db.t4g.small` `~$30.66/mo`; ElastiCache `cache.t4g.micro` `~$9.50–$11.70/mo`; EC2/ECS `t4g.small` `~$12–$15/mo`; `g6.xlarge` (L4 24 GB) `~$0.966/hr` OD.
- **GCP `asia-south1` (Mumbai):** `g2-standard-4` (L4 24 GB) `~$0.7358/hr` OD / `~$0.39/hr` Spot.
- **E2E Networks (India):** L4 `₹49/hr` (`~$0.57–$0.59/hr`, `~$423/mo` 24/7).
- **Modal (US/EU Serverless w/ `@modal.enter(snap=True)`):** L4 `$0.000206/s` (`~$0.0041–$0.0047/gen` est. at 14 s + 15% retry overhead); `$30/mo` Starter credit.

### 9.2 Informational Operating Cost Profiles — Initial Unrestricted Testing (No Account Cap, Unlimited Generations)
*Assumes reliable Mumbai control plane (`t4g.small` API/Taskiq ~$15 + managed Postgres ~$15–$18 + Valkey/Redis ~$0–$10 + S3 `ap-south-1` `<$1`) = **`~$30–$44/mo` fixed baseline** + Vertex AI usage.*

| Usage Profile | Assumed Testing Volume (Unrestricted Multi-Account Policy) | Vertex AI (`~$0.06/gen`) | Fixed Mumbai Control Plane + S3 | Estimated Monthly Operating Cost | Operational Action |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Low** | 250 successful gens/mo (~8/day) | `$15.00` | `$32.00` | **`~$47 / mo`** | Normal monitoring. |
| **Expected** | 750 successful gens/mo (~25/day) | `$45.00` | `$42.00` | **`~$87 / mo`** | Normal monitoring. |
| **High (Heavy Multi-Account QA Spike)** | 2,000+ successful gens/mo (~66+/day across test accounts) | `$120.00+` | `$46.00` | **`~$166+ / mo`** | Sends **Admin Billing Alert** for visibility only (**no user generation cutoff, no account cap, no quota enforcement**). |

### 9.3 Informational Operating Cost Profiles — Scaled Production (`500–2,000 MAU`, `~500/day` = `15,000/mo`, `5–10` Concurrent Jobs)
*Sized for reliable `<15–20 s` India latency and `5–10` concurrent bursts (without forcing quality compromises around artificial budget ceilings):*

| Infrastructure Topology | AI Compute Strategy | AI Cost / mo (Est.) | Mumbai Control Plane + S3 (`ap-south-1`) + KMS | Estimated Monthly Operating Cost | Quality & Scalability Assessment |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Hybrid India-First (Recommended if `FASHN` Passes Quality Benchmark)** | 1× Warm India L4 (GCP Mumbai 24/7 `~$537/mo` or 16h IST `~$353/mo` or E2E 24/7 `~$423/mo`) + Serverless Snapshot Burst for `concurrency > 1` (`~$35–$60/mo`) | `~$388 – $597` | `~$115` | **`~$503 – $712 / mo`** | **Best India UX (`<50 ms` RTT, `0 s` warm cold start, smooth 5–10 concurrent bursts)**; avoids Vertex AI's Mar 2027 retirement. |
| **Pure Serverless (`FASHN` on Modal L4 w/ Snapshots)** | Net ~11.5k–15k gens on Modal L4 (`@modal.enter(snap=True)`) | `~$55 – $75` | `~$105` (`db.t4g.small` + ECS + Redis + S3) | **`~$160 – $180 / mo`** | Lowest compute cost, **but** US/EU RTT adds `~2.5–5.5 s` mobile latency and requires DPDP cross-border review. |
| **Managed API Only (Vertex AI `virtual-try-on-001`)** | Vertex AI Singapore at 15,000 gens/mo | `~$900` | `~$130` | **`~$1,030 / mo`** | Zero GPU ops & high reliability until Mar 15, 2027 retirement; higher unit cost than self-hosted `FASHN`. |

---

## 10. Deployment Strategy

| Option | Advantages | Disadvantages | Operational Complexity | Recommendation |
| :--- | :--- | :--- | :--- | :--- |
| **Dockerized Modular Monolith (FastAPI + Taskiq) + Separately Scalable GPU Workers** | Zero distributed microservices overhead for V1; single ACID Postgres DB; CUDA/PyTorch isolated strictly inside GPU worker image; clean scaling of `1..N` GPU workers. | Requires disciplined internal module boundaries so future B2B/mobile teams don't tangle tables. | Low–Medium (ECS/EC2 + Docker Compose in testing → managed orchestration at launch). | **Recommended** |
| **Multi-Microservices (Auth, Profile, Garment, Outfit Services)** | Independent team deploys. | Unnecessary network hops, distributed transaction pain on job state/deletion, and higher ops complexity for a V1 startup. | High. | Explicitly Rejected (`§5` Principle) |
| **AWS Lambda Serverless API Only** | Low idle API cost. | Cold starts + 15-min limits + poor persistent connection pooling with Postgres/Taskiq. | Medium. | Not Selected |
