"""M2.2 VTON side-by-side benchmark, ADR-010 blind human rubric, and concurrency harness."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.core.config import Settings
from app.modules.tryon.providers import (
    _check_cuda_available,
    query_cuda_peak_vram_mb,
)
from app.ports.tryon_provider import (
    ProviderTimeoutError,
    ProviderUnavailableError,
    ProviderUnconfiguredError,
    TryOnGenerationRequest,
    TryOnProviderError,
    TryOnProviderPort,
)

VtonExecutionOrigin = Literal["mock_provider", "local_gpu", "cloud_provider", "unavailable"]

# Confirmed ADR-010 human evaluation hierarchy weights (sum == 1.00)
ADR010_RUBRIC_WEIGHTS: dict[str, float] = {
    "facial_identity": 0.35,
    "body_proportions": 0.25,
    "skin_tone": 0.15,
    "garment_appearance": 0.15,
    "small_details": 0.10,
}


class VtonPairSample(BaseModel):
    """Single person + garment evaluation pair for VTON provider benchmarking."""

    pair_id: str = Field(min_length=1)
    person_image_path: str = Field(min_length=1)
    garment_image_path: str = Field(min_length=1)
    garment_category: str = "upper_body"
    garment_subcategory: str = "Formal Shirts"
    framing_type: Literal["upper_body", "full_body"] = "upper_body"
    target_resolution: Literal["576x864", "768x1024"] = "768x1024"


class VtonBenchmarkManifest(BaseModel):
    """Consented manifest for TQ-009A/B VTON latency, VRAM & quality benchmarking."""

    dataset_id: str = Field(min_length=1)
    dataset_kind: Literal["vton_benchmark"] = "vton_benchmark"
    source_name: str = Field(min_length=1)
    license_name: str = Field(min_length=1)
    consent_basis: str = Field(min_length=1)
    permitted_usage: str = Field(min_length=1)
    is_synthetic_smoke: bool = False
    pairs: list[VtonPairSample] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_manifest(self) -> VtonBenchmarkManifest:
        if not self.is_synthetic_smoke:
            forbidden = ("unconsented", "scraped", "none", "unknown")
            lowered = f"{self.consent_basis} {self.license_name} {self.permitted_usage}".lower()
            for word in forbidden:
                if word in lowered:
                    raise ValueError(
                        f"Real VTON benchmark manifest rejected due to {word!r} metadata."
                    )
        for pair in self.pairs:
            if pair.person_image_path.startswith(("http://", "https://")) or (
                pair.garment_image_path.startswith(("http://", "https://"))
            ):
                raise ValueError("Benchmark manifest must reference local files only.")
        return self


@dataclass(frozen=True, slots=True)
class ResolvedVtonManifest:
    """Verified local file availability for VTON pairs."""

    manifest: VtonBenchmarkManifest
    base_dir: Path
    present_indices: list[int]
    missing_pair_ids: list[str]

    @property
    def dataset_status(self) -> Literal["complete", "partial_missing_files", "unavailable"]:
        if len(self.manifest.pairs) == 0 or len(self.present_indices) == 0:
            return "unavailable"
        if self.missing_pair_ids:
            return "partial_missing_files"
        return "complete"


def load_vton_manifest(path: str | Path) -> ResolvedVtonManifest:
    """Load and check local file presence for a VTON benchmark manifest."""
    manifest_file = Path(path).resolve()
    raw = json.loads(manifest_file.read_text(encoding="utf-8"))
    manifest = VtonBenchmarkManifest.model_validate(raw)
    base_dir = manifest_file.parent

    present: list[int] = []
    missing: list[str] = []
    for idx, pair in enumerate(manifest.pairs):
        p_path = Path(pair.person_image_path)
        g_path = Path(pair.garment_image_path)
        resolved_p = p_path if p_path.is_absolute() else (base_dir / p_path).resolve()
        resolved_g = g_path if g_path.is_absolute() else (base_dir / g_path).resolve()
        if resolved_p.is_file() and resolved_g.is_file():
            present.append(idx)
        else:
            missing.append(pair.pair_id)

    return ResolvedVtonManifest(
        manifest=manifest,
        base_dir=base_dir,
        present_indices=present,
        missing_pair_ids=missing,
    )


def compute_percentile(values: list[float], pct: float) -> float | None:
    """Compute exact linear-interpolated percentile (0-100) for non-empty latency samples."""
    if not values:
        return None
    ordered = sorted(float(v) for v in values)
    if len(ordered) == 1:
        return round(ordered[0], 3)
    rank = (max(0.0, min(100.0, pct)) / 100.0) * (len(ordered) - 1)
    lo = int(math.floor(rank))
    hi = int(math.ceil(rank))
    if lo == hi:
        return round(ordered[lo], 3)
    frac = rank - lo
    return round(ordered[lo] + frac * (ordered[hi] - ordered[lo]), 3)


class VtonProviderBenchmarkResult(BaseModel):
    """Per-provider side-by-side timing, VRAM, and reliability metrics."""

    provider_id: str
    model_version: str
    execution_origin: VtonExecutionOrigin
    target_resolution: str
    total_pairs: int
    evaluated_pairs: int
    succeeded_count: int = 0
    failed_count: int = 0
    timeout_count: int = 0
    unconfigured_or_unavailable_count: int = 0
    successful_generation_rate: float | None = None
    failure_rate: float | None = None
    timeout_rate: float | None = None
    cold_start_latency_ms: float | None = None
    warm_mean_latency_ms: float | None = None
    p50_latency_ms: float | None = None
    p95_latency_ms: float | None = None
    cuda_available: bool = False
    peak_vram_mb: float | None = None
    unavailable_reason: str | None = None


class VtonBenchmarkReport(BaseModel):
    """Combined side-by-side VTON comparison output."""

    dataset_id: str
    dataset_status: Literal["complete", "partial_missing_files", "unavailable"]
    is_synthetic_smoke: bool
    missing_pair_ids: list[str] = Field(default_factory=list)
    results: list[VtonProviderBenchmarkResult] = Field(default_factory=list)


async def benchmark_vton_providers(
    manifest_or_path: str | Path | ResolvedVtonManifest,
    *,
    providers: list[tuple[TryOnProviderPort, VtonExecutionOrigin]],
    target_resolution_override: str | None = None,
    timeout_seconds: float = 90.0,
) -> VtonBenchmarkReport:
    """Measure side-by-side VTON latency, VRAM & success while labeling execution origin."""
    resolved = (
        manifest_or_path
        if isinstance(manifest_or_path, ResolvedVtonManifest)
        else load_vton_manifest(manifest_or_path)
    )
    manifest = resolved.manifest
    cuda_ok = _check_cuda_available()
    results: list[VtonProviderBenchmarkResult] = []

    for provider, declared_origin in providers:
        latencies_ms: list[float] = []
        succeeded = failed = timeouts = unavail = 0
        unavail_reason: str | None = None

        for idx in resolved.present_indices:
            pair = manifest.pairs[idx]
            p_path = Path(pair.person_image_path)
            g_path = Path(pair.garment_image_path)
            person_bytes = (
                p_path if p_path.is_absolute() else (resolved.base_dir / p_path)
            ).read_bytes()
            garment_bytes = (
                g_path if g_path.is_absolute() else (resolved.base_dir / g_path)
            ).read_bytes()
            res_str = target_resolution_override or pair.target_resolution

            req = TryOnGenerationRequest(
                person_image_bytes=person_bytes,
                garment_image_bytes=garment_bytes,
                garment_category=pair.garment_category,
                garment_subcategory=pair.garment_subcategory,
                framing_type=pair.framing_type,
                target_resolution=res_str,
            )

            t0 = time.perf_counter()
            try:
                await asyncio.wait_for(provider.generate(req), timeout=timeout_seconds)
                latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                succeeded += 1
            except (ProviderUnconfiguredError, ProviderUnavailableError) as exc:
                unavail += 1
                unavail_reason = exc.message
            except (TimeoutError, ProviderTimeoutError):
                latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                timeouts += 1
            except TryOnProviderError:
                latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                failed += 1

        executed = succeeded + failed + timeouts
        effective_origin: VtonExecutionOrigin = (
            "unavailable"
            if resolved.dataset_status == "unavailable" or (executed == 0 and unavail > 0)
            else declared_origin
        )

        cold_ms = round(latencies_ms[0], 3) if latencies_ms else None
        warm_ms = (
            round(sum(latencies_ms[1:]) / len(latencies_ms[1:]), 3)
            if len(latencies_ms) > 1
            else None
        )
        vram_mb = (
            query_cuda_peak_vram_mb()
            if (effective_origin == "local_gpu" and cuda_ok and succeeded > 0)
            else None
        )

        results.append(
            VtonProviderBenchmarkResult(
                provider_id=provider.provider_id,
                model_version=provider.model_version,
                execution_origin=effective_origin,
                target_resolution=target_resolution_override or "manifest_default",
                total_pairs=len(manifest.pairs),
                evaluated_pairs=len(resolved.present_indices),
                succeeded_count=succeeded,
                failed_count=failed,
                timeout_count=timeouts,
                unconfigured_or_unavailable_count=unavail,
                successful_generation_rate=(
                    round(float(succeeded) / float(executed), 4) if executed > 0 else None
                ),
                failure_rate=(
                    round(float(failed) / float(executed), 4) if executed > 0 else None
                ),
                timeout_rate=(
                    round(float(timeouts) / float(executed), 4) if executed > 0 else None
                ),
                cold_start_latency_ms=cold_ms,
                warm_mean_latency_ms=warm_ms,
                p50_latency_ms=compute_percentile(latencies_ms, 50.0),
                p95_latency_ms=compute_percentile(latencies_ms, 95.0),
                cuda_available=cuda_ok,
                peak_vram_mb=vram_mb,
                unavailable_reason=unavail_reason,
            )
        )

    return VtonBenchmarkReport(
        dataset_id=manifest.dataset_id,
        dataset_status=resolved.dataset_status,
        is_synthetic_smoke=manifest.is_synthetic_smoke,
        missing_pair_ids=resolved.missing_pair_ids,
        results=results,
    )


# --- ADR-010 Blind Human Evaluation Rubric ---


class BlindEvaluationItem(BaseModel):
    """Single anonymized comparison slot shown to a human evaluator."""

    blind_sample_id: str
    pair_id: str
    candidate_slot: str
    artifact_ref: str
    facial_identity: float | None = Field(default=None, ge=1.0, le=5.0)
    body_proportions: float | None = Field(default=None, ge=1.0, le=5.0)
    skin_tone: float | None = Field(default=None, ge=1.0, le=5.0)
    garment_appearance: float | None = Field(default=None, ge=1.0, le=5.0)
    small_details: float | None = Field(default=None, ge=1.0, le=5.0)
    evaluator_id: str | None = None
    notes: str | None = None


class BlindProviderMappingRow(BaseModel):
    """Unblinding key kept hidden from evaluators until scoring aggregation."""

    blind_sample_id: str
    pair_id: str
    candidate_slot: str
    provider_id: str
    model_version: str


class BlindEntryWeightedScore(BaseModel):
    """Weighted ADR-010 score for a single blind evaluator response."""

    blind_sample_id: str
    evaluator_id: str | None
    is_complete: bool
    missing_criteria: list[str]
    strict_weighted_score: float | None
    partial_normalized_score: float | None
    available_weight_sum: float


class ProviderHumanScoreSummary(BaseModel):
    """Aggregated blind evaluation scores per candidate provider."""

    provider_id: str
    total_responses: int
    complete_responses: int
    incomplete_responses: int
    mean_strict_weighted_score: float | None
    mean_partial_normalized_score: float | None
    criteria_means: dict[str, float | None]


class BlindEvaluationAggregateReport(BaseModel):
    """Full ADR-010 blind human evaluation scoring report."""

    rubric_weights: dict[str, float]
    total_entries: int
    unmapped_entries: int
    provider_summaries: dict[str, ProviderHumanScoreSummary]
    scored_entries: list[BlindEntryWeightedScore]


def export_blind_evaluation_sheet(
    pairs: list[str],
    provider_labels: list[tuple[str, str]],
) -> tuple[list[BlindEvaluationItem], list[BlindProviderMappingRow]]:
    """Create deterministic anonymized A/B slots hiding provider identity from raters."""
    items: list[BlindEvaluationItem] = []
    mapping: list[BlindProviderMappingRow] = []
    for pair_id in pairs:
        # Deterministic per-pair ordering permutation so Slot A isn't always the same provider
        digest = int(hashlib.sha256(pair_id.encode("utf-8")).hexdigest()[:8], 16)
        rotated = (
            list(provider_labels)
            if len(provider_labels) < 2 or digest % 2 == 0
            else list(reversed(provider_labels))
        )
        for slot_idx, (prov_id, model_ver) in enumerate(rotated):
            slot_char = chr(ord("A") + slot_idx)
            blind_id = f"{pair_id}__slot_{slot_char}"
            items.append(
                BlindEvaluationItem(
                    blind_sample_id=blind_id,
                    pair_id=pair_id,
                    candidate_slot=slot_char,
                    artifact_ref=f"blind_renders/{blind_id}.webp",
                )
            )
            mapping.append(
                BlindProviderMappingRow(
                    blind_sample_id=blind_id,
                    pair_id=pair_id,
                    candidate_slot=slot_char,
                    provider_id=prov_id,
                    model_version=model_ver,
                )
            )
    return items, mapping


def compute_blind_entry_score(entry: BlindEvaluationItem) -> BlindEntryWeightedScore:
    """Compute ADR-010 35/25/15/15/10 score while preserving strict missing-score safety."""
    missing: list[str] = []
    weighted_sum = 0.0
    weight_present = 0.0

    for criterion, weight in ADR010_RUBRIC_WEIGHTS.items():
        val = getattr(entry, criterion)
        if val is None:
            missing.append(criterion)
        else:
            weighted_sum += float(val) * weight
            weight_present += weight

    is_complete = len(missing) == 0
    strict_score = round(weighted_sum, 4) if is_complete else None
    partial_score = round(weighted_sum / weight_present, 4) if weight_present > 0 else None

    return BlindEntryWeightedScore(
        blind_sample_id=entry.blind_sample_id,
        evaluator_id=entry.evaluator_id,
        is_complete=is_complete,
        missing_criteria=missing,
        strict_weighted_score=strict_score,
        partial_normalized_score=partial_score,
        available_weight_sum=round(weight_present, 4),
    )


def score_blind_human_evaluations(
    entries: list[BlindEvaluationItem],
    mapping: list[BlindProviderMappingRow],
) -> BlindEvaluationAggregateReport:
    """Aggregate blind evaluator scores strictly against hidden provider mapping."""
    key_by_blind = {m.blind_sample_id: m.provider_id for m in mapping}
    scored_entries: list[BlindEntryWeightedScore] = []
    grouped: dict[str, dict[str, Any]] = {}
    unmapped = 0

    for entry in entries:
        scored = compute_blind_entry_score(entry)
        scored_entries.append(scored)
        prov_id = key_by_blind.get(entry.blind_sample_id)
        if prov_id is None:
            unmapped += 1
            continue

        bucket = grouped.setdefault(
            prov_id,
            {
                "total": 0,
                "complete": 0,
                "incomplete": 0,
                "strict": [],
                "partial": [],
                "criteria": {k: [] for k in ADR010_RUBRIC_WEIGHTS},
            },
        )
        bucket["total"] += 1
        if scored.is_complete:
            bucket["complete"] += 1
            if scored.strict_weighted_score is not None:
                bucket["strict"].append(scored.strict_weighted_score)
        else:
            bucket["incomplete"] += 1

        if scored.partial_normalized_score is not None:
            bucket["partial"].append(scored.partial_normalized_score)
        for criterion in ADR010_RUBRIC_WEIGHTS:
            v = getattr(entry, criterion)
            if v is not None:
                bucket["criteria"][criterion].append(float(v))

    summaries: dict[str, ProviderHumanScoreSummary] = {}
    for prov_id, b in grouped.items():
        summaries[prov_id] = ProviderHumanScoreSummary(
            provider_id=prov_id,
            total_responses=b["total"],
            complete_responses=b["complete"],
            incomplete_responses=b["incomplete"],
            mean_strict_weighted_score=(
                round(sum(b["strict"]) / len(b["strict"]), 4) if b["strict"] else None
            ),
            mean_partial_normalized_score=(
                round(sum(b["partial"]) / len(b["partial"]), 4) if b["partial"] else None
            ),
            criteria_means={
                c: (round(sum(vals) / len(vals), 4) if vals else None)
                for c, vals in b["criteria"].items()
            },
        )

    return BlindEvaluationAggregateReport(
        rubric_weights=dict(ADR010_RUBRIC_WEIGHTS),
        total_entries=len(entries),
        unmapped_entries=unmapped,
        provider_summaries=summaries,
        scored_entries=scored_entries,
    )


# --- Step 5: Concurrency & Queue Backpressure Benchmark (NFR-AVAIL-001) ---


class ConcurrencyJobTelemetry(BaseModel):
    """Per-job wait, execution, and completion timings during concurrency benchmark."""

    job_index: int
    status: Literal["succeeded", "failed", "timed_out"]
    queue_wait_ms: float
    execution_ms: float
    total_completion_ms: float


class ConcurrencyBenchmarkReport(BaseModel):
    """Summary of concurrent burst throughput & evidence-based backpressure advice."""

    execution_origin: VtonExecutionOrigin
    provider_id: str
    concurrency: int
    total_jobs: int
    worker_slots: int
    timeout_seconds: float
    wall_time_ms: float
    throughput_jobs_per_sec: float
    succeeded_count: int
    failed_count: int
    timeout_count: int
    failure_rate: float
    timeout_rate: float
    mean_queue_wait_ms: float | None
    p95_queue_wait_ms: float | None
    p50_completion_ms: float | None
    p95_completion_ms: float | None
    saturation_detected: bool
    recommended_backpressure_threshold: int
    recommendation_rationale: str


def compute_recommended_backpressure_threshold(
    *,
    worker_slots: int,
    p50_execution_ms: float | None,
    timeout_seconds: float,
    configured_default: int = 200,
) -> tuple[int, str]:
    """Compute evidence-based queue depth cap preventing queue wait from breaching timeout."""
    if p50_execution_ms is None or p50_execution_ms <= 0:
        return (
            configured_default,
            "No completed job timing available; retaining conservative configured default.",
        )

    # Keep queued wait safely below 65% of the hard job timeout window (`NFR-AVAIL-001`)
    budget_ms = timeout_seconds * 1000.0 * 0.65
    batches = max(1, int(math.floor(budget_ms / max(p50_execution_ms, 1.0))))
    recommended = max(worker_slots, min(configured_default, worker_slots * batches))
    rationale = (
        f"With worker_slots={worker_slots} and P50 execution={p50_execution_ms:.1f}ms vs "
        f"timeout={timeout_seconds:.0f}s (budget={budget_ms:.0f}ms), admitting up to "
        f"{recommended} queued jobs keeps wait within timeout; confirm on live GPU before prod."
    )
    return recommended, rationale


async def run_concurrency_benchmark(
    *,
    provider: TryOnProviderPort,
    execution_origin: VtonExecutionOrigin,
    concurrency: int = 5,
    total_jobs: int = 10,
    worker_slots: int = 2,
    timeout_seconds: float = 90.0,
    settings: Settings | None = None,
    request_factory: Callable[[int], TryOnGenerationRequest] | None = None,
) -> ConcurrencyBenchmarkReport:
    """Benchmark 5-10+ concurrent jobs via semaphore worker pool without cloud calls."""
    sem = asyncio.Semaphore(max(1, worker_slots))
    launch_gate = asyncio.Semaphore(max(1, concurrency))
    active_default = settings.tryon_queue_backpressure_threshold if settings else 200

    def _default_req(_idx: int) -> TryOnGenerationRequest:
        return TryOnGenerationRequest(
            person_image_bytes=b"bench-person",
            garment_image_bytes=b"bench-garment",
            garment_category="upper_body",
            garment_subcategory="T-Shirts",
            framing_type="upper_body",
            target_resolution="768x1024",
        )

    make_req = request_factory or _default_req

    async def _run_one(idx: int) -> ConcurrencyJobTelemetry:
        async with launch_gate:
            enqueued_t = time.perf_counter()
            async with sem:
                started_t = time.perf_counter()
                queue_wait_ms = (started_t - enqueued_t) * 1000.0
                status: Literal["succeeded", "failed", "timed_out"] = "succeeded"
                try:
                    await asyncio.wait_for(
                        provider.generate(make_req(idx)), timeout=timeout_seconds
                    )
                except (TimeoutError, ProviderTimeoutError):
                    status = "timed_out"
                except TryOnProviderError:
                    status = "failed"
                ended_t = time.perf_counter()
                exec_ms = (ended_t - started_t) * 1000.0
                return ConcurrencyJobTelemetry(
                    job_index=idx,
                    status=status,
                    queue_wait_ms=queue_wait_ms,
                    execution_ms=exec_ms,
                    total_completion_ms=(ended_t - enqueued_t) * 1000.0,
                )

    wall_t0 = time.perf_counter()
    jobs_out = await asyncio.gather(*(_run_one(i) for i in range(max(1, total_jobs))))
    wall_ms = (time.perf_counter() - wall_t0) * 1000.0

    succeeded = sum(1 for j in jobs_out if j.status == "succeeded")
    failed = sum(1 for j in jobs_out if j.status == "failed")
    timeouts = sum(1 for j in jobs_out if j.status == "timed_out")
    n = len(jobs_out)

    queue_waits = [j.queue_wait_ms for j in jobs_out]
    exec_times = [j.execution_ms for j in jobs_out]
    completions = [j.total_completion_ms for j in jobs_out]

    mean_wait = round(sum(queue_waits) / n, 3) if n > 0 else None
    p95_wait = compute_percentile(queue_waits, 95.0)
    p50_exec = compute_percentile(exec_times, 50.0)
    p50_comp = compute_percentile(completions, 50.0)
    p95_comp = compute_percentile(completions, 95.0)

    saturation = bool(
        timeouts > 0 or (p95_wait is not None and p50_exec is not None and p95_wait > p50_exec)
    )
    rec_threshold, rec_rationale = compute_recommended_backpressure_threshold(
        worker_slots=max(1, worker_slots),
        p50_execution_ms=p50_exec,
        timeout_seconds=timeout_seconds,
        configured_default=active_default,
    )

    return ConcurrencyBenchmarkReport(
        execution_origin=execution_origin,
        provider_id=provider.provider_id,
        concurrency=concurrency,
        total_jobs=n,
        worker_slots=worker_slots,
        timeout_seconds=timeout_seconds,
        wall_time_ms=round(wall_ms, 3),
        throughput_jobs_per_sec=round(float(n) / max(wall_ms / 1000.0, 1e-6), 4),
        succeeded_count=succeeded,
        failed_count=failed,
        timeout_count=timeouts,
        failure_rate=round(float(failed) / float(n), 4),
        timeout_rate=round(float(timeouts) / float(n), 4),
        mean_queue_wait_ms=mean_wait,
        p95_queue_wait_ms=p95_wait,
        p50_completion_ms=p50_comp,
        p95_completion_ms=p95_comp,
        saturation_detected=saturation,
        recommended_backpressure_threshold=rec_threshold,
        recommendation_rationale=rec_rationale,
    )
