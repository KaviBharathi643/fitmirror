"""Tests for M2.2 FashnVtonTryOnProvider, eval-vton benchmark, ADR-010 rubric & concurrency."""

from __future__ import annotations

import asyncio
import json
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from app.core.config import Settings
from app.evaluation.cli import _run_async
from app.evaluation.vton_benchmark import (
    ADR010_RUBRIC_WEIGHTS,
    BlindEvaluationItem,
    benchmark_vton_providers,
    compute_blind_entry_score,
    compute_percentile,
    export_blind_evaluation_sheet,
    run_concurrency_benchmark,
    score_blind_human_evaluations,
)
from app.modules.tryon.providers import (
    CommercialLicenseViolationError,
    FashnVtonTryOnProvider,
    VertexAITryOnProvider,
    assert_no_banned_fashn_human_parser,
    resolve_tryon_provider,
)
from app.ports.tryon_provider import (
    ProviderRejectedInputError,
    ProviderTimeoutError,
    ProviderTransientError,
    ProviderUnavailableError,
    ProviderUnconfiguredError,
    TryOnGenerationRequest,
    TryOnGenerationResponse,
    TryOnProviderPort,
)


def _sample_png_bytes(width: int = 32, height: int = 48) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), (120, 140, 160)).save(buf, format="PNG")
    return buf.getvalue()


def test_banned_fashn_human_parser_guard() -> None:
    assert_no_banned_fashn_human_parser()

    with pytest.raises(CommercialLicenseViolationError):
        assert_no_banned_fashn_human_parser(installed_packages={"torch", "fashn-human-parser"})

    with pytest.raises(CommercialLicenseViolationError):
        assert_no_banned_fashn_human_parser(
            installed_packages=set(),
            loaded_modules={"fashn_human_parser": object()},
        )

    with pytest.raises(CommercialLicenseViolationError):
        assert_no_banned_fashn_human_parser(
            installed_packages=set(),
            module_spec_lookup=lambda name: object() if name == "fashn_human_parser" else None,
        )


@pytest.mark.asyncio
async def test_fashn_provider_enforces_weights_cuda_resolution_and_segmentation_free(
    tmp_path: Path,
) -> None:
    base_req = TryOnGenerationRequest(
        person_image_bytes=b"person",
        garment_image_bytes=b"garment",
        garment_category="upper_body",
        garment_subcategory="T-Shirts",
        framing_type="upper_body",
        target_resolution="768x1024",
    )

    unconf = FashnVtonTryOnProvider(Settings())
    assert isinstance(unconf, TryOnProviderPort)
    assert unconf.provider_id == "fashn_vton_1_5"
    resolved_fashn = resolve_tryon_provider(Settings(), provider_override="fashn_vton_1_5")
    assert isinstance(resolved_fashn, FashnVtonTryOnProvider)

    with pytest.raises(ProviderUnconfiguredError):
        await unconf.generate(base_req)

    # Create weights file cleanly
    weights = tmp_path / "fashn-vton-v1.5.safetensors"
    weights.write_bytes(b"weights")

    # Enforce segmentation_free=True on settings and customization
    seg_disabled = FashnVtonTryOnProvider(
        Settings(fashn_vton_weights_path=str(weights), fashn_segmentation_free=False)
    )
    with pytest.raises(ProviderRejectedInputError) as exc_info:
        await seg_disabled.generate(base_req)
    assert exc_info.value.code == "SEGMENTATION_FREE_REQUIRED"

    with pytest.raises(ProviderRejectedInputError) as exc_req:
        await FashnVtonTryOnProvider(Settings(fashn_vton_weights_path=str(weights))).generate(
            TryOnGenerationRequest(
                person_image_bytes=b"p",
                garment_image_bytes=b"g",
                garment_category="upper_body",
                garment_subcategory="T-Shirts",
                framing_type="upper_body",
                customization={"segmentation_free": False},
            )
        )
    assert exc_req.value.code == "SEGMENTATION_FREE_REQUIRED"

    # Reject unsupported resolution cleanly
    with pytest.raises(ProviderRejectedInputError) as exc_res:
        await FashnVtonTryOnProvider(Settings(fashn_vton_weights_path=str(weights))).generate(
            TryOnGenerationRequest(
                person_image_bytes=b"p",
                garment_image_bytes=b"g",
                garment_category="upper_body",
                garment_subcategory="T-Shirts",
                framing_type="upper_body",
                target_resolution="1024x1024",
            )
        )
    assert exc_res.value.code == "UNSUPPORTED_RESOLUTION"

    # Missing PyTorch/CUDA runtime returns honest ProviderUnavailableError
    no_gpu = FashnVtonTryOnProvider(
        Settings(fashn_vton_weights_path=str(weights)),
        cuda_checker=lambda: False,
    )
    with pytest.raises(ProviderUnavailableError):
        await no_gpu.generate(base_req)

    # Configured resolution normalization with injected runner (576x864 and 768x1024)
    sample_out = _sample_png_bytes(64, 96)
    runner_provider = FashnVtonTryOnProvider(
        Settings(fashn_vton_weights_path=str(weights)),
        inference_runner=lambda _req, _sz, _seg_free: sample_out,
    )
    out_576 = await runner_provider.generate(
        TryOnGenerationRequest(
            person_image_bytes=b"p",
            garment_image_bytes=b"g",
            garment_category="upper_body",
            garment_subcategory="Polo Shirts",
            framing_type="upper_body",
            target_resolution="576x864",
        )
    )
    assert (out_576.width_px, out_576.height_px) == (576, 864)
    assert out_576.provider_id == "fashn_vton_1_5"

    out_768 = await runner_provider.generate(base_req)
    assert (out_768.width_px, out_768.height_px) == (768, 1024)


@pytest.mark.asyncio
async def test_eval_vton_benchmark_latency_p50_p95_failures_and_origins(tmp_path: Path) -> None:
    assert compute_percentile([10.0, 20.0, 30.0, 40.0, 100.0], 50.0) == 30.0
    p95 = compute_percentile([10.0, 20.0, 30.0, 40.0, 100.0], 95.0)
    assert p95 is not None and p95 > 80.0

    p_img = tmp_path / "p.png"
    g_img = tmp_path / "g.png"
    p_img.write_bytes(_sample_png_bytes())
    g_img.write_bytes(_sample_png_bytes())

    manifest = tmp_path / "vton_manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "dataset_id": "vton-smoke",
                "source_name": "FitMirror Synthetic Pairs",
                "license_name": "Internal Smoke Test",
                "consent_basis": "Synthetic fixture",
                "permitted_usage": "Pipeline regression test",
                "is_synthetic_smoke": True,
                "pairs": [
                    {
                        "pair_id": f"pair-{i}",
                        "person_image_path": "p.png",
                        "garment_image_path": "g.png",
                    }
                    for i in range(4)
                ],
            }
        ),
        encoding="utf-8",
    )

    class _MixedMockProvider:
        def __init__(self) -> None:
            self.calls = 0

        @property
        def provider_id(self) -> str:
            return "mock_vton"

        @property
        def model_version(self) -> str:
            return "mock-v1"

        async def generate(self, request: TryOnGenerationRequest) -> TryOnGenerationResponse:
            self.calls += 1
            if self.calls == 2:
                raise ProviderTransientError("transient err")
            if self.calls == 3:
                raise ProviderTimeoutError("timeout")
            await asyncio.sleep(0.015 if self.calls == 1 else 0.005)
            return TryOnGenerationResponse(
                image_bytes=_sample_png_bytes(768, 1024),
                mime_type="image/webp",
                width_px=768,
                height_px=1024,
                provider_id=self.provider_id,
                model_version=self.model_version,
                estimated_cost_usd=Decimal("0"),
            )

    rep = await benchmark_vton_providers(
        manifest,
        providers=[
            (_MixedMockProvider(), "mock_provider"),
            (VertexAITryOnProvider(Settings()), "cloud_provider"),
            (FashnVtonTryOnProvider(Settings()), "local_gpu"),
        ],
    )
    assert rep.dataset_status == "complete"

    mock_res, vtx_res, fashn_res = rep.results
    assert mock_res.execution_origin == "mock_provider"
    assert mock_res.succeeded_count == 2
    assert mock_res.failed_count == 1
    assert mock_res.timeout_count == 1
    assert mock_res.successful_generation_rate == 0.5
    assert mock_res.cold_start_latency_ms is not None
    assert mock_res.warm_mean_latency_ms is not None
    assert mock_res.p50_latency_ms is not None
    assert mock_res.p95_latency_ms is not None
    assert mock_res.peak_vram_mb is None

    # Unconfigured providers honestly transition to execution_origin == "unavailable"
    assert vtx_res.execution_origin == "unavailable"
    assert vtx_res.unconfigured_or_unavailable_count == 4
    assert vtx_res.successful_generation_rate is None
    assert fashn_res.execution_origin == "unavailable"
    assert fashn_res.unconfigured_or_unavailable_count == 4


def test_adr010_blind_human_rubric_weighting_and_missing_scores() -> None:
    assert sum(ADR010_RUBRIC_WEIGHTS.values()) == pytest.approx(1.0)
    sheet, mapping = export_blind_evaluation_sheet(
        ["pair-1", "pair-2"],
        [("vertex_ai", "virtual-try-on-001"), ("fashn_vton_1_5", "fashn-vton-v1.5")],
    )
    assert len(sheet) == 4
    assert len(mapping) == 4

    # Complete: 5*0.35 + 4*0.25 + 4*0.15 + 3*0.15 + 2*0.10 = 4.0
    complete = BlindEvaluationItem(
        blind_sample_id=mapping[0].blind_sample_id,
        pair_id=mapping[0].pair_id,
        candidate_slot=mapping[0].candidate_slot,
        artifact_ref="a.webp",
        evaluator_id="rater-1",
        facial_identity=5.0,
        body_proportions=4.0,
        skin_tone=4.0,
        garment_appearance=3.0,
        small_details=2.0,
    )
    sc_complete = compute_blind_entry_score(complete)
    assert sc_complete.is_complete is True
    assert sc_complete.strict_weighted_score == pytest.approx(4.0)
    assert sc_complete.partial_normalized_score == pytest.approx(4.0)

    # Incomplete entry: missing small_details & skin_tone -> strict_weighted_score must be None!
    incomplete = BlindEvaluationItem(
        blind_sample_id=mapping[1].blind_sample_id,
        pair_id=mapping[1].pair_id,
        candidate_slot=mapping[1].candidate_slot,
        artifact_ref="b.webp",
        evaluator_id="rater-1",
        facial_identity=4.0,
        body_proportions=4.0,
        garment_appearance=4.0,
    )
    sc_inc = compute_blind_entry_score(incomplete)
    assert sc_inc.is_complete is False
    assert sc_inc.strict_weighted_score is None
    assert sc_inc.missing_criteria == ["skin_tone", "small_details"]
    assert sc_inc.partial_normalized_score == pytest.approx(4.0)

    agg = score_blind_human_evaluations([complete, incomplete], mapping)
    assert agg.total_entries == 2
    assert agg.unmapped_entries == 0
    assert len(agg.provider_summaries) == 2


@pytest.mark.asyncio
async def test_concurrency_benchmark_and_cli_smoke(tmp_path: Path) -> None:
    class _BurstProvider:
        def __init__(self) -> None:
            self._n = 0

        @property
        def provider_id(self) -> str:
            return "mock_burst"

        @property
        def model_version(self) -> str:
            return "v1"

        async def generate(self, request: TryOnGenerationRequest) -> TryOnGenerationResponse:
            self._n += 1
            if self._n == 3:
                raise ProviderTimeoutError("timeout")
            if self._n == 4:
                raise ProviderTransientError("transient err")
            await asyncio.sleep(0.02)
            return TryOnGenerationResponse(
                image_bytes=b"img",
                mime_type="image/webp",
                width_px=768,
                height_px=1024,
                provider_id="mock_burst",
                model_version="v1",
            )

    rep = await run_concurrency_benchmark(
        provider=_BurstProvider(),
        execution_origin="mock_provider",
        concurrency=8,
        total_jobs=8,
        worker_slots=2,
        timeout_seconds=10.0,
    )
    assert rep.execution_origin == "mock_provider"
    assert rep.total_jobs == 8
    assert rep.succeeded_count == 6
    assert rep.timeout_count == 1
    assert rep.failed_count == 1
    assert rep.mean_queue_wait_ms is not None and rep.mean_queue_wait_ms > 0
    assert rep.recommended_backpressure_threshold >= 2

    # CLI bench-concurrency smoke check
    out_bench = tmp_path / "bench.json"
    exit_code = await _run_async(
        [
            "bench-concurrency",
            "--concurrency",
            "5",
            "--total-jobs",
            "5",
            "--worker-slots",
            "2",
            "--simulated-delay-ms",
            "5",
            "--output",
            str(out_bench),
        ]
    )
    assert exit_code == 0
    loaded_bench = json.loads(out_bench.read_text(encoding="utf-8"))
    assert loaded_bench["execution_origin"] == "mock_provider"
    assert loaded_bench["succeeded_count"] == 5

    # Missing manifest on eval-vton exits 2 cleanly
    assert await _run_async(["eval-vton", "--manifest", str(tmp_path / "absent.json")]) == 2
