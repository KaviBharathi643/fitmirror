import { create } from 'zustand';
import {
  AppSettings,
  Garment,
  NotificationItem,
  OutfitCustomization,
  RecentTryOnEntry,
  SavedOutfit,
  SelectedGarments,
  TryOnRenderResult,
  UserProfile,
} from '@/types';
import { SAMPLE_PEOPLE } from '@/data/samplePeople';
import { DEFAULT_WARDROBE_IDS, SAMPLE_GARMENTS } from '@/data/sampleGarments';
import { DEFAULT_SAVED_OUTFITS, PREPREPARED_COMPOSITES } from '@/data/sampleOutfits';
import { wardrobeService } from '@/services/wardrobeService';
import { outfitService } from '@/services/outfitService';
import { mockTryOnService } from '@/services/mockTryOnService';

const STATE_KEY = 'fitmirror_app_state_v1';

const DEFAULT_CUSTOMIZATION: OutfitCustomization = {
  shirtSleeve: 'full',
  shirtTuck: 'tucked',
  blazerState: 'open',
  trouserStyle: 'tailored',
  trouserColorOverride: null,
  layerMode: 'shirt_blazer',
};

const DEFAULT_SELECTED_GARMENTS: SelectedGarments = {
  upperId: 'g-fs-01',
  lowerId: 'g-ft-01',
  outerId: 'g-fb-01',
};

const DEFAULT_PROFILE: UserProfile = {
  displayName: 'Alex Mercer',
  email: 'alex.mercer@fitmirror.demo',
  role: 'Product Reviewer',
  location: 'San Francisco, CA',
  preferredCategories: ['upper_body', 'lower_body', 'outerwear'],
  preferredStyles: ['Smart Casual', 'Formal', 'Minimalist'],
  avatarInitials: 'AM',
};

const DEFAULT_SETTINGS: AppSettings = {
  theme: 'light',
  imagePrivacy: 'local_only',
  showPrototypeStatusLabels: true,
  simulatedLatencyMs: 400,
  autoSaveHistory: true,
};

const DEFAULT_NOTIFICATIONS: NotificationItem[] = [
  {
    id: 'n-1',
    title: 'Phase 1 Prototype Ready',
    description: 'Try switching between 4 studio models and 6 pre-prepared outfit composites.',
    time: 'Just now',
    read: false,
    type: 'prototype',
  },
  {
    id: 'n-2',
    title: 'Wardrobe Synced Locally',
    description: '12 curated garments and 4 saved outfits are stored in your browser LocalStorage.',
    time: '5m ago',
    read: false,
    type: 'wardrobe',
  },
  {
    id: 'n-3',
    title: 'AI Inference Pipeline (Phase 2)',
    description: 'Live photo upload and virtual try-on neural rendering are simulated in this release.',
    time: '1h ago',
    read: true,
    type: 'info',
  },
];

interface PersistedSlice {
  selectedPersonId: string;
  selectedGarments: SelectedGarments;
  customization: OutfitCustomization;
  compareOutfitIds: string[];
  recentTryOns: RecentTryOnEntry[];
  userProfile: UserProfile;
  settings: AppSettings;
}

function loadPersistedSlice(): Partial<PersistedSlice> {
  try {
    const raw = localStorage.getItem(STATE_KEY);
    if (!raw) return {};
    return JSON.parse(raw) as Partial<PersistedSlice>;
  } catch {
    return {};
  }
}

function persistSlice(slice: PersistedSlice) {
  try {
    localStorage.setItem(STATE_KEY, JSON.stringify(slice));
  } catch {
    // Ignore storage errors
  }
}

function applyThemeClass(theme: 'light' | 'dark') {
  if (typeof document !== 'undefined') {
    document.documentElement.classList.toggle('dark', theme === 'dark');
  }
}

const initialPersisted = loadPersistedSlice();
const initialSettings: AppSettings = { ...DEFAULT_SETTINGS, ...(initialPersisted.settings || {}) };
applyThemeClass(initialSettings.theme);
mockTryOnService.setLatency(initialSettings.simulatedLatencyMs);

const initialPersonId = initialPersisted.selectedPersonId || SAMPLE_PEOPLE[0].id;
const initialGarments = initialPersisted.selectedGarments || DEFAULT_SELECTED_GARMENTS;
const initialCustomization = initialPersisted.customization || DEFAULT_CUSTOMIZATION;

interface AppState {
  selectedPersonId: string;
  selectedGarments: SelectedGarments;
  customization: OutfitCustomization;
  wardrobeIds: string[];
  customGarments: Garment[];
  allGarments: Garment[];
  savedOutfits: SavedOutfit[];
  compareOutfitIds: string[];
  recentTryOns: RecentTryOnEntry[];
  notifications: NotificationItem[];
  userProfile: UserProfile;
  settings: AppSettings;
  globalSearch: string;

  tryOnResult: TryOnRenderResult | null;
  isRenderingTryOn: boolean;
  renderCounter: number;

  setGlobalSearch: (query: string) => void;
  runSimulatedTryOn: () => Promise<void>;
  setSelectedPerson: (personId: string) => void;
  selectGarment: (garment: Garment) => void;
  clearGarmentSlot: (slot: 'upper' | 'lower' | 'outer') => void;
  updateCustomization: (partial: Partial<OutfitCustomization>) => void;
  applyPresetLook: (
    personId: string,
    garmentIds: SelectedGarments,
    customization: OutfitCustomization
  ) => void;
  resetOutfit: () => void;

  toggleWardrobe: (garmentId: string) => void;
  addImportedGarment: (garment: Garment, addToWardrobe?: boolean) => void;

  saveCurrentOutfit: (name: string, notes?: string) => SavedOutfit;
  renameSavedOutfit: (id: string, name: string) => void;
  deleteSavedOutfit: (id: string) => void;
  loadOutfitIntoTryOn: (outfit: SavedOutfit) => void;

  addToCompare: (outfitId: string) => void;
  removeFromCompare: (outfitId: string) => void;
  replaceCompareSlot: (index: number, outfitId: string) => void;

  toggleTheme: () => void;
  updateSettings: (partial: Partial<AppSettings>) => void;
  updateProfile: (partial: Partial<UserProfile>) => void;
  markNotificationRead: (id: string) => void;
  markAllNotificationsRead: () => void;
  resetPrototypeData: () => void;
}

export const useAppStore = create<AppState>((set, get) => {
  const syncPersist = () => {
    const s = get();
    persistSlice({
      selectedPersonId: s.selectedPersonId,
      selectedGarments: s.selectedGarments,
      customization: s.customization,
      compareOutfitIds: s.compareOutfitIds,
      recentTryOns: s.recentTryOns,
      userProfile: s.userProfile,
      settings: s.settings,
    });
  };

  const initialCustomGarments = wardrobeService.loadCustomGarments();

  return {
    selectedPersonId: initialPersonId,
    selectedGarments: initialGarments,
    customization: initialCustomization,
    wardrobeIds: wardrobeService.loadWardrobeIds(DEFAULT_WARDROBE_IDS),
    customGarments: initialCustomGarments,
    allGarments: [...initialCustomGarments, ...SAMPLE_GARMENTS],
    savedOutfits: outfitService.loadSavedOutfits(DEFAULT_SAVED_OUTFITS),
    compareOutfitIds: initialPersisted.compareOutfitIds || ['outfit-1', 'outfit-2'],
    recentTryOns: initialPersisted.recentTryOns || [
      {
        id: 'rec-1',
        personId: 'p-elena',
        garmentIds: PREPREPARED_COMPOSITES[0].garmentIds,
        customization: PREPREPARED_COMPOSITES[0].customization,
        previewImage: PREPREPARED_COMPOSITES[0].previewImage,
        timestamp: new Date(Date.now() - 1000 * 60 * 35).toISOString(),
        label: 'Boardroom Tailored Navy',
      },
      {
        id: 'rec-2',
        personId: 'p-elena',
        garmentIds: PREPREPARED_COMPOSITES[1].garmentIds,
        customization: PREPREPARED_COMPOSITES[1].customization,
        previewImage: PREPREPARED_COMPOSITES[1].previewImage,
        timestamp: new Date(Date.now() - 1000 * 60 * 120).toISOString(),
        label: 'Riviera Linen & Camel',
      },
      {
        id: 'rec-3',
        personId: 'p-marcus',
        garmentIds: PREPREPARED_COMPOSITES[3].garmentIds,
        customization: PREPREPARED_COMPOSITES[3].customization,
        previewImage: PREPREPARED_COMPOSITES[3].previewImage,
        timestamp: new Date(Date.now() - 1000 * 60 * 240).toISOString(),
        label: 'Cognac Suede Heritage',
      },
    ],
    notifications: DEFAULT_NOTIFICATIONS,
    userProfile: { ...DEFAULT_PROFILE, ...(initialPersisted.userProfile || {}) },
    settings: initialSettings,
    globalSearch: '',

    tryOnResult: null,
    isRenderingTryOn: false,
    renderCounter: 0,

    setGlobalSearch: (query) => set({ globalSearch: query }),

    runSimulatedTryOn: async () => {
      const nextCounter = get().renderCounter + 1;
      set({ isRenderingTryOn: true, renderCounter: nextCounter });

      const s = get();
      const allGarments = s.allGarments;
      const person =
        SAMPLE_PEOPLE.find((p) => p.id === s.selectedPersonId) || SAMPLE_PEOPLE[0];
      const upperGarment =
        allGarments.find((g) => g.id === s.selectedGarments.upperId) || null;
      const lowerGarment =
        allGarments.find((g) => g.id === s.selectedGarments.lowerId) || null;
      const outerGarment =
        allGarments.find((g) => g.id === s.selectedGarments.outerId) || null;

      mockTryOnService.setLatency(s.settings.simulatedLatencyMs);
      const result = await mockTryOnService.renderOutfit({
        person,
        upperGarment,
        lowerGarment,
        outerGarment,
        customization: s.customization,
      });

      // Ignore stale responses if user changed selection mid-flight
      if (get().renderCounter !== nextCounter) return;

      const updatedHistory = s.settings.autoSaveHistory
        ? [
            {
              id: `rec-${Date.now()}`,
              personId: person.id,
              garmentIds: { ...s.selectedGarments },
              customization: { ...s.customization },
              previewImage: result.previewImage,
              timestamp: new Date().toISOString(),
              label:
                [upperGarment?.name, outerGarment?.name].filter(Boolean).join(' + ') ||
                `${person.name} Look`,
            },
            ...s.recentTryOns.filter((r) => r.label !== result.compositeLabel),
          ].slice(0, 6)
        : s.recentTryOns;

      set({
        tryOnResult: result,
        isRenderingTryOn: false,
        recentTryOns: updatedHistory,
      });
      syncPersist();
    },

    setSelectedPerson: (personId) => {
      set({ selectedPersonId: personId });
      syncPersist();
      void get().runSimulatedTryOn();
    },

    selectGarment: (garment) => {
      const currentGarments = { ...get().selectedGarments };
      const currentCustom = { ...get().customization };

      const isOuterSubcat =
        garment.category === 'outerwear' ||
        garment.subcategory === 'Blazers' ||
        garment.subcategory === 'Formal Blazers' ||
        garment.subcategory === 'Casual Blazers' ||
        garment.subcategory === 'Jackets';

      if (garment.category === 'lower_body') {
        currentGarments.lowerId = garment.id;
      } else if (isOuterSubcat) {
        currentGarments.outerId = garment.id;
        currentCustom.layerMode =
          garment.subcategory === 'Jackets' ? 'shirt_jacket' : 'shirt_blazer';
      } else {
        currentGarments.upperId = garment.id;
      }

      set({ selectedGarments: currentGarments, customization: currentCustom });
      syncPersist();
      void get().runSimulatedTryOn();
    },

    clearGarmentSlot: (slot) => {
      const next = { ...get().selectedGarments };
      const nextCustom = { ...get().customization };
      if (slot === 'upper') next.upperId = null;
      if (slot === 'lower') next.lowerId = null;
      if (slot === 'outer') {
        next.outerId = null;
        nextCustom.layerMode = 'shirt_only';
      }
      set({ selectedGarments: next, customization: nextCustom });
      syncPersist();
      void get().runSimulatedTryOn();
    },

    updateCustomization: (partial) => {
      set((state) => ({
        customization: { ...state.customization, ...partial },
      }));
      syncPersist();
      void get().runSimulatedTryOn();
    },

    applyPresetLook: (personId, garmentIds, customization) => {
      set({
        selectedPersonId: personId,
        selectedGarments: { ...garmentIds },
        customization: { ...customization },
      });
      syncPersist();
      void get().runSimulatedTryOn();
    },

    resetOutfit: () => {
      const personId = get().selectedPersonId;
      const defaultForPerson = PREPREPARED_COMPOSITES.find((c) => c.personId === personId);
      if (defaultForPerson) {
        set({
          selectedGarments: { ...defaultForPerson.garmentIds },
          customization: { ...defaultForPerson.customization },
        });
      } else {
        set({
          selectedGarments: { ...DEFAULT_SELECTED_GARMENTS },
          customization: { ...DEFAULT_CUSTOMIZATION },
        });
      }
      syncPersist();
      void get().runSimulatedTryOn();
    },

    toggleWardrobe: (garmentId) => {
      const current = get().wardrobeIds;
      const next = current.includes(garmentId)
        ? current.filter((id) => id !== garmentId)
        : [garmentId, ...current];
      wardrobeService.saveWardrobeIds(next);
      set({ wardrobeIds: next });
    },

    addImportedGarment: (garment, addToWardrobe = true) => {
      const nextCustom = [garment, ...get().customGarments];
      wardrobeService.saveCustomGarments(nextCustom);
      set({
        customGarments: nextCustom,
        allGarments: [...nextCustom, ...SAMPLE_GARMENTS],
      });

      if (addToWardrobe) {
        const currentIds = get().wardrobeIds;
        if (!currentIds.includes(garment.id)) {
          const nextIds = [garment.id, ...currentIds];
          wardrobeService.saveWardrobeIds(nextIds);
          set({ wardrobeIds: nextIds });
        }
      }
    },

    saveCurrentOutfit: (name, notes) => {
      const s = get();
      const person =
        SAMPLE_PEOPLE.find((p) => p.id === s.selectedPersonId) || SAMPLE_PEOPLE[0];
      const preview = s.tryOnResult?.previewImage || person.fullBodyImage;
      const now = new Date().toISOString();
      const newOutfit: SavedOutfit = {
        id: `outfit-${Date.now()}`,
        name: name.trim() || `${person.name} Custom Look`,
        personId: s.selectedPersonId,
        garmentIds: { ...s.selectedGarments },
        customization: { ...s.customization },
        previewImage: preview,
        createdAt: now,
        updatedAt: now,
        isPrepreparedComposite: s.tryOnResult?.renderMode === 'preprepared_composite',
        notes,
      };
      const next = [newOutfit, ...s.savedOutfits];
      outfitService.saveOutfits(next);
      set({ savedOutfits: next });
      return newOutfit;
    },

    renameSavedOutfit: (id, name) => {
      const next = get().savedOutfits.map((o) =>
        o.id === id ? { ...o, name, updatedAt: new Date().toISOString() } : o
      );
      outfitService.saveOutfits(next);
      set({ savedOutfits: next });
    },

    deleteSavedOutfit: (id) => {
      const next = get().savedOutfits.filter((o) => o.id !== id);
      const nextCompare = get().compareOutfitIds.filter((cid) => cid !== id);
      outfitService.saveOutfits(next);
      set({ savedOutfits: next, compareOutfitIds: nextCompare });
      syncPersist();
    },

    loadOutfitIntoTryOn: (outfit) => {
      set({
        selectedPersonId: outfit.personId,
        selectedGarments: { ...outfit.garmentIds },
        customization: { ...outfit.customization },
      });
      syncPersist();
      void get().runSimulatedTryOn();
    },

    addToCompare: (outfitId) => {
      const current = get().compareOutfitIds;
      if (current.includes(outfitId)) return;
      const next = current.length >= 3 ? [...current.slice(1), outfitId] : [...current, outfitId];
      set({ compareOutfitIds: next });
      syncPersist();
    },

    removeFromCompare: (outfitId) => {
      set({
        compareOutfitIds: get().compareOutfitIds.filter((id) => id !== outfitId),
      });
      syncPersist();
    },

    replaceCompareSlot: (index, outfitId) => {
      const next = [...get().compareOutfitIds];
      next[index] = outfitId;
      set({ compareOutfitIds: Array.from(new Set(next)) });
      syncPersist();
    },

    toggleTheme: () => {
      const nextTheme = get().settings.theme === 'light' ? 'dark' : 'light';
      applyThemeClass(nextTheme);
      set((state) => ({
        settings: { ...state.settings, theme: nextTheme },
      }));
      syncPersist();
    },

    updateSettings: (partial) => {
      const nextSettings = { ...get().settings, ...partial };
      if (partial.theme) applyThemeClass(partial.theme);
      if (partial.simulatedLatencyMs !== undefined) {
        mockTryOnService.setLatency(partial.simulatedLatencyMs);
      }
      set({ settings: nextSettings });
      syncPersist();
    },

    updateProfile: (partial) => {
      set((state) => ({
        userProfile: { ...state.userProfile, ...partial },
      }));
      syncPersist();
    },

    markNotificationRead: (id) => {
      set((state) => ({
        notifications: state.notifications.map((n) =>
          n.id === id ? { ...n, read: true } : n
        ),
      }));
    },

    markAllNotificationsRead: () => {
      set((state) => ({
        notifications: state.notifications.map((n) => ({ ...n, read: true })),
      }));
    },

    resetPrototypeData: () => {
      localStorage.removeItem(STATE_KEY);
      wardrobeService.saveWardrobeIds(DEFAULT_WARDROBE_IDS);
      wardrobeService.saveCustomGarments([]);
      outfitService.saveOutfits(DEFAULT_SAVED_OUTFITS);
      applyThemeClass('light');
      mockTryOnService.setLatency(DEFAULT_SETTINGS.simulatedLatencyMs);
      set({
        selectedPersonId: SAMPLE_PEOPLE[0].id,
        selectedGarments: { ...DEFAULT_SELECTED_GARMENTS },
        customization: { ...DEFAULT_CUSTOMIZATION },
        wardrobeIds: DEFAULT_WARDROBE_IDS,
        customGarments: [],
        allGarments: [...SAMPLE_GARMENTS],
        savedOutfits: DEFAULT_SAVED_OUTFITS,
        compareOutfitIds: ['outfit-1', 'outfit-2'],
        userProfile: DEFAULT_PROFILE,
        settings: DEFAULT_SETTINGS,
      });
      void get().runSimulatedTryOn();
    },
  };
});
