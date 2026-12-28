"""Offline M2.1/M2.2 evaluation, benchmark & threshold calibration CLI."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from decimal import Decimal
from pathlib import Path

from app.core.calibration import save_calibration_profile_file
from app.core.config import Settings, get_settings
from app.evaluation.runner import (
    calibrate_person_thresholds,
    evaluate_garment_extraction,
    evaluate_person_validation,
)
from app.evaluation.vton_benchmark import (
    BlindEvaluationItem,
    BlindProviderMappingRow,
    VtonExecutionOrigin,
    benchmark_vton_providers,
    export_blind_evaluation_sheet,
    load_vton_manifest,
    run_concurrency_benchmark,
    score_blind_human_evaluations,
)
from app.modules.tryon.providers import FashnVtonTryOnProvider, VertexAITryOnProvider
from app.ports.tryon_provider import (
    TryOnGenerationRequest,
    TryOnGenerationResponse,
    TryOnProviderPort,
)


class _CliMockTryOnProvider:
    """Explicitly labeled local mock provider for offline CLI pipeline/concurrency checks."""

    def __init__(self, *, provider_id: str, simulated_delay_ms: float = 25.0) -> None:
        self._provider_id = provider_id
        self._delay_sec = max(0.0, simulated_delay_ms / 1000.0)

    @property
    def provider_id(self) -> str:
        return self._provider_id

    @property
    def model_version(self) -> str:
        return f"mock-{self._provider_id}"

    async def generate(self, request: TryOnGenerationRequest) -> TryOnGenerationResponse:
        if self._delay_sec > 0:
            await asyncio.sleep(self._delay_sec)
        w_str, h_str = (request.target_resolution or "768x1024").split("x")
        return TryOnGenerationResponse(
            image_bytes=b"mock-tryon-bytes",
            mime_type="image/webp",
            width_px=int(w_str),
            height_px=int(h_str),
            provider_id=self._provider_id,
            model_version=self.model_version,
            estimated_cost_usd=Decimal("0.00000"),
        )


def _resolve_cli_benchmark_providers(
    *,
    names: list[str],
    provider_mode: str,
    settings: Settings,
    simulated_delay_ms: float,
) -> list[tuple[TryOnProviderPort, VtonExecutionOrigin]]:
    out: list[tuple[TryOnProviderPort, VtonExecutionOrigin]] = []
    for name in names:
        if provider_mode == "mock_smoke":
            out.append(
                (
                    _CliMockTryOnProvider(provider_id=name, simulated_delay_ms=simulated_delay_ms),
                    "mock_provider",
                )
            )
        elif name == "fashn_vton_1_5":
            out.append((FashnVtonTryOnProvider(settings), "local_gpu"))
        else:
            out.append((VertexAITryOnProvider(settings), "cloud_provider"))
    return out


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.evaluation.cli",
        description="FitMirror M2.1/M2.2 offline evaluation, benchmark & calibration CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_eval = sub.add_parser("eval-person", help="Evaluate person validation gate manifest.")
    p_eval.add_argument("--manifest", required=True, help="Path to person manifest JSON.")
    p_eval.add_argument("--output", help="Optional path to write structured JSON report.")

    g_eval = sub.add_parser("eval-garment", help="Evaluate garment extraction gate manifest.")
    g_eval.add_argument("--manifest", required=True, help="Path to garment manifest JSON.")
    g_eval.add_argument("--output", help="Optional path to write structured JSON report.")

    p_cal = sub.add_parser(
        "calibrate-person", help="Sweep person thresholds against a real dataset manifest."
    )
    p_cal.add_argument("--manifest", required=True, help="Path to person manifest JSON.")
    p_cal.add_argument("--write-profile", help="Optional path to write calibrated profile JSON.")
    p_cal.add_argument(
        "--allow-synthetic-dry-run",
        action="store_true",
        help="Allow sweep execution on synthetic smoke manifest without claiming empirical pass.",
    )

    v_eval = sub.add_parser(
        "eval-vton", help="Run side-by-side Vertex AI vs FASHN VTON v1.5 benchmark."
    )
    v_eval.add_argument("--manifest", required=True, help="Path to VTON benchmark manifest JSON.")
    v_eval.add_argument(
        "--providers",
        nargs="+",
        default=["vertex_ai", "fashn_vton_1_5"],
        help="Candidate providers to benchmark.",
    )
    v_eval.add_argument(
        "--provider-mode",
        choices=["configured", "mock_smoke"],
        default="configured",
        help="Use configured local/cloud adapters (default) or explicit mock_smoke.",
    )
    v_eval.add_argument(
        "--resolution",
        choices=["576x864", "768x1024"],
        help="Optional target resolution override across pairs.",
    )
    v_eval.add_argument("--simulated-delay-ms", type=float, default=20.0)
    v_eval.add_argument("--export-blind-sheet", help="Optional path to write blind eval JSON.")
    v_eval.add_argument("--export-blind-key", help="Optional path to write unblinding key JSON.")
    v_eval.add_argument("--output", help="Optional path to write benchmark report JSON.")

    h_score = sub.add_parser(
        "score-human-eval", help="Score ADR-010 blind human evaluation submissions."
    )
    h_score.add_argument("--scores", required=True, help="Path to blind evaluation JSON entries.")
    h_score.add_argument("--mapping", required=True, help="Path to blind mapping key JSON.")
    h_score.add_argument("--output", help="Optional path to write aggregated rubric report.")

    c_bench = sub.add_parser(
        "bench-concurrency", help="Run local concurrency & queue backpressure benchmark."
    )
    c_bench.add_argument("--concurrency", type=int, default=5)
    c_bench.add_argument("--total-jobs", type=int, default=10)
    c_bench.add_argument("--worker-slots", type=int, default=2)
    c_bench.add_argument("--simulated-delay-ms", type=float, default=40.0)
    c_bench.add_argument("--timeout-seconds", type=float, default=90.0)
    c_bench.add_argument("--output", help="Optional path to write concurrency report JSON.")

    return parser


async def _run_async(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    settings = get_settings()

    if args.command in ("eval-person", "eval-garment", "calibrate-person", "eval-vton"):
        manifest_path = Path(args.manifest)
        if not manifest_path.is_file():
            print(
                json.dumps(
                    {
                        "status": "DATASET_UNAVAILABLE",
                        "message": f"Manifest file does not exist: {manifest_path}",
                    },
                    indent=2,
                )
            )
            return 2

    if args.command == "eval-person":
        report = await evaluate_person_validation(args.manifest, settings=settings)
        payload = report.model_dump_json(indent=2)
        if args.output:
            Path(args.output).write_text(payload + "\n", encoding="utf-8")
        print(payload)
        return 0 if report.dataset_status == "complete" else 2

    if args.command == "eval-garment":
        report = await evaluate_garment_extraction(args.manifest, settings=settings)
        payload = report.model_dump_json(indent=2)
        if args.output:
            Path(args.output).write_text(payload + "\n", encoding="utf-8")
        print(payload)
        return 0 if report.dataset_status == "complete" else 2

    if args.command == "calibrate-person":
        result = await calibrate_person_thresholds(
            args.manifest,
            settings=settings,
            allow_synthetic_dry_run=args.allow_synthetic_dry_run,
        )
        print(result.model_dump_json(indent=2))
        if args.write_profile and (result.calibrated or args.allow_synthetic_dry_run):
            save_calibration_profile_file(result.profile, args.write_profile)
        return 0 if (result.calibrated or args.allow_synthetic_dry_run) else 2

    if args.command == "eval-vton":
        resolved_vton = load_vton_manifest(args.manifest)
        provs = _resolve_cli_benchmark_providers(
            names=args.providers,
            provider_mode=args.provider_mode,
            settings=settings,
            simulated_delay_ms=args.simulated_delay_ms,
        )
        vton_rep = await benchmark_vton_providers(
            resolved_vton,
            providers=provs,
            target_resolution_override=args.resolution,
            timeout_seconds=settings.tryon_job_timeout_seconds,
        )
        payload = vton_rep.model_dump_json(indent=2)
        if args.output:
            Path(args.output).write_text(payload + "\n", encoding="utf-8")
        if args.export_blind_sheet:
            pair_ids = [
                resolved_vton.manifest.pairs[i].pair_id for i in resolved_vton.present_indices
            ]
            sheet, key = export_blind_evaluation_sheet(
                pair_ids,
                [(p.provider_id, p.model_version) for p, _ in provs],
            )
            Path(args.export_blind_sheet).write_text(
                json.dumps([s.model_dump(mode="json") for s in sheet], indent=2) + "\n",
                encoding="utf-8",
            )
            if args.export_blind_key:
                Path(args.export_blind_key).write_text(
                    json.dumps([k.model_dump(mode="json") for k in key], indent=2) + "\n",
                    encoding="utf-8",
                )
        print(payload)
        return 0 if vton_rep.dataset_status == "complete" else 2

    if args.command == "score-human-eval":
        scores_raw = json.loads(Path(args.scores).read_text(encoding="utf-8"))
        map_raw = json.loads(Path(args.mapping).read_text(encoding="utf-8"))
        entries = [BlindEvaluationItem.model_validate(item) for item in scores_raw]
        mapping = [BlindProviderMappingRow.model_validate(item) for item in map_raw]
        agg = score_blind_human_evaluations(entries, mapping)
        payload = agg.model_dump_json(indent=2)
        if args.output:
            Path(args.output).write_text(payload + "\n", encoding="utf-8")
        print(payload)
        return 0

    if args.command == "bench-concurrency":
        mock_prov = _CliMockTryOnProvider(
            provider_id="mock_benchmark_vton",
            simulated_delay_ms=args.simulated_delay_ms,
        )
        bench = await run_concurrency_benchmark(
            provider=mock_prov,
            execution_origin="mock_provider",
            concurrency=args.concurrency,
            total_jobs=args.total_jobs,
            worker_slots=args.worker_slots,
            timeout_seconds=args.timeout_seconds,
            settings=settings,
        )
        payload = bench.model_dump_json(indent=2)
        if args.output:
            Path(args.output).write_text(payload + "\n", encoding="utf-8")
        print(payload)
        return 0

    return 1


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_run_async(argv))


if __name__ == "__main__":
    sys.exit(main())
