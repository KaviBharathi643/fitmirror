# FitMirror — System & Technical Architecture (`SYSTEM_ARCHITECTURE.md`)

> **Status:** Stage B Technical Blueprint (Documentation Only — Implementation Not Started).
>
> **Verification & Honesty Rule:** Latency figures (`<15s` / `10–20s` / `90s` timeout), L4/A10G VRAM requirements, cloud pricing profiles, Mumbai storage residency (`ADR-020`), and provisional availability SLOs (`99.0%` / `99.5%`, `NFR-AVAIL-001`) are explicitly flagged as **Recommended — Pending Validation**, **Pending Empirical Benchmark**, or **Pending Legal / Licensing Verification**. No unverified runtime claim is treated as guaranteed.

---

## 1. Architectural Principles

1. **Modular Monolith + Separate AI Workers (`TECHNOLOGY_DECISIONS.md §10`):** Deploy one cleanly modularized FastAPI + PostgreSQL 16 core control plane alongside independently scalable CPU preprocessing and GPU inference workers, avoiding V1 microservices network/transaction overhead.
2. **UI-Decoupled Client-Agnostic Contracts (`ADR-018`):** All business logic sits behind versioned `/api/v1/` REST contracts so the existing Phase 1 React/Vite SPA and future iOS/Android mobile apps share identical backend capabilities.
3. **Unrestricted Quality-First Execution (`ADR-003`, `ADR-012`, `ADR-013`):** Zero account caps, zero generation quotas, zero payment/credit systems, and zero budget-triggered cutoffs. Scalability and configurable queue backpressure optimize for identity accuracy, reliability, and UX.
4. **Provider & Queue Portability (`ADR-019`, `ADR-022`):** Domain services depend strictly on abstract ports (`TryOnProvider`, `JobDispatcher`, `ObjectStoragePort`) rather than Vertex AI, Modal/RunPod, or Taskiq decorators directly.
5. **Anti-Drift Single-Reference Invariant (`AI_ENGINE_SPEC.md §3.2`):** Every try-on conditions on the user's cached base `person_repr`, never chaining AI outputs across garment switches.

---

## 2. High-Level System Architecture

```mermaid
flowchart TB
    subgraph Clients["Client Tier (Static CDN / Future Mobile)"]
        WEB["React 19 + Vite SPA (Phase 1 UI)<br/>Zustand + ITryOnService API Adapter"]
        MOB["Future Android / iOS Apps (Post-V1)<br/>Consuming /api/v1/"]
    end

    subgraph Edge["Edge & Ingress"]
        ALB["HTTPS Edge / Reverse Proxy<br/>TLS 1.3 + Conservative IP Throttle + Size Caps"]
    end

    subgraph ControlPlane["Modular Monolith Control Plane (AWS Mumbai Recommended)"]
        API["FastAPI Application (/api/v1/)<br/>auth | profiles | garments | wardrobe | tryon | outfits | privacy"]
        PG["PostgreSQL 16 (RDS)<br/>ACID State + Cache Index + Deletion Audit"]
        REDIS["Redis / Valkey<br/>Taskiq Broker + Rate-Limit Sliding Windows + Backpressure Depth"]
    end

    subgraph Storage["Private Object Storage (ap-south-1 Recommended)"]
        S3["Private AWS S3 Buckets<br/>staging/ (24h) | profiles/ | garments/ | previews/unsaved/ (7d) | saved/"]
        KMS["AWS KMS (Per-Profile DEK Spike TQ-013)"]
    end

    subgraph Workers["Async Worker Fleet (Decoupled via JobDispatcher)"]
        CPUW["Taskiq CPU / Light-GPU Sanitization Workers<br/>Magic-Byte + EXIF Strip + MediaPipe/DWPose + NSFW + C2PA"]
        PURGE["Taskiq Maintenance & 72h Deletion Worker<br/>S3 DeleteObjects + DB Hard Cascade + 7d Preview Cleanup"]
        GPUW["GPU Garment & TryOn Workers (1..N Scaled)<br/>Grounded-SAM-2 + BiRefNet + Florence-2 + FASHN VTON v1.5"]
    end

    subgraph ExternalAI["External Ephemeral Inference (Testing Path)"]
        VTX["Google Vertex AI virtual-try-on-001<br/>asia-southeast1 (Singapore) — CDPA No-Train Pending"]
    end

    WEB & MOB -->|HTTPS /api/v1/| ALB --> API
    WEB -.->|Pre-signed PUT Upload / Signed GET Read| S3
    API -->|SQLAlchemy 2.0 asyncpg| PG
    API -->|Enqueue / Status / Rate Limit| REDIS
    API -->|Sign URLs / CopyObject saved/| S3
    S3 --- KMS
    REDIS --> CPUW & PURGE
    CPUW -->|Dispatch GPU Step| GPUW
    CPUW -->|Testing TryOnProvider| VTX
    GPUW -->|Benchmark/Prod TryOnProvider| S3
    CPUW & PURGE & GPUW -->|Persist Status / Cache / Errors| PG
```

---

## 3. Data Flow & Generation Sequence

### 3.1 Core Data Flow (Upload → Reusable Repr → Cache/Inference → Save)

```mermaid
flowchart LR
    U1["1. User Portrait Upload"] -->|Pre-signed PUT| STG["S3 staging/"]
    STG -->|Taskiq Validation| VAL["Sanitize + YuNet/MediaPipe/DWPose + NSFW"]
    VAL -->|Pass| REP["Save original.webp + person_repr (S3 + PG)"]
    VAL -->|Fail| REJ["Delete staging + Actionable UI Error"]

    G1["2. Garment Upload / URL"] -->|Fallback/Upload| STG2["S3 staging/"]
    STG2 -->|Grounded-SAM-2 + BiRefNet + Florence-2| GCONF["Predicted Attrs + Mask Crop"]
    GCONF -->|User Confirms| GRDY["Save clean garment_asset (is_tryon_supported)"]

    REP & GRDY -->|POST /tryon/jobs| CHK{"generation_cache<br/>Hit & !force_regenerate?"}
    CHK -->|Yes| HIT["Instant Signed URL (<1s target)"]
    CHK -->|No| Q["JobDispatcher -> Taskiq Queue"]
    Q --> PRV["TryOnProvider (Vertex AI or FASHN v1.5)"]
    PRV --> POST["Post-NSFW + C2PA Sign -> S3 previews/unsaved/ (7d)"]
    POST -->|User Saves Outfit| SAV["S3 CopyObject -> saved/ (Permanent until deleted)"]
```

### 3.2 End-to-End Try-On Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant SPA as React Studio UI
    participant API as FastAPI /api/v1
    participant DB as PostgreSQL 16
    participant Redis as Redis + Taskiq
    participant Worker as TryOn Worker
    participant AI as TryOnProvider (Vertex AI / FASHN)
    participant S3 as Private S3 (ap-south-1)

    User->>SPA: Select validated Profile + V1 Top -> Click Generate
    SPA->>API: POST /api/v1/tryon/jobs (Idempotency-Key, profile_id, garment_id)
    API->>DB: Verify ownership, validation_status=ready, is_tryon_supported=true
    API->>DB: Check Idempotency-Key replay (return existing job_id or 409 on payload mismatch)
    API->>DB: Lookup generation_cache (if !force_regenerate)
    alt Cache Hit
        API->>DB: Insert tryon_jobs (status=succeeded, cache_hit=true, cached_result_id) & hit_count+1
        API->>S3: Mint 15-min signed GET URL
        API-->>SPA: 200 OK (job_id, status=succeeded, cache_hit=true, preview_url)
    else Cache Miss or force_regenerate=true
        API->>API: Check configurable queue backpressure depth (NFR-AVAIL-001)
        API->>DB: Insert tryon_jobs (status=queued, cache_hit=false) & COMMIT
        API->>Redis: JobDispatcher.enqueue_tryon_job(job_id)
        API-->>SPA: 202 Accepted (job_id, poll_url)
        Worker->>Redis: Pop task & acquire job_id
        Worker->>DB: Update status=processing, started_at=NOW()
        Worker->>S3: Fetch cached person_repr + clean garment bytes
        Worker->>AI: execute(person_repr, garment, target_res=768x1024)
        alt Transient AI/Network Failure (attempt 1)
            Worker->>DB: Update status=retrying, attempt_count=1
            Worker->>AI: Proposed 1x Automatic Retry
        end
        AI-->>Worker: Generated raw output bytes
        Worker->>Worker: Run post-gen NSFW gate + C2PA/IPTC embed (post-encode)
        Worker->>S3: PutObject previews/unsaved/{user_id}/{job_id}.webp
        Worker->>DB: Insert tryon_results (expires_at=+7d), generation_cache, status=succeeded
        loop Adaptive Polling
            SPA->>API: GET /api/v1/tryon/jobs/{job_id}
            API-->>SPA: 200 OK (status=succeeded, signed preview_url, AI badge)
        end
    end
```

---

## 4. Component Responsibility Table

| Component | Confirmed / Status | Core Responsibilities | Forbidden / Out-of-Scope Responsibilities |
| :--- | :--- | :--- | :--- |
| **React 19 + Vite SPA** | **Confirmed** | Responsive studio UI, direct S3 PUT uploads, job progress polling, `AI-Generated Preview` badge, outfit compare, onboarding. | Direct AWS S3 secret holding; client-side quota logic; AI inference. |
| **FastAPI Control Plane** | **Confirmed** | `/api/v1/` REST routing, Argon2id + Ed25519 JWT + authoritative `users.token_version` & `revoked_access_tokens` check (zero positive auth cache; clock-skew-immune), `S3 HeadObject` upload check, SSRF-hardened URL metadata, S3 signing (`5–15 min`), cache lookups + `tryon_jobs` audit rows, idempotent job submission. | Blocking on image decode/PIL/CUDA/S3 binary streaming; running PyTorch in API workers; positive caching auth state in Redis. |
| **PostgreSQL 16 + SQLAlchemy 2.0 + Alembic** | **Confirmed** | Authoritative ACID persistence for users (`token_version`), `refresh_tokens` (`issued_token_version`, Option B), `revoked_access_tokens`, profiles, `person_representations`, garments, jobs, results, cache keys, outfits, consents, `deletion_requests`, non-PII `audit_logs`, and composite tenant FKs. | Storing raw portrait/garment blobs, numpy tensors, or quota/billing tables. |
| **Redis / Valkey + Taskiq (`JobDispatcher`)** | **Confirmed** | Async CPU task brokering, conservative IP sliding-window rate limits, durable AOF fast-reject `revoked_jti` mirror (PostgreSQL `revoked_access_tokens` authoritative on restart/failover; fail-closed `503` on outage), queue backpressure depth gauges. | Positive auth caching (`auth_guard` removed), sole source of truth for `revoked_jti`, or durable job/outfit truth. |
| **CPU / Light-GPU Sanitization Workers** | **Recommended** | Sandboxed binary magic-byte + pixel cap + EXIF strip; OpenCV/YuNet/MediaPipe/DWPose gating; NSFW screening; `c2pa-python` signing; Vertex AI dispatch; 72h purge sweep. | Direct client HTTP serving. |
| **GPU Extraction & VTON Workers** | **Pending Benchmark** | `Grounded-SAM-2` + `BiRefNet` + `Florence-2` extraction/classification; self-hosted `FASHN VTON v1.5` (`segmentation_free=True`, **no** `fashn-human-parser`). | Running untrusted `AGPL-3.0` (`YOLO`, `NudeNet`) or `CC BY-NC` checkpoints. |
| **AWS S3 (`ap-south-1` Mumbai)** | **Recommended — Pending Validation** | Private storage for `staging/` (`24h`), `profiles/`, `garments/`, `previews/unsaved/` (`7d` TTL), `saved/`; pre-signed `PUT` (exact `Content-Length`, **PoC pending `M1.3`**) & short-TTL `GET` (`5m` portraits / `15m` previews; already-minted URLs bound by TTL or `DeleteObject`); zero public buckets. | Serving permanent public URLs; keeping unpurged object versions past 72h. |

---

## 5. Modular Monolith Structure & Core Port Interfaces

### 5.1 Backend Package Layout (`Modular Monolith`)
```text
backend/
  app/
    main.py                     # FastAPI app factory, CORS, OpenAPI, global error handlers
    core/                       # Config, Ed25519 JWT, Argon2id, Redis rate limit, structlog
    modules/
      auth/                     # /auth/*, users, user_identities, refresh_tokens
      profiles/                 # /profiles/*, upload-url, consent_records, repr status
      garments/                 # /garments/*, SSRF-safe import-url, confirmation, /wardrobe/*
      tryon/                    # /tryon/*, cache lookup, idempotency, backpressure check
      outfits/                  # /outfits/*, CopyObject promotion, side-by-side compare
      privacy/                  # /deletions/*, 72h purge orchestrator, non-PII audit logs
    ports/                      # Abstract Python Protocols (decoupled from concrete infra)
      job_dispatcher.py         # JobDispatcher Protocol
      tryon_provider.py         # TryOnProvider Protocol
      object_storage.py         # ObjectStoragePort Protocol
    adapters/
      taskiq_dispatcher.py      # Taskiq + Redis concrete implementation
      vertex_tryon_provider.py  # Vertex AI virtual-try-on-001 adapter (asia-southeast1)
      fashn_tryon_provider.py   # Self-hosted FASHN VTON v1.5 HTTP/gRPC worker adapter
      s3_storage.py             # aioboto3 / boto3 private S3 + KMS adapter
    workers/
      cpu_tasks.py              # Person validation, Vertex dispatch, C2PA sign, 72h purge
      gpu_service.py            # Standalone FastAPI/worker microservice on GPU nodes
```

### 5.2 Key Interface Contracts (Python `Protocol` Blueprints)

```python
from typing import Protocol, TypedDict, Literal
from uuid import UUID

class JobDispatcher(Protocol):
    """Port isolating domain modules from Taskiq/Redis or future Celery swaps (ADR-022)."""
    async def enqueue_person_validation(self, profile_id: UUID, upload_id: str) -> str: ...
    async def enqueue_garment_extraction(self, garment_id: UUID, upload_id: str, crop_bbox: list[float] | None) -> str: ...
    async def enqueue_tryon_job(self, job_id: UUID) -> str: ...
    async def enqueue_deletion_purge(self, deletion_request_id: UUID) -> str: ...
    async def get_tryon_queue_depth(self) -> int: ...


class TryOnProviderInput(TypedDict):
    job_id: str
    canonical_person_bytes: bytes
    pose_keypoints_json: dict | None
    clean_garment_bytes: bytes
    garment_mask_bytes: bytes | None
    target_width: int   # Proposed 768
    target_height: int  # Proposed 1024
    timeout_sec: int    # Proposed 90


class TryOnProviderOutput(TypedDict):
    image_bytes: bytes
    mime_type: Literal["image/webp", "image/jpeg", "image/png"]
    provider_model_version: str
    inference_ms: int
    estimated_cost_usd: float


class TryOnProvider(Protocol):
    """Port isolating Vertex AI testing provider from FASHN VTON v1.5 cutover (ADR-019)."""
    provider_name: str
    model_version: str

    async def generate(self, payload: TryOnProviderInput) -> TryOnProviderOutput: ...
    async def health_check(self) -> bool: ...
```

---

## 6. AI Pipelines, Caching & Failure Strategy (`AI_ENGINE_SPEC.md`)

### 6.1 Person Representation & Garment Intelligence Separation
- **Person Preprocessing (`FR-PROF-004`):** Runs once per uploaded profile photo: sandboxed decode/EXIF strip → resolution/blur/lighting check → `YuNet` + `MediaPipe` face/pose/mirror-selfie occlusion gate → `NSFW` check → precompute `768×1024` canonical portrait + `DWPose ONNX` JSON + `BiRefNet` masks in S3 `profiles/{user_id}/{profile_id}/repr/`.
- **Garment Isolation (`FR-GARM-004`):** On upload confirm, run `BiRefNet` (flat-lay) or `Grounded-SAM-2` + `BiRefNet` (model-worn) + `Florence-2` / `SigLIP 2`. Confidence below threshold (`TQ-007`) pauses in `needs_confirmation` so user inspects crop/mask or supplies a cleaner photo. Category defaults to `is_tryon_supported = true` strictly for V1 tops (`T-Shirts`, `Shirts`, `Polo Shirts`, `Sweatshirts`).

### 6.2 Hybrid Try-On Path (`ADR-019` — Pending Benchmark & Governance)
- **Testing Default (`Vertex AI virtual-try-on-001` in `asia-southeast1`):** Zero GPU ops, zero cold starts, native `768×1024` support. Blocked for real user portraits until `TQ-009A` verifies GCP CDPA zero-training/no-retention config and Mumbai→Singapore RTT. Must be superseded/migrated prior to **March 15, 2027 retirement**.
- **Parallel Benchmark / Cutover (`Self-Hosted FASHN VTON v1.5`, `Apache-2.0`):** `~972M` pixel-space MMDiT deployed strictly with `segmentation_free=True` and **`fashn-human-parser` stripped** (`TQ-004`). Evaluated on L4/A10G (`TQ-009B`, `TQ-016`) against identity, body proportion, skin-tone, and `768×1024` sharpness targets.

### 6.3 Failure Handling, Timeout & Configurable Backpressure
- **Transient Error Policy (`ADR-011` — Proposed):** Network drops, provider HTTP `429/502/503`, or GPU worker preemption trigger **1 proposed automatic retry** (`attempt_count <= 2`, `status = retrying`).
- **Hard Timeout (`ADR-010` — Proposed):** Taskiq soft/hard execution limit of `90 s` marks uncompleted jobs `timed_out` cleanly; users see clear retry button with zero penalties.
- **Dead-Letter Tracking:** Exhausted worker exceptions log structured errors + push task metadata to Redis DLQ list (`fitmirror:dlq`) for operator triage without leaking user portraits.
- **Configurable Queue Backpressure (`NFR-AVAIL-001`):** `QueueBackpressurePolicy` reads configurable thresholds (`MAX_QUEUED_JOBS` / `MAX_QUEUE_AGE_SEC`) from environment config calibrated during Phase 3 load tests rather than hardcoded arbitrary numbers, returning `503 SERVICE_BUSY` + `Retry-After` only when workers saturate.

### 6.4 Idempotency, Concurrent Requests, Cache-Hit Audit & Auth Guard Consistency
- **Every Try-On Request Audited:** Both cache-hit and cache-miss paths persist a `tryon_jobs` row (`status = 'succeeded', cache_hit = TRUE, cached_result_id` on hit; `status = 'queued'` on miss) unless the client replays an identical `Idempotency-Key` (returns existing `job_id`; mismatched payload on reused key returns `409 IDEMPOTENCY_KEY_CONFLICT`).
- **Concurrent Identical Requests:** Distinct/absent `Idempotency-Key` requests run freely without quota barriers; when cache is populated upon completion, `generation_cache` upserts atomically.
- **Upload Integrity (`Unverified PoC Required in M1.3`):** Client-declared `byte_size` and MIME type are never trusted; SigV4 `PUT` signing of `Content-Length` + `Content-Type` against browser CORS requires empirical PoC verification in `M1.3` (with `S3 Presigned POST` `content-length-range` as fallback), `confirm` verifies `pending_upload_id`, `pending_upload_sha256` checksum (when supplied), and `S3 HeadObject`, and sanitization workers verify magic bytes + pixel decode.
- **JWT & Signed URL Realism:** PostgreSQL `users.token_version` (sole monotonic ordering mechanism, avoiding container/RDS clock skew) + `revoked_access_tokens` + `refresh_tokens.issued_token_version` (`FOR SHARE` serialization) paired with durable AOF Redis `revoked_jti` fast-reject guarantees immediate revocation across `logout`, `logout all`, concurrent `login`/`logout-all`, replay, suspension, and deletion—remaining immune to Redis failover data loss while failing closed (`503`) if PostgreSQL or Redis fails. Existing S3 pre-signed URLs cannot be instantaneously revoked by Postgres flags alone and remain capped by `5–15 min` TTLs or earlier async `DeleteObject`.

---

## 7. Integration With the Existing Phase 1 React Frontend

The Phase 1 codebase ([src/types/index.ts](file:///E:/dp/projects/fitcheck/src/types/index.ts), [src/store/useAppStore.ts](file:///E:/dp/projects/fitcheck/src/store/useAppStore.ts)) already abstracts services so Phase 3 implementation swaps adapters cleanly without rewriting UI layouts:
1. Create an `ApiClient` (using native `fetch` with automatic `401` single-flight refresh via `/api/v1/auth/refresh`) and `ApiTryOnService implements ITryOnService`.
2. In the Virtual Try-On workspace (`VirtualTryOnPage`), disable V1-excluded controls cleanly with informative tooltips (`Blazers`, `Trousers`, `Sleeves`, `Tucking`, `Layering` marked *"Coming in Post-V1"* per `ADR-008`, `ADR-009`) while keeping all wardrobe cards inspectable.
3. Replace LocalStorage reads/writes in `wardrobeService.ts` and `outfitService.ts` with `/api/v1/wardrobe` and `/api/v1/outfits` calls, rendering signed URLs + the `AI-Generated Preview` badge (`ADR-021`).

---

## 8. Observability, Environments, Deployment & Scalability

### 8.1 Separated SLO Telemetry & Operational Monitoring (`NFR-AVAIL-001`, `ADR-013`)
Instrumentation tracks three **independent** reliability metrics (Prometheus / OpenTelemetry + Grafana or CloudWatch):
1. **API Control-Plane Availability:** `%` non-5xx responses across `/api/v1/` (Provisional targets: `99.0%` testing / `99.5%` post-testing).
2. **External AI Provider Availability:** Vertex AI / GPU Worker HTTP success ratio excluding user validation `4xx`.
3. **Successful Generation Rate:** `%` of accepted `tryon_jobs` finishing `succeeded` (including proposed 1× retry, excluding moderation blocks).
- **Administrative Spend Alerts (`ADR-013`):** Track per-job `estimated_cost_usd`, daily Vertex AI call count, AWS ECS/RDS/S3/KMS spend, and trigger **operator email/Slack alerts** at informational thresholds—**never** shutting down user generations automatically.

### 8.2 Environment Matrix (`Dev`, `Testing`, `Production`)
| Dimension | Local Dev (`Docker Compose`) | Testing Environment (Unrestricted QA) | Scaled Production Baseline (`500–2k MAU`, Est.) |
| :--- | :--- | :--- | :--- |
| **API + CPU Taskiq** | Local FastAPI + `taskiq-worker` containers | AWS Mumbai (`ap-south-1` ECS/EC2 `t4g.small` est.) | Auto-scaling ECS Fargate / EC2 (`>= 2` AZ tasks) |
| **PostgreSQL** | Local Postgres 16 container | Managed RDS `db.t4g.micro` (`ap-south-1` rec.) | RDS `db.t4g.small+` (Multi-AZ optional) + disclosed PITR |
| **Redis / Valkey** | Local Redis 7 container | Managed ElastiCache `t4g.micro` or Valkey container (AOF enabled) | Dedicated HA Valkey/Redis + AOF/TLS |
| **Object Storage** | Local MinIO S3-compatible bucket | Private AWS S3 (`ap-south-1` rec.) | Private AWS S3 (`ap-south-1` rec.) + lifecycle rules |
| **VTON Compute** | Mock / Stub or test GCP project | Vertex AI `virtual-try-on-001` (`asia-southeast1`) + L4/A10G spike | Best validated engine: e.g., Warm India L4 + Serverless GPU burst (`ADR-019`) |

### 8.3 Scalability Characteristics (`ADR-013`)
- **Horizontal API Scaling:** FastAPI is 100% stateless (JWT validated locally via public Ed25519 key; sessions/rate limits live in Postgres/Redis).
- **Worker Pool Separation:** CPU preprocessing (`cpu_tasks`) and heavy PyTorch models (`gpu_service`) run on independent Taskiq queues/workers so slow `12s` inference never delays `25ms` image validation or 72h deletion jobs.
- **Unrestricted Multi-Account & Concurrent Burst Support:** Baseline target `500–2,000 MAU`, `~500 daily gens`, and `5–10` concurrent jobs scales linearly by adding GPU worker replicas (`1..N`) or letting Vertex AI handle burst concurrency up to GCP project QPM quotas (configured prior to scaling).
