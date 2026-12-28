"""Deterministic per-user SHA-256 try-on cache key builder (AI_ENGINE_SPEC §6.2)."""

from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import UUID


def _canonical_json(data: dict[str, Any]) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def compute_tryon_cache_key(
    *,
    user_id: UUID,
    person_repr_id: UUID,
    repr_version: int,
    garment_id: UUID,
    garment_version: int,
    customization: dict[str, Any],
    provider_id: str,
    model_version: str,
    generation_settings: dict[str, Any],
) -> str:
    """Compute strict per-user 64-char SHA-256 digest incorporating all lineage versions."""
    customization_hash = hashlib.sha256(_canonical_json(customization).encode("utf-8")).hexdigest()
    material = _canonical_json(
        {
            "user_id": str(user_id),
            "person_repr_id": str(person_repr_id),
            "repr_version": repr_version,
            "garment_id": str(garment_id),
            "garment_version": garment_version,
            "customization_hash": customization_hash,
            "provider_id": provider_id,
            "model_version": model_version,
            "generation_settings": generation_settings,
        }
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()
