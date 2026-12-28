export interface ApiErrorDetail {
  field: string;
  issue: string;
}

export interface ApiErrorEnvelope {
  error: {
    code: string;
    message: string;
    request_id?: string | null;
    retryable?: boolean;
    details?: ApiErrorDetail[];
  };
}

export interface PageMetaOut {
  next_cursor: string | null;
  has_more: boolean;
  limit: number;
}

export interface SignedUrlOut {
  url: string;
  expires_at: string;
}

// --- Auth ---

export interface RegisterPayload {
  email: string;
  password: string;
  display_name: string;
  is_adult_confirmed: boolean;
  accepted_terms_version?: string;
}

export interface LoginPayload {
  email: string;
  password: string;
}

export interface AuthUserOut {
  id: string;
  display_name: string;
  email: string;
  role: string;
  is_adult_confirmed: boolean;
  created_at: string;
}

export interface AuthTokensOut {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface AuthResponse {
  user: AuthUserOut;
  tokens: AuthTokensOut;
}

export interface RefreshResponse {
  tokens: AuthTokensOut;
}

// --- Users & Deletions ---

export interface UserPreferencesOut {
  location: string | null;
  preferred_categories: string[];
  preferred_styles: string[];
  theme: 'light' | 'dark' | string;
  image_privacy_mode: string;
  show_ai_badges: boolean;
  updated_at: string;
}

export interface UserCountsOut {
  saved_outfits_count: number;
  wardrobe_count: number;
  profiles_count: number;
}

export interface UserMeResponse {
  id: string;
  display_name: string;
  email: string | null;
  role: string;
  is_adult_confirmed: boolean;
  account_status: string;
  created_at: string;
  preferences: UserPreferencesOut;
  counts: UserCountsOut;
}

export interface UpdateUserMePayload {
  display_name?: string;
  preferences?: {
    location?: string | null;
    preferred_categories?: string[];
    preferred_styles?: string[];
    theme?: 'light' | 'dark';
    image_privacy_mode?: 'private_signed';
    show_ai_badges?: boolean;
  };
}

export interface DeletionReceiptResponse {
  deletion_request_id: string;
  target_type: string;
  status: string;
  sla_deadline_at: string;
  backup_disclosure?: string;
}

// --- Profiles ---

export interface ConsentItemPayload {
  consent_type: 'portrait_storage_india' | 'ephemeral_inference_singapore' | 'no_training_policy';
  policy_version: string;
  granted: boolean;
}

export interface CreateProfilePayload {
  name: string;
  framing_type: 'upper_body' | 'full_body';
  is_self_portrait_attested: boolean;
  consents: ConsentItemPayload[];
}

export interface ProfileSummaryOut {
  id: string;
  is_sample_model: boolean;
  name: string;
  framing_type: 'upper_body' | 'full_body' | string;
  validation_status: 'pending_upload' | 'validating' | 'ready' | 'rejected' | 'failed' | string;
  active_repr_id: string | null;
  preview_url: SignedUrlOut | null;
  rejection_code: string | null;
  rejection_message: string | null;
  created_at: string;
}

export interface ProfileListResponse {
  items: ProfileSummaryOut[];
  page: PageMetaOut;
}

export interface ProfileUploadUrlResponse {
  upload_id: string;
  upload_url: string;
  required_headers: Record<string, string>;
  expires_at: string;
}

export interface ConfirmProfileUploadResponse {
  profile_id: string;
  validation_status: string;
  poll_url: string;
}

export interface ValidationStatusResponse {
  profile_id: string;
  validation_status: 'pending_upload' | 'validating' | 'ready' | 'rejected' | 'failed' | string;
  active_repr_id: string | null;
  rejection_code: string | null;
  rejection_message: string | null;
}

// --- Garments & Wardrobe ---

export interface SignedGarmentAssetOut {
  role: string;
  url: string;
  expires_at: string;
}

export interface GarmentSummaryOut {
  id: string;
  is_system_catalog: boolean;
  owner_user_id: string | null;
  name: string;
  category: 'upper_body' | 'lower_body' | 'outerwear' | 'other';
  subcategory: string;
  is_tryon_supported: boolean;
  extraction_status: 'pending_upload' | 'processing' | 'needs_confirmation' | 'ready' | 'rejected' | string;
  color: string | null;
  color_hex: string | null;
  pattern: string | null;
  sleeve_type: string | null;
  style_type: string | null;
  fit_type: string | null;
  brand: string | null;
  price_inr: string | number | null;
  import_source: string;
  source_url: string | null;
  garment_version: number;
  predicted_attrs: Record<string, unknown>;
  rejection_reason: string | null;
  user_confirmed_at: string | null;
  image_url: SignedGarmentAssetOut | null;
  assets: SignedGarmentAssetOut[];
  in_wardrobe: boolean;
  created_at: string;
  updated_at: string;
}

export interface GarmentListResponse {
  items: GarmentSummaryOut[];
  page: PageMetaOut;
}

export interface GarmentUploadUrlPayload {
  draft_garment_id?: string | null;
  name?: string | null;
  category?: 'upper_body' | 'lower_body' | 'outerwear' | 'other';
  subcategory?: string;
  content_type: 'image/jpeg' | 'image/png' | 'image/webp';
  byte_size: number;
  sha256_base64?: string | null;
}

export interface GarmentUploadUrlResponse {
  garment_id: string;
  upload_id: string;
  upload_url: string;
  required_headers: Record<string, string>;
  expires_at: string;
  max_bytes: number;
}

export interface ConfirmGarmentUploadResponse {
  garment_id: string;
  extraction_status: string;
  poll_url: string;
}

export interface ImportGarmentUrlResponse {
  status: 'extracted' | 'manual_upload_required';
  platform: 'Amazon' | 'Flipkart' | 'Myntra' | 'Other';
  garment_id: string;
  suggested_name: string | null;
  source_url: string | null;
  message: string;
}

export interface ConfirmClassificationPayload {
  name?: string | null;
  category: 'upper_body' | 'lower_body' | 'outerwear' | 'other';
  subcategory: string;
  color?: string | null;
  color_hex?: string | null;
  pattern?: string | null;
  sleeve_type?: string | null;
  style_type?: string | null;
  fit_type?: string | null;
  brand?: string | null;
  price_inr?: number | null;
  add_to_wardrobe?: boolean;
}

export interface UpdateGarmentPayload {
  name?: string;
  category?: 'upper_body' | 'lower_body' | 'outerwear' | 'other';
  subcategory?: string;
  color?: string | null;
  color_hex?: string | null;
  brand?: string | null;
  price_inr?: number | null;
}

export interface WardrobeItemOut {
  garment_id: string;
  added_at: string;
  tryon_status_label: string;
  garment: GarmentSummaryOut;
}

export interface WardrobeListResponse {
  items: WardrobeItemOut[];
  page: PageMetaOut;
}

// --- Try-On ---

export type ProvenanceStatus = 'c2pa_signed' | 'iptc_only' | 'unsigned' | 'pending';

export interface CreateTryOnJobPayload {
  person_profile_id: string;
  garment_id: string;
  force_regenerate?: boolean;
  generation_settings?: {
    target_resolution?: '768x1024' | '576x864';
    provider_preference?: 'default' | 'vertex_ai' | 'fashn_vton_1_5';
  };
  customization?: Record<string, unknown>;
}

export interface TryOnResultOut {
  id: string;
  job_id: string;
  person_profile_id: string;
  garment_id: string;
  width_px: number;
  height_px: number;
  preview_url: SignedUrlOut;
  ai_disclosure_badge: string;
  provenance_status: ProvenanceStatus;
  moderation_status: string;
  expires_at: string;
  created_at: string;
}

export interface TryOnJobOut {
  job_id: string;
  status:
    | 'queued'
    | 'processing'
    | 'moderating'
    | 'retrying'
    | 'succeeded'
    | 'failed'
    | 'timed_out'
    | 'cancelled'
    | string;
  cache_hit: boolean;
  force_regenerate: boolean;
  person_profile_id: string;
  person_repr_id: string;
  garment_id: string;
  attempt_count: number;
  provider: string;
  model_version: string;
  duration_ms: number | null;
  error: { code: string; message: string } | null;
  result: TryOnResultOut | null;
  queued_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface TryOnExportUrlOut {
  result_id: string;
  url: string;
  expires_at: string;
  ai_disclosure_badge: string;
  provenance_status: ProvenanceStatus;
}

// --- Outfits ---

export interface OutfitSlotItemOut {
  slot: string;
  garment_id: string | null;
  snapshot: Record<string, unknown>;
}

export interface OutfitPersonMetaOut {
  person_profile_id: string;
  name: string;
  framing_type: string;
  is_sample_model: boolean;
}

export interface OutfitOut {
  id: string;
  name: string;
  notes: string | null;
  person_profile_id: string;
  person: OutfitPersonMetaOut | null;
  source_result_id: string | null;
  saved_image_url: SignedUrlOut;
  ai_disclosure_badge: string;
  garment_slots: OutfitSlotItemOut[];
  customization: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface OutfitListResponse {
  items: OutfitOut[];
  page: PageMetaOut;
}

export interface OutfitCompareResponse {
  items: OutfitOut[];
  count: number;
}
