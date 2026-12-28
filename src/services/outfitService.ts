import { SavedOutfit } from '@/types';

const SAVED_OUTFITS_KEY = 'fitmirror_saved_outfits_v1';

export const outfitService = {
  loadSavedOutfits(defaultOutfits: SavedOutfit[]): SavedOutfit[] {
    try {
      const raw = localStorage.getItem(SAVED_OUTFITS_KEY);
      if (!raw) return defaultOutfits;
      const parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed : defaultOutfits;
    } catch {
      return defaultOutfits;
    }
  },

  saveOutfits(outfits: SavedOutfit[]): void {
    try {
      localStorage.setItem(SAVED_OUTFITS_KEY, JSON.stringify(outfits));
    } catch {
      // Ignore storage quota errors
    }
  },
};
