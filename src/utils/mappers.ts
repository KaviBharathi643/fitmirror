import type { GarmentSummaryOut, OutfitOut, ProfileSummaryOut } from '@/api/types';
import { SAMPLE_GARMENTS } from '@/data/sampleGarments';
import { SAMPLE_PEOPLE } from '@/data/samplePeople';
import type { Garment, OutfitCustomization, PersonModel, SavedOutfit } from '@/types';
import { createGarmentProductSvgDataUri } from '@/utils/garmentVisuals';

const SAMPLE_GARMENT_BY_LEGACY = new Map<string, Garment>(
  SAMPLE_GARMENTS.map((item) => [item.id, item])
);

const SAMPLE_PERSON_BY_NAME = new Map<string, PersonModel>(
  SAMPLE_PEOPLE.map((item) => [item.name.toLowerCase(), item])
);

export function mapProfileFromApi(profile: ProfileSummaryOut): PersonModel {
  const sampleMatch = profile.is_sample_model
    ? SAMPLE_PERSON_BY_NAME.get(profile.name.toLowerCase())
    : undefined;
  const signedOrFallback = profile.preview_url?.url || sampleMatch?.previewImage || '';

  return {
    id: profile.id,
    name: profile.name,
    styleTag: sampleMatch?.styleTag || (profile.is_sample_model ? 'Studio Model' : 'Personal Profile'),
    bodyType: sampleMatch?.bodyType || (profile.framing_type === 'full_body' ? 'Full Body' : 'Upper Body'),
    skinTone: sampleMatch?.skinTone || 'Custom',
    hairStyle: sampleMatch?.hairStyle || 'Custom',
    heightCm: sampleMatch?.heightCm || 172,
    pose:
      sampleMatch?.pose ||
      (profile.framing_type === 'full_body' ? 'Full-Body Framing' : 'Upper-Body Framing'),
    description:
      sampleMatch?.description ||
      `Personal ${profile.framing_type.replace('_', ' ')} profile (${profile.validation_status}).`,
    profileImage: signedOrFallback,
    fullBodyImage: signedOrFallback,
    previewImage: signedOrFallback,
    measurements: sampleMatch?.measurements || { chest: '-', waist: '-', shoulder: '-' },
    isSampleModel: profile.is_sample_model,
    framingType: profile.framing_type === 'full_body' ? 'full_body' : 'upper_body',
    validationStatus: profile.validation_status,
    activeReprId: profile.active_repr_id,
    rejectionCode: profile.rejection_code,
    rejectionMessage: profile.rejection_message,
    createdAt: profile.created_at,
  };
}

export function mapGarmentFromApi(item: GarmentSummaryOut): Garment {
  const attrs = item.predicted_attrs || {};
  const legacyId = typeof attrs.legacy_id === 'string' ? attrs.legacy_id : null;
  const seedMatch = legacyId ? SAMPLE_GARMENT_BY_LEGACY.get(legacyId) : undefined;

  const fallbackSvg =
    seedMatch?.image ||
    createGarmentProductSvgDataUri({
      subcategory: item.subcategory,
      colorHex: item.color_hex || '#64748B',
      pattern: item.pattern || 'Solid',
    });

  const numericPrice =
    typeof item.price_inr === 'number'
      ? item.price_inr
      : typeof item.price_inr === 'string'
        ? Number.parseFloat(item.price_inr) || 0
        : seedMatch?.price || 0;

  return {
    id: item.id,
    name: item.name,
    category: item.category,
    subcategory: item.subcategory,
    image: item.image_url?.url || fallbackSvg,
    color: item.color || seedMatch?.color || 'Neutral',
    colorHex: item.color_hex || seedMatch?.colorHex || '#64748B',
    secondaryColorHex:
      typeof attrs.secondary_color_hex === 'string'
        ? attrs.secondary_color_hex
        : seedMatch?.secondaryColorHex,
    pattern: item.pattern || seedMatch?.pattern || 'Solid',
    sleeveType: item.sleeve_type || seedMatch?.sleeveType || 'Full Sleeve',
    styleType: item.style_type || seedMatch?.styleType || 'Smart Casual',
    price: numericPrice,
    brand: item.brand || seedMatch?.brand || item.import_source,
    material:
      typeof attrs.material === 'string'
        ? attrs.material
        : seedMatch?.material || 'Apparel Fabric',
    fit: item.fit_type || seedMatch?.fit || 'Regular',
    description:
      typeof attrs.description === 'string'
        ? attrs.description
        : seedMatch?.description || `${item.subcategory} (${item.import_source})`,
    source: item.import_source,
    sourceUrl: item.source_url || undefined,
    isImported: !item.is_system_catalog,
    isSystemCatalog: item.is_system_catalog,
    isTryonSupported: item.is_tryon_supported,
    extractionStatus: item.extraction_status,
    rejectionReason: item.rejection_reason,
    inWardrobe: item.in_wardrobe,
    garmentVersion: item.garment_version,
    predictedAttrs: attrs,
  };
}

const DEFAULT_OUTFIT_CUSTOMIZATION: OutfitCustomization = {
  shirtSleeve: 'full',
  shirtTuck: 'tucked',
  blazerState: 'open',
  trouserStyle: 'tailored',
  trouserColorOverride: null,
  layerMode: 'shirt_only',
};

export function mapOutfitFromApi(outfit: OutfitOut): SavedOutfit {
  const upperSlot = outfit.garment_slots.find((s) => s.slot === 'upper_body');
  const lowerSlot = outfit.garment_slots.find((s) => s.slot === 'lower_body');
  const outerSlot = outfit.garment_slots.find((s) => s.slot === 'outerwear');

  return {
    id: outfit.id,
    name: outfit.name,
    personId: outfit.person_profile_id,
    garmentIds: {
      upperId: upperSlot?.garment_id ?? null,
      lowerId: lowerSlot?.garment_id ?? null,
      outerId: outerSlot?.garment_id ?? null,
    },
    customization: DEFAULT_OUTFIT_CUSTOMIZATION,
    previewImage: outfit.saved_image_url.url,
    createdAt: outfit.created_at,
    updatedAt: outfit.updated_at,
    notes: outfit.notes || undefined,
    personMeta: outfit.person,
    garmentSlots: outfit.garment_slots,
    sourceResultId: outfit.source_result_id,
    aiDisclosureBadge: outfit.ai_disclosure_badge,
  };
}
