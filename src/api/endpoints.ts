import { apiRequest, clearAuthTokens, getRefreshToken, setAuthTokens } from '@/api/client';
import type {
  AuthResponse,
  ConfirmClassificationPayload,
  ConfirmGarmentUploadResponse,
  ConfirmProfileUploadResponse,
  CreateProfilePayload,
  CreateTryOnJobPayload,
  DeletionReceiptResponse,
  GarmentListResponse,
  GarmentSummaryOut,
  GarmentUploadUrlPayload,
  GarmentUploadUrlResponse,
  ImportGarmentUrlResponse,
  LoginPayload,
  OutfitCompareResponse,
  OutfitListResponse,
  OutfitOut,
  ProfileListResponse,
  ProfileSummaryOut,
  ProfileUploadUrlResponse,
  RegisterPayload,
  TryOnExportUrlOut,
  TryOnJobOut,
  TryOnResultOut,
  UpdateGarmentPayload,
  UpdateUserMePayload,
  UserMeResponse,
  ValidationStatusResponse,
  WardrobeItemOut,
  WardrobeListResponse,
} from '@/api/types';

export interface CreateOutfitPayload {
  name: string;
  tryon_result_id: string;
  notes?: string | null;
}

export async function computeFileSha256Base64(file: File | Blob): Promise<string | null> {
  try {
    if (typeof crypto === 'undefined' || !crypto.subtle) return null;
    const buffer = await file.arrayBuffer();
    const digest = await crypto.subtle.digest('SHA-256', buffer);
    const bytes = new Uint8Array(digest);
    let binary = '';
    for (let i = 0; i < bytes.byteLength; i += 1) {
      binary += String.fromCharCode(bytes[i]);
    }
    return btoa(binary);
  } catch {
    return null;
  }
}

export async function uploadFileToPresignedS3(
  uploadUrl: string,
  requiredHeaders: Record<string, string>,
  file: File | Blob
): Promise<void> {
  // Browsers forbid setting Content-Length explicitly on fetch; Fetch sets exact body size automatically.
  const safeHeaders: Record<string, string> = {};
  for (const [k, v] of Object.entries(requiredHeaders)) {
    if (k.toLowerCase() !== 'content-length') {
      safeHeaders[k] = v;
    }
  }

  const res = await fetch(uploadUrl, {
    method: 'PUT',
    headers: safeHeaders,
    body: file,
  });

  if (!res.ok) {
    throw new Error(`Direct S3 upload failed with HTTP ${res.status}.`);
  }
}

export const authApi = {
  async register(payload: RegisterPayload): Promise<AuthResponse> {
    const res = await apiRequest<AuthResponse>('/api/v1/auth/register', {
      method: 'POST',
      body: payload,
      auth: false,
      retryOnAuthFailure: false,
    });
    setAuthTokens(res.tokens);
    return res;
  },

  async login(payload: LoginPayload): Promise<AuthResponse> {
    const res = await apiRequest<AuthResponse>('/api/v1/auth/login', {
      method: 'POST',
      body: payload,
      auth: false,
      retryOnAuthFailure: false,
    });
    setAuthTokens(res.tokens);
    return res;
  },

  async logout(allSessions = false): Promise<void> {
    const refreshToken = getRefreshToken();
    try {
      await apiRequest<void>('/api/v1/auth/logout', {
        method: 'POST',
        body: { refresh_token: refreshToken, all_sessions: allSessions },
        auth: true,
        retryOnAuthFailure: false,
      });
    } finally {
      clearAuthTokens();
    }
  },
};

export const usersApi = {
  getMe(): Promise<UserMeResponse> {
    return apiRequest<UserMeResponse>('/api/v1/users/me');
  },

  patchMe(payload: UpdateUserMePayload): Promise<UserMeResponse> {
    return apiRequest<UserMeResponse>('/api/v1/users/me', {
      method: 'PATCH',
      body: payload,
    });
  },

  async deleteMe(): Promise<DeletionReceiptResponse> {
    const res = await apiRequest<DeletionReceiptResponse>('/api/v1/users/me', {
      method: 'DELETE',
    });
    clearAuthTokens();
    return res;
  },
};

export const profilesApi = {
  list(params: { cursor?: string; limit?: number; include_samples?: boolean } = {}): Promise<ProfileListResponse> {
    const qs = new URLSearchParams();
    if (params.cursor) qs.set('cursor', params.cursor);
    if (params.limit) qs.set('limit', String(params.limit));
    if (params.include_samples !== undefined) qs.set('include_samples', String(params.include_samples));
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return apiRequest<ProfileListResponse>(`/api/v1/profiles${suffix}`);
  },

  get(profileId: string): Promise<ProfileSummaryOut> {
    return apiRequest<ProfileSummaryOut>(`/api/v1/profiles/${profileId}`);
  },

  create(payload: CreateProfilePayload): Promise<ProfileSummaryOut> {
    return apiRequest<ProfileSummaryOut>('/api/v1/profiles', {
      method: 'POST',
      body: payload,
    });
  },

  rename(profileId: string, name: string): Promise<ProfileSummaryOut> {
    return apiRequest<ProfileSummaryOut>(`/api/v1/profiles/${profileId}`, {
      method: 'PATCH',
      body: { name },
    });
  },

  requestUploadUrl(
    profileId: string,
    payload: {
      content_type: 'image/jpeg' | 'image/png' | 'image/webp';
      byte_size: number;
      sha256_base64?: string | null;
    }
  ): Promise<ProfileUploadUrlResponse> {
    return apiRequest<ProfileUploadUrlResponse>(`/api/v1/profiles/${profileId}/photo/upload-url`, {
      method: 'POST',
      body: payload,
    });
  },

  confirmUpload(profileId: string, uploadId: string): Promise<ConfirmProfileUploadResponse> {
    return apiRequest<ConfirmProfileUploadResponse>(`/api/v1/profiles/${profileId}/photo/confirm`, {
      method: 'POST',
      body: { upload_id: uploadId },
    });
  },

  getValidationStatus(profileId: string): Promise<ValidationStatusResponse> {
    return apiRequest<ValidationStatusResponse>(`/api/v1/profiles/${profileId}/validation-status`);
  },

  delete(profileId: string): Promise<DeletionReceiptResponse> {
    return apiRequest<DeletionReceiptResponse>(`/api/v1/profiles/${profileId}`, {
      method: 'DELETE',
    });
  },
};

export const garmentsApi = {
  list(params: {
    scope?: 'all' | 'catalog' | 'mine';
    q?: string;
    category?: string;
    subcategory?: string;
    tryon_supported?: boolean;
    color?: string;
    source?: string;
    sort?: 'newest' | 'name_asc' | 'price_asc' | 'price_desc';
    cursor?: string;
    limit?: number;
  } = {}): Promise<GarmentListResponse> {
    const qs = new URLSearchParams();
    if (params.scope) qs.set('scope', params.scope);
    if (params.q) qs.set('q', params.q);
    if (params.category) qs.set('category', params.category);
    if (params.subcategory) qs.set('subcategory', params.subcategory);
    if (params.tryon_supported !== undefined) {
      qs.set('tryon_supported', String(params.tryon_supported));
    }
    if (params.color) qs.set('color', params.color);
    if (params.source) qs.set('source', params.source);
    if (params.sort) qs.set('sort', params.sort);
    if (params.cursor) qs.set('cursor', params.cursor);
    if (params.limit) qs.set('limit', String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return apiRequest<GarmentListResponse>(`/api/v1/garments${suffix}`);
  },

  get(garmentId: string): Promise<GarmentSummaryOut> {
    return apiRequest<GarmentSummaryOut>(`/api/v1/garments/${garmentId}`);
  },

  requestUploadUrl(payload: GarmentUploadUrlPayload): Promise<GarmentUploadUrlResponse> {
    return apiRequest<GarmentUploadUrlResponse>('/api/v1/garments/upload-url', {
      method: 'POST',
      body: payload,
    });
  },

  confirmUpload(
    garmentId: string,
    payload: { upload_id: string; crop_bbox?: number[] | null }
  ): Promise<ConfirmGarmentUploadResponse> {
    return apiRequest<ConfirmGarmentUploadResponse>(`/api/v1/garments/${garmentId}/confirm-upload`, {
      method: 'POST',
      body: payload,
    });
  },

  importUrl(payload: { url: string; name?: string | null }): Promise<ImportGarmentUrlResponse> {
    return apiRequest<ImportGarmentUrlResponse>('/api/v1/garments/import-url', {
      method: 'POST',
      body: payload,
    });
  },

  confirmClassification(
    garmentId: string,
    payload: ConfirmClassificationPayload
  ): Promise<GarmentSummaryOut> {
    return apiRequest<GarmentSummaryOut>(`/api/v1/garments/${garmentId}/confirm-classification`, {
      method: 'POST',
      body: payload,
    });
  },

  update(garmentId: string, payload: UpdateGarmentPayload): Promise<GarmentSummaryOut> {
    return apiRequest<GarmentSummaryOut>(`/api/v1/garments/${garmentId}`, {
      method: 'PATCH',
      body: payload,
    });
  },

  delete(garmentId: string): Promise<DeletionReceiptResponse> {
    return apiRequest<DeletionReceiptResponse>(`/api/v1/garments/${garmentId}`, {
      method: 'DELETE',
    });
  },
};

export const wardrobeApi = {
  list(params: {
    q?: string;
    category?: string;
    color?: string;
    tryon_supported?: boolean;
    cursor?: string;
    limit?: number;
  } = {}): Promise<WardrobeListResponse> {
    const qs = new URLSearchParams();
    if (params.q) qs.set('q', params.q);
    if (params.category) qs.set('category', params.category);
    if (params.color) qs.set('color', params.color);
    if (params.tryon_supported !== undefined) {
      qs.set('tryon_supported', String(params.tryon_supported));
    }
    if (params.cursor) qs.set('cursor', params.cursor);
    if (params.limit) qs.set('limit', String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return apiRequest<WardrobeListResponse>(`/api/v1/wardrobe${suffix}`);
  },

  add(garmentId: string): Promise<WardrobeItemOut> {
    return apiRequest<WardrobeItemOut>(`/api/v1/wardrobe/${garmentId}`, {
      method: 'PUT',
    });
  },

  remove(garmentId: string): Promise<void> {
    return apiRequest<void>(`/api/v1/wardrobe/${garmentId}`, {
      method: 'DELETE',
    });
  },
};

export const tryonApi = {
  createJob(payload: CreateTryOnJobPayload, idempotencyKey?: string): Promise<TryOnJobOut> {
    const headers: Record<string, string> = {};
    if (idempotencyKey) {
      headers['Idempotency-Key'] = idempotencyKey;
    }
    return apiRequest<TryOnJobOut>('/api/v1/tryon/jobs', {
      method: 'POST',
      body: payload,
      headers,
    });
  },

  getJob(jobId: string): Promise<TryOnJobOut> {
    return apiRequest<TryOnJobOut>(`/api/v1/tryon/jobs/${jobId}`);
  },

  regenerateJob(jobId: string, idempotencyKey?: string): Promise<TryOnJobOut> {
    const headers: Record<string, string> = {};
    if (idempotencyKey) {
      headers['Idempotency-Key'] = idempotencyKey;
    }
    return apiRequest<TryOnJobOut>(`/api/v1/tryon/jobs/${jobId}/regenerate`, {
      method: 'POST',
      headers,
    });
  },

  cancelJob(jobId: string): Promise<TryOnJobOut> {
    return apiRequest<TryOnJobOut>(`/api/v1/tryon/jobs/${jobId}/cancel`, {
      method: 'POST',
    });
  },

  getResult(resultId: string): Promise<TryOnResultOut> {
    return apiRequest<TryOnResultOut>(`/api/v1/tryon/results/${resultId}`);
  },

  getResultExportUrl(resultId: string): Promise<TryOnExportUrlOut> {
    return apiRequest<TryOnExportUrlOut>(`/api/v1/tryon/results/${resultId}/export-url`);
  },
};

export const outfitsApi = {
  list(params: {
    person_profile_id?: string;
    q?: string;
    cursor?: string;
    limit?: number;
  } = {}): Promise<OutfitListResponse> {
    const qs = new URLSearchParams();
    if (params.person_profile_id) qs.set('person_profile_id', params.person_profile_id);
    if (params.q) qs.set('q', params.q);
    if (params.cursor) qs.set('cursor', params.cursor);
    if (params.limit) qs.set('limit', String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return apiRequest<OutfitListResponse>(`/api/v1/outfits${suffix}`);
  },

  create(payload: CreateOutfitPayload, idempotencyKey?: string): Promise<OutfitOut> {
    const headers: Record<string, string> = {};
    if (idempotencyKey) {
      headers['Idempotency-Key'] = idempotencyKey;
    }
    return apiRequest<OutfitOut>('/api/v1/outfits', {
      method: 'POST',
      body: payload,
      headers,
    });
  },

  get(outfitId: string): Promise<OutfitOut> {
    return apiRequest<OutfitOut>(`/api/v1/outfits/${outfitId}`);
  },

  update(
    outfitId: string,
    payload: { name?: string; notes?: string | null }
  ): Promise<OutfitOut> {
    return apiRequest<OutfitOut>(`/api/v1/outfits/${outfitId}`, {
      method: 'PATCH',
      body: payload,
    });
  },

  compare(ids: string[]): Promise<OutfitCompareResponse> {
    const qs = new URLSearchParams({ ids: ids.join(',') });
    return apiRequest<OutfitCompareResponse>(`/api/v1/outfits/compare?${qs.toString()}`);
  },

  delete(outfitId: string): Promise<DeletionReceiptResponse> {
    return apiRequest<DeletionReceiptResponse>(`/api/v1/outfits/${outfitId}`, {
      method: 'DELETE',
    });
  },
};
