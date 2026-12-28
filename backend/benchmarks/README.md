# FitMirror M2.1 Evaluation Corpus & Calibration Guidelines

FitMirror stores **zero** unconsented or private human photographs in Git (`TQ-006`, `TQ-007`).
To run real calibration against local consented datasets on an authorized workstation:

1. Prepare a local directory containing:
   - `>= 50` consented 18+ adult test portraits spanning diverse lighting, skin tones, glasses, beards, `upper_body`/`full_body` framing, valid mirror selfies, and negative cases (`blurry`, `dark`, `overexposed`, `crossed_arms`, `multi_person`, `occluded_selfie`).
   - `>= 30` licensed/permitted product images (`flat_lay` and `model_worn`) with optional ground-truth PNG masks for IoU measurement.
2. Create local manifest JSON files modeled after `manifest.person.example.json` and `manifest.garment.example.json`, filling verified `license_name`, `consent_basis`, and `permitted_usage`.
3. Run offline evaluation & calibration without hitting any external AI endpoint:

```bash
python -m app.evaluation.cli eval-person --manifest /path/to/local/person_manifest.json
python -m app.evaluation.cli eval-garment --manifest /path/to/local/garment_manifest.json
python -m app.evaluation.cli calibrate-person --manifest /path/to/local/person_manifest.json --write-profile /path/to/local/calibrated_profile.json
```

If local image files or ONNX weights (`yunet_onnx_path`, `mediapipe_pose_task_path`, `dwpose_onnx_path`, `birefnet_onnx_path`, `grounded_sam2_model_path`, `florence2_model_path`) are absent, the CLI explicitly reports `DATASET_UNAVAILABLE` or `models_unavailable_count` rather than fabricating metrics.
