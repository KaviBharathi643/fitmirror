import { PREPREPARED_COMPOSITES } from '@/data/sampleOutfits';
import {
  Garment,
  ImportSource,
  ITryOnService,
  TryOnRenderRequest,
  TryOnRenderResult,
} from '@/types';

/**
 * Phase 1 Mock Try-On Service.
 * Implements the ITryOnService contract so Phase 2 can swap in a real
 * backend inference client (e.g., diffusion try-on API) without UI changes.
 */
class MockTryOnService implements ITryOnService {
  private simulatedLatencyMs = 450;

  setLatency(ms: number) {
    this.simulatedLatencyMs = ms;
  }

  async renderOutfit(request: TryOnRenderRequest): Promise<TryOnRenderResult> {
    const { person, upperGarment, lowerGarment, outerGarment, customization } = request;
    const delay = this.simulatedLatencyMs;

    await new Promise((resolve) => setTimeout(resolve, delay));

    const effectiveOuterId =
      customization.layerMode === 'shirt_only' ? null : outerGarment?.id ?? null;

    // Look for a deterministic pre-prepared studio composite for this model + garment tuple
    const matchedComposite = PREPREPARED_COMPOSITES.find((comp) => {
      if (comp.personId !== person.id) return false;
      const sameUpper = comp.garmentIds.upperId === (upperGarment?.id ?? null);
      const sameLower = comp.garmentIds.lowerId === (lowerGarment?.id ?? null);
      const sameOuter = comp.garmentIds.outerId === effectiveOuterId;
      return sameUpper && sameLower && sameOuter;
    });

    const parts: string[] = [];
    if (upperGarment) {
      parts.push(
        `${upperGarment.name} (${customization.shirtSleeve} sleeves, ${customization.shirtTuck})`
      );
    }
    if (effectiveOuterId && outerGarment) {
      parts.push(`${outerGarment.name} (${customization.blazerState})`);
    }
    if (lowerGarment) {
      parts.push(`${lowerGarment.name} (${customization.trouserStyle})`);
    }

    const appliedSummary =
      parts.length > 0 ? parts.join(' + ') : 'Baseline studio portrait (no garments selected)';

    if (matchedComposite) {
      return {
        previewImage: matchedComposite.previewImage,
        renderMode: 'preprepared_composite',
        compositeLabel: `Pre-Prepared Studio Look: ${matchedComposite.label}`,
        appliedSummary,
        latencyMs: delay,
        aiStatus: {
          preview: 'AI Preview: Simulated',
          garmentDetection: 'Garment Detection: Sample Data',
          personProcessing: 'Person Processing: Not Connected',
          model: 'Virtual Try-On Model: Not Integrated',
        },
      };
    }

    return {
      previewImage: person.fullBodyImage,
      renderMode: 'illustrative_studio_preview',
      compositeLabel: 'Illustrative Preview (No exact pre-prepared composite for this mix)',
      appliedSummary,
      latencyMs: delay,
      aiStatus: {
        preview: 'AI Preview: Simulated',
        garmentDetection: 'Garment Detection: Sample Data',
        personProcessing: 'Person Processing: Not Connected',
        model: 'Virtual Try-On Model: Not Integrated',
      },
    };
  }

  async simulateGarmentDetection(
    imageSrc: string,
    sourceHint: ImportSource = 'Other'
  ): Promise<Partial<Garment>> {
    await new Promise((resolve) => setTimeout(resolve, 350));

    const lowerHint = imageSrc.toLowerCase();
    if (lowerHint.includes('blazer') || sourceHint === 'Myntra') {
      return {
        name: 'Detected Structured Tailored Blazer',
        brand: sourceHint === 'Other' ? 'Atelier Sample' : `${sourceHint} Partner Label`,
        color: 'Deep Slate',
        colorHex: '#334155',
        price: 189,
        material: 'Wool-Viscose Blend',
      };
    }

    if (lowerHint.includes('jean') || lowerHint.includes('chino') || sourceHint === 'Flipkart') {
      return {
        name: 'Detected Tapered Twill Chinos',
        brand: sourceHint === 'Other' ? 'Metro Basics' : `${sourceHint} Essentials`,
        color: 'Warm Khaki',
        colorHex: '#B8A07E',
        price: 78,
        material: '98% Cotton, 2% Elastane',
      };
    }

    return {
      name: 'Detected Cotton Oxford Casual Shirt',
      brand: sourceHint === 'Other' ? 'Studio Archive' : `${sourceHint} Fashion Select`,
      color: 'Powder Blue',
      colorHex: '#7FA1C3',
      price: 68,
      material: '100% Combed Oxford Cotton',
    };
  }
}

export const mockTryOnService = new MockTryOnService();
