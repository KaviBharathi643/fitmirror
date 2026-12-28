"""Idempotent catalog seed matching Phase 1 samplePeople.ts and sampleGarments.ts.

Important invariants:
- Uses deterministic UUIDv5 IDs derived from Phase 1 string IDs and preserves those
  original IDs in JSONB metadata (legacy_id).
- Seeds exactly 4 built-in studio models and 31 system catalog garments (14 V1-eligible
  upper-body tops marked is_tryon_supported=True, 17 deferred items marked False).
- Leaves person_profiles.validation_status='pending_upload' and
  garments.extraction_status='pending_upload' with ZERO fabricated person_representations
  or garment_assets rows.
"""

from __future__ import annotations

import asyncio
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import build_async_engine, build_session_factory
from app.models.garments import Garment
from app.models.profiles import PersonProfile

# Deterministic fixed namespace UUID for FitMirror Phase 1 -> Phase 2 seed mapping.
SEED_NAMESPACE = uuid.UUID("7f3b9a20-4c11-4e8a-9b52-1d6e8f0a3c71")

V1_ELIGIBLE_SUBCATEGORIES: frozenset[str] = frozenset(
    {
        "Formal Shirts",
        "Casual Shirts",
        "T-Shirts",
        "Polo Shirts",
        "Sweatshirts",
    }
)


def deterministic_seed_uuid(legacy_id: str) -> uuid.UUID:
    """Return a stable UUIDv5 derived from a Phase 1 string identifier."""
    return uuid.uuid5(SEED_NAMESPACE, legacy_id)


STUDIO_MODELS_SEED: tuple[dict[str, Any], ...] = (
    {
        "legacy_id": "p-elena",
        "name": "Elena Vance",
        "framing_type": "upper_body",
        "metadata_json": {
            "legacy_id": "p-elena",
            "style_tag": "Editorial Tailoring",
            "body_type": "Athletic / Balanced",
            "skin_tone": "Warm Medium-Tan",
            "hair_style": "Long Dark Waves",
            "height_cm": 173,
            "default_pose": "Front Studio Stand",
            "description": (
                "South Asian studio model suited for structured tailoring, "
                "crisp shirting, and smart-casual layered looks."
            ),
            "measurements": {"chest": "88 cm", "waist": "68 cm", "shoulder": "40 cm"},
        },
    },
    {
        "legacy_id": "p-marcus",
        "name": "Marcus Sterling",
        "framing_type": "full_body",
        "metadata_json": {
            "legacy_id": "p-marcus",
            "style_tag": "Executive & Heritage",
            "body_type": "Tall / Broad-Shouldered",
            "skin_tone": "Deep Rich",
            "hair_style": "Short Taper Fade",
            "height_cm": 186,
            "default_pose": "Front Studio Stand",
            "description": (
                "Tall broad-shouldered studio model ideal for formal blazers, "
                "structured outerwear, and classic menswear."
            ),
            "measurements": {"chest": "104 cm", "waist": "84 cm", "shoulder": "47 cm"},
        },
    },
    {
        "legacy_id": "p-clara",
        "name": "Clara Lindqvist",
        "framing_type": "upper_body",
        "metadata_json": {
            "legacy_id": "p-clara",
            "style_tag": "Nordic Minimalist",
            "body_type": "Petite / Slender",
            "skin_tone": "Fair Neutral",
            "hair_style": "Sleek Blonde Bob",
            "height_cm": 164,
            "default_pose": "Front Studio Stand",
            "description": (
                "Scandinavian minimalist studio model showcasing tonal layering, "
                "relaxed blazers, and clean silhouettes."
            ),
            "measurements": {"chest": "82 cm", "waist": "63 cm", "shoulder": "37 cm"},
        },
    },
    {
        "legacy_id": "p-kenji",
        "name": "Kenji Takahashi",
        "framing_type": "full_body",
        "metadata_json": {
            "legacy_id": "p-kenji",
            "style_tag": "Modern Street & Studio",
            "body_type": "Lean / Medium",
            "skin_tone": "Light-Medium Warm",
            "hair_style": "Textured Dark Crop",
            "height_cm": 177,
            "default_pose": "Front Studio Stand",
            "description": (
                "Contemporary Tokyo-inspired studio model suited for boxy tees, "
                "technical bombers, and tapered denim."
            ),
            "measurements": {"chest": "94 cm", "waist": "76 cm", "shoulder": "43 cm"},
        },
    },
)


# Exact 31 catalog items from Phase 1 src/data/sampleGarments.ts.
_RAW_GARMENT_ROWS: tuple[
    tuple[
        str,
        str,
        str,
        str,
        str,
        str,
        str | None,
        str,
        str,
        str,
        int,
        str,
        str,
        str,
        str,
    ],
    ...,
] = (
    # Formal Shirts (3 - V1 eligible)
    (
        "g-fs-01",
        "Savile Poplin Dress Shirt",
        "upper_body",
        "Formal Shirts",
        "Crisp White",
        "#F8FAFC",
        "#E2E8F0",
        "Solid",
        "Full Sleeve",
        "Formal",
        115,
        "Aurelia Tailoring",
        "100% Two-Ply Egyptian Cotton",
        "Tailored",
        (
            "Structured spread-collar dress shirt woven from crisp two-ply cotton "
            "poplin with mother-of-pearl buttons."
        ),
    ),
    (
        "g-fs-02",
        "Mayfair Bengal Stripe Shirt",
        "upper_body",
        "Formal Shirts",
        "Sky Blue",
        "#93C5FD",
        "#EFF6FF",
        "Striped",
        "Full Sleeve",
        "Business",
        128,
        "Aurelia Tailoring",
        "Combed Cotton Twill",
        "Slim",
        "Fine vertical pinstripe dress shirt engineered for sharp under-blazer layering.",
    ),
    (
        "g-fs-03",
        "Atelier Lavender Oxford",
        "upper_body",
        "Formal Shirts",
        "Soft Lilac",
        "#DDD6FE",
        "#F5F3FF",
        "Textured",
        "Full Sleeve",
        "Formal",
        110,
        "Maison Verre",
        "Royal Oxford Cotton",
        "Tailored",
        "Subtle basketweave royal oxford with refined matte sheen and reinforced cuffs.",
    ),
    # Casual Shirts (3 - V1 eligible)
    (
        "g-cs-01",
        "Riviera Linen Resort Shirt",
        "upper_body",
        "Casual Shirts",
        "Warm Sand",
        "#E7D8C9",
        "#F5EBE0",
        "Textured",
        "Full Sleeve",
        "Smart Casual",
        88,
        "Nordic Loom",
        "100% European Flax Linen",
        "Relaxed",
        "Breathable garment-washed linen shirt designed to look effortless tucked or untucked.",
    ),
    (
        "g-cs-02",
        "Kyoto Chambray Work Shirt",
        "upper_body",
        "Casual Shirts",
        "Indigo Wash",
        "#4F6D9A",
        "#93B0D6",
        "Textured",
        "Full Sleeve",
        "Casual",
        94,
        "Kuro Studio",
        "Selvedge Cotton Chambray",
        "Regular",
        (
            "Soft-washed indigo chambray featuring a single utility chest pocket "
            "and contrast stitching."
        ),
    ),
    (
        "g-cs-03",
        "Highland Gingham Button-Down",
        "upper_body",
        "Casual Shirts",
        "Sage & Cream",
        "#84A98C",
        "#F8FAF7",
        "Checked",
        "Half Sleeve",
        "Smart Casual",
        82,
        "Nordic Loom",
        "Brushed Organic Cotton",
        "Regular",
        "Clean micro-check casual shirt with button-down collar and curved hem.",
    ),
    # T-Shirts (3 - V1 eligible)
    (
        "g-ts-01",
        "Supima Core Crewneck Tee",
        "upper_body",
        "T-Shirts",
        "Optic White",
        "#F4F4F5",
        None,
        "Solid",
        "Half Sleeve",
        "Minimalist",
        42,
        "Monolith Basics",
        "240gsm Supima Cotton",
        "Regular",
        "Heavyweight smooth jersey tee with a structured ribbed neckline ideal under blazers.",
    ),
    (
        "g-ts-02",
        "Obsidian Heavyweight Tee",
        "upper_body",
        "T-Shirts",
        "Charcoal Black",
        "#27272A",
        None,
        "Solid",
        "Half Sleeve",
        "Minimalist",
        45,
        "Monolith Basics",
        "260gsm Combed Jersey",
        "Relaxed",
        "Boxy drape silhouette crafted from dense ring-spun organic cotton.",
    ),
    (
        "g-ts-03",
        "Studio Graphic Minimal Tee",
        "upper_body",
        "T-Shirts",
        "Slate Mist",
        "#64748B",
        "#F8FAFC",
        "Minimal Print",
        "Half Sleeve",
        "Streetwear",
        54,
        "Vanguard Lab",
        "100% Organic Cotton",
        "Relaxed",
        "Architectural chest emblem tee in stonewashed slate.",
    ),
    # Polo Shirts (2 - V1 eligible)
    (
        "g-pl-01",
        "Heritage Pique Knit Polo",
        "upper_body",
        "Polo Shirts",
        "Deep Navy",
        "#1E293B",
        None,
        "Textured",
        "Half Sleeve",
        "Smart Casual",
        76,
        "Maison Verre",
        "Mercerized Cotton Pique",
        "Tailored",
        "Breathable honeycomb pique polo with crisp structured knit collar.",
    ),
    (
        "g-pl-02",
        "Terracotta Mercerized Polo",
        "upper_body",
        "Polo Shirts",
        "Warm Clay",
        "#C26D53",
        None,
        "Solid",
        "Half Sleeve",
        "Smart Casual",
        79,
        "Nordic Loom",
        "Fine Gauge Knit Cotton",
        "Slim",
        "Soft fine-knit polo designed for smart casual pairing with chinos or tailored trousers.",
    ),
    # Sweatshirts (3 - V1 eligible)
    (
        "g-sw-01",
        "Loopback Studio Crewneck",
        "upper_body",
        "Sweatshirts",
        "Heather Ash",
        "#D4D4D8",
        None,
        "Textured",
        "Long Sleeve",
        "Casual",
        98,
        "Monolith Basics",
        "420gsm French Terry",
        "Relaxed",
        "Classic athletic V-insert crewneck sweatshirt with structured rib cuffs.",
    ),
    (
        "g-sw-02",
        "Forest Heritage Sweatshirt",
        "upper_body",
        "Sweatshirts",
        "Pine Green",
        "#2D4F43",
        None,
        "Solid",
        "Long Sleeve",
        "Streetwear",
        105,
        "Vanguard Lab",
        "Organic Brushed Fleece",
        "Relaxed",
        "Rich pine heavyweight fleece pullover with drop-shoulder tailoring.",
    ),
    (
        "g-sw-03",
        "Espresso Mock-Neck Pullover",
        "upper_body",
        "Sweatshirts",
        "Espresso Brown",
        "#4A3728",
        None,
        "Solid",
        "Long Sleeve",
        "Minimalist",
        112,
        "Kuro Studio",
        "Merino-Cotton Blend",
        "Regular",
        "Refined minimal pullover that layers cleanly over collared shirts or under coats.",
    ),
    # Upper-body Jackets/Blazers (2 - NOT V1 eligible)
    (
        "g-jk-u1",
        "Cropped Wool Overshirt Jacket",
        "upper_body",
        "Jackets",
        "Oatmeal",
        "#D6CFC2",
        None,
        "Textured",
        "Full Sleeve",
        "Smart Casual",
        185,
        "Nordic Loom",
        "Melton Wool Blend",
        "Regular",
        "Architectural zip-front overshirt jacket bridging shirting and lightweight outerwear.",
    ),
    (
        "g-bl-u1",
        "Unstructured Jersey Blazer",
        "upper_body",
        "Blazers",
        "Soft Charcoal",
        "#475569",
        None,
        "Solid",
        "Full Sleeve",
        "Smart Casual",
        215,
        "Maison Verre",
        "Ponte Roma Stretch Knit",
        "Tailored",
        "Featherweight unlined blazer offering knitwear comfort with sharp notched lapels.",
    ),
    # Lower Body: Formal Trousers (3 - NOT V1 eligible)
    (
        "g-ft-01",
        "Pleated Merino Wool Trousers",
        "lower_body",
        "Formal Trousers",
        "Anthracite",
        "#334155",
        None,
        "Solid",
        "N/A",
        "Formal",
        165,
        "Aurelia Tailoring",
        "Super 120s Virgin Wool",
        "Tailored",
        "Sharp single-pleat dress trousers with pressed center crease and extended waist tab.",
    ),
    (
        "g-ft-02",
        "Midnight Tuxedo-Cut Trousers",
        "lower_body",
        "Formal Trousers",
        "Midnight Black",
        "#18181B",
        None,
        "Solid",
        "N/A",
        "Formal",
        175,
        "Aurelia Tailoring",
        "Italian Barathea Wool",
        "Slim",
        "Clean front-line tailored trousers engineered for formal suiting and evening wear.",
    ),
    (
        "g-ft-03",
        "Dove Grey Sharkskin Trousers",
        "lower_body",
        "Formal Trousers",
        "Dove Grey",
        "#94A3B8",
        None,
        "Textured",
        "N/A",
        "Business",
        158,
        "Maison Verre",
        "Wool-Silk Sharkskin",
        "Tailored",
        "Lustrous mid-grey tailored trousers that pair effortlessly with navy or black blazers.",
    ),
    # Lower Body: Jeans (3 - NOT V1 eligible)
    (
        "g-jn-01",
        "Selvedge Straight Indigo Jeans",
        "lower_body",
        "Jeans",
        "Raw Indigo",
        "#1E3A5F",
        None,
        "Solid",
        "N/A",
        "Casual",
        138,
        "Kuro Studio",
        "13.5oz Japanese Selvedge Denim",
        "Regular",
        "Crisp unwashed indigo denim with clean straight leg and heritage copper hardware.",
    ),
    (
        "g-jn-02",
        "Vintage Wash Tapered Denim",
        "lower_body",
        "Jeans",
        "Washed Blue",
        "#5B7FA6",
        None,
        "Textured",
        "N/A",
        "Streetwear",
        124,
        "Vanguard Lab",
        "Organic Cotton Denim",
        "Slim",
        "Mid-tone stonewashed denim offering subtle texture and modern ankle taper.",
    ),
    (
        "g-jn-03",
        "Washed Charcoal Stay-Black Jeans",
        "lower_body",
        "Jeans",
        "Faded Charcoal",
        "#2E2E34",
        None,
        "Solid",
        "N/A",
        "Minimalist",
        129,
        "Monolith Basics",
        "Stretch Comfort Denim",
        "Slim",
        "Monochrome dark denim designed to dress up easily with unstructured blazers.",
    ),
    # Lower Body: Chinos (3 - NOT V1 eligible)
    (
        "g-ch-01",
        "Mayfair Twill Chinos",
        "lower_body",
        "Chinos",
        "Camel Beige",
        "#C8B08E",
        None,
        "Solid",
        "N/A",
        "Smart Casual",
        110,
        "Nordic Loom",
        "Brushed Stretch Cotton Twill",
        "Tailored",
        "Soft peached twill chinos with clean welt pockets and refined taper.",
    ),
    (
        "g-ch-02",
        "Olive Garrison Chinos",
        "lower_body",
        "Chinos",
        "Olive Drab",
        "#4B5842",
        None,
        "Solid",
        "N/A",
        "Casual",
        108,
        "Kuro Studio",
        "Compact Cavalry Twill",
        "Relaxed",
        "Structured olive chinos offering architectural drape and breathable durability.",
    ),
    (
        "g-ch-03",
        "Stone Pleated Chino",
        "lower_body",
        "Chinos",
        "Warm Stone",
        "#D8D4CC",
        None,
        "Solid",
        "N/A",
        "Minimalist",
        118,
        "Maison Verre",
        "Organic Gabardine Cotton",
        "Relaxed",
        "Light stone tailored chino ideal for tonal summer layering.",
    ),
    # Outerwear: Formal Blazers (2 - NOT V1 eligible)
    (
        "g-fb-01",
        "Savile Midnight Double-Breasted Blazer",
        "outerwear",
        "Formal Blazers",
        "Midnight Navy",
        "#172554",
        None,
        "Solid",
        "Full Sleeve",
        "Formal",
        340,
        "Aurelia Tailoring",
        "Super 130s Wool Canvas",
        "Tailored",
        "Half-canvas formal navy blazer with structured shoulders and horn buttons.",
    ),
    (
        "g-fb-02",
        "Obsidian Peak-Lapel Suit Jacket",
        "outerwear",
        "Formal Blazers",
        "Jet Black",
        "#18181B",
        None,
        "Solid",
        "Full Sleeve",
        "Formal",
        360,
        "Aurelia Tailoring",
        "100% Italian Merino",
        "Slim",
        "Sharp evening and executive blazer cut with clean silhouette and silk-blend lining.",
    ),
    # Outerwear: Casual Blazers (2 - NOT V1 eligible)
    (
        "g-cb-01",
        "Herringbone Oatmeal Blazer",
        "outerwear",
        "Casual Blazers",
        "Oatmeal Melange",
        "#C9B9A6",
        "#E8DFD5",
        "Herringbone",
        "Full Sleeve",
        "Smart Casual",
        265,
        "Maison Verre",
        "Wool-Linen Herringbone",
        "Relaxed",
        "Textured casual blazer with patch pockets, perfect over tees or oxford shirts.",
    ),
    (
        "g-cb-02",
        "Espresso Corduroy Blazer",
        "outerwear",
        "Casual Blazers",
        "Dark Espresso",
        "#43302B",
        None,
        "Textured",
        "Full Sleeve",
        "Smart Casual",
        245,
        "Nordic Loom",
        "Fine-Wale Italian Corduroy",
        "Regular",
        "Soft-shouldered casual blazer adding rich autumnal texture to simple shirts.",
    ),
    # Outerwear: Jackets (2 - NOT V1 eligible)
    (
        "g-jk-01",
        "Minimalist Technical Bomber",
        "outerwear",
        "Jackets",
        "Deep Slate",
        "#334155",
        None,
        "Solid",
        "Full Sleeve",
        "Streetwear",
        220,
        "Vanguard Lab",
        "Water-Repellent Matte Nylon",
        "Regular",
        "Clean-line architectural bomber jacket with concealed two-way zipper.",
    ),
    (
        "g-jk-02",
        "Cognac Suede Harrington Jacket",
        "outerwear",
        "Jackets",
        "Cognac Tan",
        "#9A5B32",
        None,
        "Textured",
        "Full Sleeve",
        "Smart Casual",
        295,
        "Kuro Studio",
        "Supple Faux-Suede Microfiber",
        "Tailored",
        "Iconic stand-collar Harrington silhouette that elevates casual denim and tees.",
    ),
)


def build_sample_profile_rows() -> list[dict[str, Any]]:
    """Build insert dicts for the 4 built-in studio models."""
    rows: list[dict[str, Any]] = []
    for item in STUDIO_MODELS_SEED:
        rows.append(
            {
                "id": deterministic_seed_uuid(item["legacy_id"]),
                "user_id": None,
                "is_sample_model": True,
                "name": item["name"],
                "framing_type": item["framing_type"],
                "is_self_portrait_attested": True,
                "original_s3_key": None,
                "original_sha256": None,
                "width_px": None,
                "height_px": None,
                "validation_status": "pending_upload",
                "metadata_json": item["metadata_json"],
            }
        )
    return rows


def build_catalog_garment_rows() -> list[dict[str, Any]]:
    """Build insert dicts for the 31 system catalog garments."""
    rows: list[dict[str, Any]] = []
    for (
        legacy_id,
        name,
        category,
        subcategory,
        color,
        color_hex,
        secondary_color_hex,
        pattern,
        sleeve_type,
        style_type,
        phase1_price,
        brand,
        material,
        fit_type,
        description,
    ) in _RAW_GARMENT_ROWS:
        is_supported = category == "upper_body" and subcategory in V1_ELIGIBLE_SUBCATEGORIES
        rows.append(
            {
                "id": deterministic_seed_uuid(legacy_id),
                "owner_user_id": None,
                "is_system_catalog": True,
                "name": name,
                "category": category,
                "subcategory": subcategory,
                "is_tryon_supported": is_supported,
                "extraction_status": "pending_upload",
                "color": color,
                "color_hex": color_hex,
                "pattern": pattern,
                "sleeve_type": sleeve_type,
                "style_type": style_type,
                "fit_type": fit_type,
                "brand": brand,
                "price_inr": Decimal(phase1_price),
                "import_source": "Built-in",
                "source_url": None,
                "garment_version": 1,
                "predicted_attrs_json": {
                    "legacy_id": legacy_id,
                    "source": "Built-in",
                    "material": material,
                    "description": description,
                    "secondary_color_hex": secondary_color_hex,
                    "phase1_reference_price": phase1_price,
                },
            }
        )
    return rows


async def seed_catalog(session: AsyncSession) -> dict[str, int]:
    """Idempotently insert built-in sample models and system catalog garments."""
    profile_rows = build_sample_profile_rows()
    garment_rows = build_catalog_garment_rows()

    await session.execute(
        pg_insert(PersonProfile)
        .values(profile_rows)
        .on_conflict_do_nothing(index_elements=["id"])
    )
    await session.execute(
        pg_insert(Garment)
        .values(garment_rows)
        .on_conflict_do_nothing(index_elements=["id"])
    )

    sample_count = await session.scalar(
        select(func.count())
        .select_from(PersonProfile)
        .where(PersonProfile.is_sample_model.is_(True))
    )
    catalog_count = await session.scalar(
        select(func.count())
        .select_from(Garment)
        .where(Garment.is_system_catalog.is_(True))
    )
    eligible_count = await session.scalar(
        select(func.count())
        .select_from(Garment)
        .where(Garment.is_system_catalog.is_(True), Garment.is_tryon_supported.is_(True))
    )

    return {
        "sample_profiles": int(sample_count or 0),
        "catalog_garments": int(catalog_count or 0),
        "v1_eligible_garments": int(eligible_count or 0),
    }


async def _run_cli() -> None:
    settings = get_settings()
    engine = build_async_engine(settings)
    session_factory = build_session_factory(engine)
    try:
        async with session_factory() as session:
            async with session.begin():
                counts = await seed_catalog(session)
        print(f"Catalog seed complete: {counts}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(_run_cli())
