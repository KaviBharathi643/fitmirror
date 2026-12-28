"""Offline M2.1 evaluation & threshold calibration CLI (`python -m app.evaluation.cli`)."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from app.core.calibration import save_calibration_profile_file
from app.core.config import get_settings
from app.evaluation.runner import (
    calibrate_person_thresholds,
    evaluate_garment_extraction,
    evaluate_person_validation,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.evaluation.cli",
        description="FitMirror M2.1 offline evaluation & threshold calibration CLI.",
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

    return parser


async def _run_async(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    settings = get_settings()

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
        report = await evaluate_person_validation(manifest_path, settings=settings)
        payload = report.model_dump_json(indent=2)
        if args.output:
            Path(args.output).write_text(payload + "\n", encoding="utf-8")
        print(payload)
        return 0 if report.dataset_status == "complete" else 2

    if args.command == "eval-garment":
        report = await evaluate_garment_extraction(manifest_path, settings=settings)
        payload = report.model_dump_json(indent=2)
        if args.output:
            Path(args.output).write_text(payload + "\n", encoding="utf-8")
        print(payload)
        return 0 if report.dataset_status == "complete" else 2

    if args.command == "calibrate-person":
        result = await calibrate_person_thresholds(
            manifest_path,
            settings=settings,
            allow_synthetic_dry_run=args.allow_synthetic_dry_run,
        )
        print(result.model_dump_json(indent=2))
        if args.write_profile and (result.calibrated or args.allow_synthetic_dry_run):
            save_calibration_profile_file(result.profile, args.write_profile)
        return 0 if (result.calibrated or args.allow_synthetic_dry_run) else 2

    return 1


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_run_async(argv))


if __name__ == "__main__":
    sys.exit(main())
