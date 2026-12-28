import { Garment } from '@/types';

const WARDROBE_IDS_KEY = 'fitmirror_wardrobe_ids_v1';
const CUSTOM_GARMENTS_KEY = 'fitmirror_custom_garments_v1';

export const wardrobeService = {
  loadWardrobeIds(defaultIds: string[]): string[] {
    try {
      const raw = localStorage.getItem(WARDROBE_IDS_KEY);
      if (!raw) return defaultIds;
      const parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed : defaultIds;
    } catch {
      return defaultIds;
    }
  },

  saveWardrobeIds(ids: string[]): void {
    try {
      localStorage.setItem(WARDROBE_IDS_KEY, JSON.stringify(ids));
    } catch {
      // Ignore storage quota errors in prototype
    }
  },

  loadCustomGarments(): Garment[] {
    try {
      const raw = localStorage.getItem(CUSTOM_GARMENTS_KEY);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  },

  saveCustomGarments(garments: Garment[]): void {
    try {
      localStorage.setItem(CUSTOM_GARMENTS_KEY, JSON.stringify(garments));
    } catch {
      // Ignore storage quota errors in prototype
    }
  },
};
