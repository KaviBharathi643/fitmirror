import { create } from 'zustand';
import {
  ApiError,
  clearAuthTokens,
  hasStoredSession,
  onSessionExpired,
  refreshAccessTokenSingleFlight,
} from '@/api/client';
import {
  authApi,
  garmentsApi,
  outfitsApi,
  profilesApi,
  tryonApi,
  usersApi,
  wardrobeApi,
} from '@/api/endpoints';
import type {
  DeletionReceiptResponse,
  TryOnJobOut,
  UpdateUserMePayload,
  UserMeResponse,
  WardrobeItemOut,
} from '@/api/types';
import type {
  AppSettings,
  Garment,
  GarmentCategory,
  NotificationItem,
  OutfitCustomization,
  PersonModel,
  SavedOutfit,
  SelectedGarments,
  StyleType,
  UserProfile,
} from '@/types';
import { mapGarmentFromApi, mapOutfitFromApi, mapProfileFromApi } from '@/utils/mappers';

const DEFAULT_CUSTOMIZATION: OutfitCustomization = {
  shirtSleeve: 'full',
  shirtTuck: 'tucked',
  blazerState: 'open',
  trouserStyle: 'tailored',
  trouserColorOverride: null,
  layerMode: 'shirt_only',
};

const DEFAULT_SETTINGS: AppSettings = {
  theme: 'light',
  imagePrivacy: 'private_signed',
  showPrototypeStatusLabels: true,
  simulatedLatencyMs: 400,
  autoSaveHistory: true,
};

const DEFAULT_PROFILE: UserProfile = {
  displayName: 'FitMirror User',
  email: '',
  role: 'user',
  location: '',
  preferredCategories: ['upper_body'],
  preferredStyles: ['Smart Casual'],
  avatarInitials: 'FM',
};

function computeInitials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return 'FM';
  return parts
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() || '')
    .join('');
}

function applyThemeClass(theme: 'light' | 'dark') {
  if (typeof document !== 'undefined') {
    document.documentElement.classList.toggle('dark', theme === 'dark');
  }
}

function userMeToProfile(me: UserMeResponse): UserProfile {
  return {
    displayName: me.display_name,
    email: me.email || '',
    role: me.role,
    location: me.preferences.location || '',
    preferredCategories: me.preferences.preferred_categories as GarmentCategory[],
    preferredStyles: me.preferences.preferred_styles as StyleType[],
    avatarInitials: computeInitials(me.display_name),
  };
}

export type AuthStatus = 'checking' | 'authenticated' | 'unauthenticated';

interface AppState {
  authStatus: AuthStatus;
  userMe: UserMeResponse | null;
  authNotice: string | null;
  lastDeletionReceipt: DeletionReceiptResponse | null;
  globalError: string | null;
  isHydrating: boolean;

  profiles: PersonModel[];
  selectedPersonId: string;
  selectedGarments: SelectedGarments;
  customization: OutfitCustomization;

  allGarments: Garment[];
  garmentsHasMore: boolean;
  garmentsNextCursor: string | null;
  wardrobeIds: string[];
  wardrobeItems: WardrobeItemOut[];

  savedOutfits: SavedOutfit[];
  compareOutfitIds: string[];
  compareOutfitsData: SavedOutfit[];
  notifications: NotificationItem[];
  userProfile: UserProfile;
  settings: AppSettings;
  globalSearch: string;

  activeTryOnJob: TryOnJobOut | null;
  tryOnHistory: TryOnJobOut[];
  isSubmittingTryOn: boolean;
  tryOnError: string | null;

  clearAuthNotice: () => void;
  clearDeletionReceipt: () => void;
  clearGlobalError: () => void;
  bootstrapSession: () => Promise<void>;
  hydrateWorkspace: () => Promise<void>;
  login: (email: string, password: string) => Promise<void>;
  register: (payload: {
    email: string;
    password: string;
    displayName: string;
    isAdultConfirmed: boolean;
  }) => Promise<void>;
  logout: (allSessions?: boolean) => Promise<void>;
  deleteAccount: () => Promise<DeletionReceiptResponse>;

  setGlobalSearch: (query: string) => void;
  refreshProfiles: () => Promise<void>;
  refreshProfileById: (profileId: string) => Promise<PersonModel | null>;
  deletePersonalProfile: (profileId: string) => Promise<DeletionReceiptResponse>;
  setSelectedPerson: (personId: string) => void;

  loadGarments: (params?: { append?: boolean }) => Promise<void>;
  refreshGarmentById: (garmentId: string) => Promise<Garment | null>;
  upsertGarmentInState: (garment: Garment) => void;
  deleteUserGarment: (garmentId: string) => Promise<DeletionReceiptResponse>;

  loadWardrobe: () => Promise<void>;
  toggleWardrobe: (garmentId: string) => Promise<void>;

  selectGarment: (garment: Garment) => void;
  clearGarmentSlot: (slot: 'upper' | 'lower' | 'outer') => void;
  updateCustomization: (partial: Partial<OutfitCustomization>) => void;

  startTryOnJob: (options?: {
    forceRegenerate?: boolean;
    targetResolution?: '768x1024' | '576x864';
  }) => Promise<TryOnJobOut | null>;
  pollTryOnJob: (jobId: string) => Promise<TryOnJobOut | null>;
  regenerateTryOnJob: (jobId: string) => Promise<TryOnJobOut | null>;
  cancelTryOnJob: (jobId: string) => Promise<TryOnJobOut | null>;
  refreshTryOnResultUrl: (resultId: string) => Promise<string | null>;

  loadOutfits: () => Promise<void>;
  refreshOutfitById: (outfitId: string) => Promise<SavedOutfit | null>;
  saveResultAsOutfit: (resultId: string, name: string, notes?: string) => Promise<SavedOutfit>;
  renameSavedOutfit: (outfitId: string, name: string, notes?: string | null) => Promise<void>;
  deleteSavedOutfit: (outfitId: string) => Promise<DeletionReceiptResponse>;
  loadOutfitIntoTryOn: (outfit: SavedOutfit) => void;

  addToCompare: (outfitId: string) => void;
  removeFromCompare: (outfitId: string) => void;
  replaceCompareSlot: (index: number, outfitId: string) => void;
  loadCompareOutfits: (ids?: string[]) => Promise<void>;

  toggleTheme: () => Promise<void>;
  updateUserMe: (payload: UpdateUserMePayload) => Promise<UserMeResponse>;
  updateSettings: (partial: Partial<AppSettings>) => Promise<void>;
  markNotificationRead: (id: string) => void;
  markAllNotificationsRead: () => void;
}

const INITIAL_NOTIFICATIONS: NotificationItem[] = [
  {
    id: 'n-backend',
    title: 'Connected to FitMirror API',
    description: 'Profiles, garments, wardrobe pins, and outfits are synced with PostgreSQL & private S3.',
    time: 'Active',
    read: false,
    type: 'info',
  },
  {
    id: 'n-privacy',
    title: 'Zero Training Policy Active',
    description: 'Uploaded personal photos remain private and are never used for model training.',
    time: 'Policy v1',
    read: true,
    type: 'wardrobe',
  },
];

let bootstrappedOnce = false;

export const useAppStore = create<AppState>((set, get) => {
  onSessionExpired(() => {
    set({
      authStatus: 'unauthenticated',
      userMe: null,
      authNotice: 'Your session expired or was revoked. Please sign in again.',
      profiles: [],
      allGarments: [],
      wardrobeIds: [],
      wardrobeItems: [],
      savedOutfits: [],
      compareOutfitsData: [],
      activeTryOnJob: null,
      tryOnHistory: [],
    });
  });

  return {
    authStatus: 'checking',
    userMe: null,
    authNotice: null,
    lastDeletionReceipt: null,
    globalError: null,
    isHydrating: false,

    profiles: [],
    selectedPersonId: '',
    selectedGarments: { upperId: null, lowerId: null, outerId: null },
    customization: DEFAULT_CUSTOMIZATION,

    allGarments: [],
    garmentsHasMore: false,
    garmentsNextCursor: null,
    wardrobeIds: [],
    wardrobeItems: [],

    savedOutfits: [],
    compareOutfitIds: [],
    compareOutfitsData: [],
    notifications: INITIAL_NOTIFICATIONS,
    userProfile: DEFAULT_PROFILE,
    settings: DEFAULT_SETTINGS,
    globalSearch: '',

    activeTryOnJob: null,
    tryOnHistory: [],
    isSubmittingTryOn: false,
    tryOnError: null,

    clearAuthNotice: () => set({ authNotice: null }),
    clearDeletionReceipt: () => set({ lastDeletionReceipt: null }),
    clearGlobalError: () => set({ globalError: null }),

    bootstrapSession: async () => {
      if (bootstrappedOnce && get().authStatus === 'authenticated') return;
      bootstrappedOnce = true;

      if (!hasStoredSession()) {
        set({ authStatus: 'unauthenticated' });
        return;
      }

      set({ authStatus: 'checking' });
      const token = await refreshAccessTokenSingleFlight();
      if (!token) {
        clearAuthTokens();
        set({ authStatus: 'unauthenticated' });
        return;
      }
      await get().hydrateWorkspace();
    },

    hydrateWorkspace: async () => {
      set({ isHydrating: true, globalError: null });
      try {
        const me = await usersApi.getMe();
        const resolvedTheme = me.preferences.theme === 'dark' ? 'dark' : 'light';
        applyThemeClass(resolvedTheme);

        set({
          authStatus: 'authenticated',
          userMe: me,
          userProfile: userMeToProfile(me),
          settings: {
            ...get().settings,
            theme: resolvedTheme,
            imagePrivacy: 'private_signed',
            showPrototypeStatusLabels: me.preferences.show_ai_badges,
          },
        });

        await Promise.all([
          get().refreshProfiles(),
          get().loadGarments(),
          get().loadWardrobe(),
          get().loadOutfits(),
        ]);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          clearAuthTokens();
          set({ authStatus: 'unauthenticated', userMe: null });
        } else {
          set({
            globalError: err instanceof Error ? err.message : 'Failed to load workspace data.',
          });
        }
      } finally {
        set({ isHydrating: false });
      }
    },

    login: async (email, password) => {
      set({ authNotice: null });
      await authApi.login({ email, password });
      await get().hydrateWorkspace();
    },

    register: async ({ email, password, displayName, isAdultConfirmed }) => {
      set({ authNotice: null });
      await authApi.register({
        email,
        password,
        display_name: displayName,
        is_adult_confirmed: isAdultConfirmed,
        accepted_terms_version: 'v1-2026-12',
      });
      await get().hydrateWorkspace();
    },

    logout: async (allSessions = false) => {
      try {
        await authApi.logout(allSessions);
      } finally {
        set({
          authStatus: 'unauthenticated',
          userMe: null,
          profiles: [],
          allGarments: [],
          wardrobeIds: [],
          wardrobeItems: [],
          savedOutfits: [],
          compareOutfitIds: [],
          compareOutfitsData: [],
          activeTryOnJob: null,
          tryOnHistory: [],
        });
      }
    },

    deleteAccount: async () => {
      const receipt = await usersApi.deleteMe();
      set({
        authStatus: 'unauthenticated',
        userMe: null,
        lastDeletionReceipt: receipt,
        authNotice: `Account deletion initiated (request ${receipt.deletion_request_id}). Access revoked immediately; permanent storage & database purge runs within 72 hours.`,
        profiles: [],
        allGarments: [],
        wardrobeIds: [],
        wardrobeItems: [],
        savedOutfits: [],
        compareOutfitIds: [],
        compareOutfitsData: [],
        activeTryOnJob: null,
        tryOnHistory: [],
      });
      return receipt;
    },

    setGlobalSearch: (query) => set({ globalSearch: query }),

    refreshProfiles: async () => {
      const res = await profilesApi.list({ limit: 50, include_samples: true });
      const mapped = res.items.map(mapProfileFromApi);
      const currentSelected = get().selectedPersonId;
      const nextSelected =
        mapped.find((p) => p.id === currentSelected)?.id ||
        mapped.find((p) => p.validationStatus === 'ready')?.id ||
        mapped[0]?.id ||
        '';
      set({ profiles: mapped, selectedPersonId: nextSelected });
    },

    refreshProfileById: async (profileId) => {
      try {
        const res = await profilesApi.get(profileId);
        const mapped = mapProfileFromApi(res);
        set((state) => ({
          profiles: state.profiles.some((p) => p.id === mapped.id)
            ? state.profiles.map((p) => (p.id === mapped.id ? mapped : p))
            : [mapped, ...state.profiles],
        }));
        return mapped;
      } catch {
        return null;
      }
    },

    deletePersonalProfile: async (profileId) => {
      const receipt = await profilesApi.delete(profileId);
      set((state) => {
        const remaining = state.profiles.filter((p) => p.id !== profileId);
        return {
          profiles: remaining,
          selectedPersonId:
            state.selectedPersonId === profileId ? remaining[0]?.id || '' : state.selectedPersonId,
          lastDeletionReceipt: receipt,
        };
      });
      return receipt;
    },

    setSelectedPerson: (personId) => set({ selectedPersonId: personId }),

    loadGarments: async ({ append = false } = {}) => {
      const cursor = append ? get().garmentsNextCursor || undefined : undefined;
      const res = await garmentsApi.list({ scope: 'all', limit: 50, cursor });
      const mapped = res.items.map(mapGarmentFromApi);
      set((state) => {
        const merged = append ? [...state.allGarments, ...mapped] : mapped;
        const firstEligible = merged.find((g) => g.isTryonSupported && g.category === 'upper_body');
        const currentUpper = state.selectedGarments.upperId;
        const keepUpper = currentUpper && merged.some((g) => g.id === currentUpper);
        return {
          allGarments: merged,
          garmentsHasMore: res.page.has_more,
          garmentsNextCursor: res.page.next_cursor,
          selectedGarments: keepUpper
            ? state.selectedGarments
            : { ...state.selectedGarments, upperId: firstEligible?.id || null },
        };
      });
    },

    refreshGarmentById: async (garmentId) => {
      try {
        const res = await garmentsApi.get(garmentId);
        const mapped = mapGarmentFromApi(res);
        get().upsertGarmentInState(mapped);
        return mapped;
      } catch {
        return null;
      }
    },

    upsertGarmentInState: (garment) => {
      set((state) => {
        const exists = state.allGarments.some((g) => g.id === garment.id);
        return {
          allGarments: exists
            ? state.allGarments.map((g) => (g.id === garment.id ? garment : g))
            : [garment, ...state.allGarments],
        };
      });
    },

    deleteUserGarment: async (garmentId) => {
      const receipt = await garmentsApi.delete(garmentId);
      set((state) => ({
        allGarments: state.allGarments.filter((g) => g.id !== garmentId),
        wardrobeIds: state.wardrobeIds.filter((id) => id !== garmentId),
        wardrobeItems: state.wardrobeItems.filter((w) => w.garment_id !== garmentId),
        selectedGarments: {
          upperId: state.selectedGarments.upperId === garmentId ? null : state.selectedGarments.upperId,
          lowerId: state.selectedGarments.lowerId === garmentId ? null : state.selectedGarments.lowerId,
          outerId: state.selectedGarments.outerId === garmentId ? null : state.selectedGarments.outerId,
        },
        lastDeletionReceipt: receipt,
      }));
      return receipt;
    },

    loadWardrobe: async () => {
      const res = await wardrobeApi.list({ limit: 100 });
      set({
        wardrobeItems: res.items,
        wardrobeIds: res.items.map((item) => item.garment_id),
      });
    },

    toggleWardrobe: async (garmentId) => {
      const currentlyIn = get().wardrobeIds.includes(garmentId);
      if (currentlyIn) {
        await wardrobeApi.remove(garmentId);
        set((state) => ({
          wardrobeIds: state.wardrobeIds.filter((id) => id !== garmentId),
          wardrobeItems: state.wardrobeItems.filter((w) => w.garment_id !== garmentId),
          allGarments: state.allGarments.map((g) =>
            g.id === garmentId ? { ...g, inWardrobe: false } : g
          ),
        }));
      } else {
        const added = await wardrobeApi.add(garmentId);
        const mappedGarment = mapGarmentFromApi(added.garment);
        set((state) => ({
          wardrobeIds: state.wardrobeIds.includes(garmentId)
            ? state.wardrobeIds
            : [garmentId, ...state.wardrobeIds],
          wardrobeItems: [
            added,
            ...state.wardrobeItems.filter((w) => w.garment_id !== garmentId),
          ],
          allGarments: state.allGarments.some((g) => g.id === garmentId)
            ? state.allGarments.map((g) => (g.id === garmentId ? mappedGarment : g))
            : [mappedGarment, ...state.allGarments],
        }));
      }
    },

    selectGarment: (garment) => {
      set((state) => {
        if (garment.category === 'upper_body') {
          return { selectedGarments: { ...state.selectedGarments, upperId: garment.id } };
        }
        if (garment.category === 'lower_body') {
          return { selectedGarments: { ...state.selectedGarments, lowerId: garment.id } };
        }
        if (garment.category === 'outerwear') {
          return { selectedGarments: { ...state.selectedGarments, outerId: garment.id } };
        }
        return state;
      });
    },

    clearGarmentSlot: (slot) => {
      set((state) => {
        const next = { ...state.selectedGarments };
        if (slot === 'upper') next.upperId = null;
        if (slot === 'lower') next.lowerId = null;
        if (slot === 'outer') next.outerId = null;
        return { selectedGarments: next };
      });
    },

    updateCustomization: (partial) => {
      set((state) => ({ customization: { ...state.customization, ...partial } }));
    },

    startTryOnJob: async (options = {}) => {
      const s = get();
      if (!s.selectedPersonId || !s.selectedGarments.upperId) {
        set({
          tryOnError: 'Select a validated personal profile and a V1-supported upper-body garment first.',
        });
        return null;
      }
      set({ isSubmittingTryOn: true, tryOnError: null });
      try {
        const idemKey =
          typeof crypto !== 'undefined' && crypto.randomUUID
            ? `ui-${crypto.randomUUID()}`
            : `ui-${Date.now()}`;
        const job = await tryonApi.createJob(
          {
            person_profile_id: s.selectedPersonId,
            garment_id: s.selectedGarments.upperId,
            force_regenerate: Boolean(options.forceRegenerate),
            generation_settings: {
              target_resolution: options.targetResolution || '768x1024',
              provider_preference: 'default',
            },
          },
          idemKey
        );
        set((state) => ({
          activeTryOnJob: job,
          tryOnHistory: [job, ...state.tryOnHistory.filter((j) => j.job_id !== job.job_id)].slice(0, 12),
        }));
        return job;
      } catch (err) {
        const msg = err instanceof Error ? err.message : 'Unable to start try-on job.';
        set({ tryOnError: msg });
        return null;
      } finally {
        set({ isSubmittingTryOn: false });
      }
    },

    pollTryOnJob: async (jobId) => {
      try {
        const job = await tryonApi.getJob(jobId);
        set((state) => ({
          activeTryOnJob:
            state.activeTryOnJob?.job_id === jobId ? job : state.activeTryOnJob,
          tryOnHistory: state.tryOnHistory.map((j) => (j.job_id === jobId ? job : j)),
          tryOnError: job.error ? `${job.error.code}: ${job.error.message}` : null,
        }));
        return job;
      } catch (err) {
        set({ tryOnError: err instanceof Error ? err.message : 'Failed to poll job status.' });
        return null;
      }
    },

    regenerateTryOnJob: async (jobId) => {
      set({ isSubmittingTryOn: true, tryOnError: null });
      try {
        const job = await tryonApi.regenerateJob(jobId);
        set((state) => ({
          activeTryOnJob: job,
          tryOnHistory: [job, ...state.tryOnHistory.filter((j) => j.job_id !== job.job_id)].slice(0, 12),
        }));
        return job;
      } catch (err) {
        set({ tryOnError: err instanceof Error ? err.message : 'Regeneration failed.' });
        return null;
      } finally {
        set({ isSubmittingTryOn: false });
      }
    },

    cancelTryOnJob: async (jobId) => {
      try {
        const job = await tryonApi.cancelJob(jobId);
        set((state) => ({
          activeTryOnJob: state.activeTryOnJob?.job_id === jobId ? job : state.activeTryOnJob,
          tryOnHistory: state.tryOnHistory.map((j) => (j.job_id === jobId ? job : j)),
        }));
        return job;
      } catch (err) {
        set({ tryOnError: err instanceof Error ? err.message : 'Could not cancel job.' });
        return null;
      }
    },

    refreshTryOnResultUrl: async (resultId) => {
      try {
        const fresh = await tryonApi.getResult(resultId);
        set((state) => {
          if (state.activeTryOnJob?.result?.id === resultId) {
            return {
              activeTryOnJob: {
                ...state.activeTryOnJob,
                result: fresh,
              },
            };
          }
          return state;
        });
        return fresh.preview_url.url;
      } catch {
        return null;
      }
    },

    loadOutfits: async () => {
      const res = await outfitsApi.list({ limit: 50 });
      const mapped = res.items.map(mapOutfitFromApi);
      set((state) => {
        const validCompare = state.compareOutfitIds.filter((id) =>
          mapped.some((o) => o.id === id)
        );
        return {
          savedOutfits: mapped,
          compareOutfitIds:
            validCompare.length > 0 ? validCompare : mapped.slice(0, 3).map((o) => o.id),
        };
      });
    },

    refreshOutfitById: async (outfitId) => {
      try {
        const res = await outfitsApi.get(outfitId);
        const mapped = mapOutfitFromApi(res);
        set((state) => ({
          savedOutfits: state.savedOutfits.map((o) => (o.id === outfitId ? mapped : o)),
          compareOutfitsData: state.compareOutfitsData.map((o) =>
            o.id === outfitId ? mapped : o
          ),
        }));
        return mapped;
      } catch {
        return null;
      }
    },

    saveResultAsOutfit: async (resultId, name, notes) => {
      const saved = await outfitsApi.create({
        name: name.trim(),
        tryon_result_id: resultId,
        notes: notes?.trim() || null,
      });
      const mapped = mapOutfitFromApi(saved);
      set((state) => ({
        savedOutfits: [mapped, ...state.savedOutfits.filter((o) => o.id !== mapped.id)],
      }));
      return mapped;
    },

    renameSavedOutfit: async (outfitId, name, notes) => {
      const updated = await outfitsApi.update(outfitId, {
        name: name.trim(),
        ...(notes !== undefined ? { notes } : {}),
      });
      const mapped = mapOutfitFromApi(updated);
      set((state) => ({
        savedOutfits: state.savedOutfits.map((o) => (o.id === outfitId ? mapped : o)),
        compareOutfitsData: state.compareOutfitsData.map((o) =>
          o.id === outfitId ? mapped : o
        ),
      }));
    },

    deleteSavedOutfit: async (outfitId) => {
      const receipt = await outfitsApi.delete(outfitId);
      set((state) => ({
        savedOutfits: state.savedOutfits.filter((o) => o.id !== outfitId),
        compareOutfitIds: state.compareOutfitIds.filter((id) => id !== outfitId),
        compareOutfitsData: state.compareOutfitsData.filter((o) => o.id !== outfitId),
        lastDeletionReceipt: receipt,
      }));
      return receipt;
    },

    loadOutfitIntoTryOn: (outfit) => {
      set({
        selectedPersonId: outfit.personId,
        selectedGarments: outfit.garmentIds,
        customization: outfit.customization,
      });
    },

    addToCompare: (outfitId) => {
      set((state) => {
        if (state.compareOutfitIds.includes(outfitId)) return state;
        const next = [...state.compareOutfitIds, outfitId].slice(-3);
        return { compareOutfitIds: next };
      });
    },

    removeFromCompare: (outfitId) => {
      set((state) => ({
        compareOutfitIds: state.compareOutfitIds.filter((id) => id !== outfitId),
        compareOutfitsData: state.compareOutfitsData.filter((o) => o.id !== outfitId),
      }));
    },

    replaceCompareSlot: (index, outfitId) => {
      set((state) => {
        const next = [...state.compareOutfitIds];
        const existingIdx = next.indexOf(outfitId);
        if (existingIdx !== -1 && existingIdx !== index) {
          const temp = next[index];
          next[index] = outfitId;
          next[existingIdx] = temp;
        } else {
          next[index] = outfitId;
        }
        return { compareOutfitIds: next };
      });
    },

    loadCompareOutfits: async (ids) => {
      const targetIds = (ids ?? get().compareOutfitIds).slice(0, 3);
      if (targetIds.length === 0) {
        set({ compareOutfitsData: [] });
        return;
      }
      const res = await outfitsApi.compare(targetIds);
      set({ compareOutfitsData: res.items.map(mapOutfitFromApi) });
    },

    toggleTheme: async () => {
      const nextTheme = get().settings.theme === 'light' ? 'dark' : 'light';
      applyThemeClass(nextTheme);
      set((state) => ({ settings: { ...state.settings, theme: nextTheme } }));
      if (get().authStatus === 'authenticated') {
        try {
          await get().updateUserMe({ preferences: { theme: nextTheme } });
        } catch {
          // Non-fatal UI theme fallback
        }
      }
    },

    updateUserMe: async (payload) => {
      const updated = await usersApi.patchMe(payload);
      const nextTheme = updated.preferences.theme === 'dark' ? 'dark' : 'light';
      applyThemeClass(nextTheme);
      set((state) => ({
        userMe: updated,
        userProfile: userMeToProfile(updated),
        settings: {
          ...state.settings,
          theme: nextTheme,
          showPrototypeStatusLabels: updated.preferences.show_ai_badges,
        },
      }));
      return updated;
    },

    updateSettings: async (partial) => {
      const next = { ...get().settings, ...partial };
      if (partial.theme) applyThemeClass(partial.theme);
      set({ settings: next });
      if (get().authStatus === 'authenticated') {
        await get().updateUserMe({
          preferences: {
            ...(partial.theme ? { theme: partial.theme } : {}),
            ...(partial.showPrototypeStatusLabels !== undefined
              ? { show_ai_badges: partial.showPrototypeStatusLabels }
              : {}),
            image_privacy_mode: 'private_signed',
          },
        });
      }
    },

    markNotificationRead: (id) => {
      set((state) => ({
        notifications: state.notifications.map((n) => (n.id === id ? { ...n, read: true } : n)),
      }));
    },

    markAllNotificationsRead: () => {
      set((state) => ({
        notifications: state.notifications.map((n) => ({ ...n, read: true })),
      }));
    },
  };
});
