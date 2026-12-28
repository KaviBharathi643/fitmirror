export type ThemeMode = 'light' | 'dark';

export type GarmentCategory = 'upper_body' | 'lower_body' | 'outerwear';

export type GarmentSubcategory =
  | 'Formal Shirts'
  | 'Casual Shirts'
  | 'T-Shirts'
  | 'Polo Shirts'
  | 'Sweatshirts'
  | 'Jackets'
  | 'Blazers'
  | 'Formal Trousers'
  | 'Jeans'
  | 'Chinos'
  | 'Formal Blazers'
  | 'Casual Blazers';

export type SleeveType = 'Full Sleeve' | 'Half Sleeve' | 'Sleeveless' | 'Long Sleeve' | 'N/A';

export type StyleType =
  | 'Formal'
  | 'Smart Casual'
  | 'Casual'
  | 'Minimalist'
  | 'Streetwear'
  | 'Business';

export type ImportSource = 'Built-in' | 'Amazon' | 'Flipkart' | 'Myntra' | 'Other';

export interface PersonModel {
  id: string;
  name: string;
  styleTag: string;
  bodyType: string;
  skinTone: string;
  hairStyle: string;
  heightCm: number;
  pose: string;
  description: string;
  profileImage: string;
  fullBodyImage: string;
  previewImage: string;
  measurements: {
    chest: string;
    waist: string;
    shoulder: string;
  };
}

export interface Garment {
  id: string;
  name: string;
  category: GarmentCategory;
  subcategory: GarmentSubcategory;
  image: string;
  color: string;
  colorHex: string;
  secondaryColorHex?: string;
  pattern: 'Solid' | 'Striped' | 'Checked' | 'Textured' | 'Herringbone' | 'Minimal Print';
  sleeveType: SleeveType;
  styleType: StyleType;
  price: number;
  brand: string;
  material: string;
  fit: 'Slim' | 'Tailored' | 'Regular' | 'Relaxed';
  description: string;
  source?: ImportSource;
  sourceUrl?: string;
  isImported?: boolean;
}

export type ShirtSleeveSetting = 'full' | 'half' | 'folded';
export type ShirtTuckSetting = 'tucked' | 'untucked';
export type BlazerStateSetting = 'open' | 'closed' | 'buttoned' | 'unbuttoned';
export type TrouserStyleSetting = 'tailored' | 'slim' | 'relaxed';
export type LayerModeSetting = 'shirt_only' | 'shirt_blazer' | 'shirt_jacket';

export interface OutfitCustomization {
  shirtSleeve: ShirtSleeveSetting;
  shirtTuck: ShirtTuckSetting;
  blazerState: BlazerStateSetting;
  trouserStyle: TrouserStyleSetting;
  trouserColorOverride: string | null;
  layerMode: LayerModeSetting;
}

export interface SelectedGarments {
  upperId: string | null;
  lowerId: string | null;
  outerId: string | null;
}

export interface SavedOutfit {
  id: string;
  name: string;
  personId: string;
  garmentIds: SelectedGarments;
  customization: OutfitCustomization;
  previewImage: string;
  createdAt: string;
  updatedAt: string;
  isPrepreparedComposite?: boolean;
  notes?: string;
}

export interface TryOnRenderRequest {
  person: PersonModel;
  upperGarment: Garment | null;
  lowerGarment: Garment | null;
  outerGarment: Garment | null;
  customization: OutfitCustomization;
}

export interface TryOnRenderResult {
  previewImage: string;
  renderMode: 'preprepared_composite' | 'illustrative_studio_preview';
  compositeLabel: string;
  appliedSummary: string;
  latencyMs: number;
  aiStatus: {
    preview: string;
    garmentDetection: string;
    personProcessing: string;
    model: string;
  };
}

export interface ITryOnService {
  renderOutfit(request: TryOnRenderRequest): Promise<TryOnRenderResult>;
  simulateGarmentDetection(imageSrc: string, sourceHint?: ImportSource): Promise<Partial<Garment>>;
}

export interface NotificationItem {
  id: string;
  title: string;
  description: string;
  time: string;
  read: boolean;
  type: 'info' | 'prototype' | 'wardrobe';
}

export type ImagePrivacyMode = 'local_only' | 'session_ephemeral' | 'blur_metadata';

export interface UserProfile {
  displayName: string;
  email: string;
  role: string;
  location: string;
  preferredCategories: GarmentCategory[];
  preferredStyles: StyleType[];
  avatarInitials: string;
}

export interface AppSettings {
  theme: ThemeMode;
  imagePrivacy: ImagePrivacyMode;
  showPrototypeStatusLabels: boolean;
  simulatedLatencyMs: number;
  autoSaveHistory: boolean;
}

export interface RecentTryOnEntry {
  id: string;
  personId: string;
  garmentIds: SelectedGarments;
  customization: OutfitCustomization;
  previewImage: string;
  timestamp: string;
  label: string;
}
