import React, { useEffect, useState } from 'react';
import {
  AlertCircle,
  Check,
  CheckCircle2,
  Edit3,
  Loader2,
  Plus,
  RefreshCw,
  Shield,
  Sparkles,
  Trash2,
  Upload,
  User,
} from 'lucide-react';
import { useAppStore } from '@/store/useAppStore';
import { computeFileSha256Base64, profilesApi, uploadFileToPresignedS3 } from '@/api/endpoints';
import { ApiError } from '@/api/client';
import { GarmentCategory, PersonModel, StyleType } from '@/types';
import { PersonSelector } from '@/components/person/PersonSelector';
import { Modal } from '@/components/common/Modal';
import { ImageWithFallback } from '@/components/common/ImageWithFallback';

const CATEGORY_OPTIONS: Array<{ id: GarmentCategory; label: string }> = [
  { id: 'upper_body', label: 'Upper Body (Shirts, Tees, Polos)' },
  { id: 'lower_body', label: 'Lower Body (Trousers, Jeans, Chinos — Post-V1 Try-On)' },
  { id: 'outerwear', label: 'Outerwear (Blazers & Jackets — Post-V1 Try-On)' },
];

const STYLE_OPTIONS: StyleType[] = [
  'Formal',
  'Smart Casual',
  'Casual',
  'Minimalist',
  'Streetwear',
  'Business',
];

const ALLOWED_PORTRAIT_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp']);
const MIN_UPLOAD_BYTES = 1024;
const MAX_UPLOAD_BYTES = 15 * 1024 * 1024;

function validationStatusBadge(status?: string) {
  switch (status) {
    case 'ready':
      return 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-800/60';
    case 'validating':
      return 'bg-violet-50 text-violet-700 border-violet-200 dark:bg-violet-950/40 dark:text-violet-300 dark:border-violet-800/60';
    case 'rejected':
    case 'failed':
      return 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/40 dark:text-rose-300 dark:border-rose-800/60';
    default:
      return 'bg-amber-50 text-amber-800 border-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-800/60';
  }
}

export function ProfilePage() {
  const userProfile = useAppStore((s) => s.userProfile);
  const userMe = useAppStore((s) => s.userMe);
  const updateUserMe = useAppStore((s) => s.updateUserMe);
  const profiles = useAppStore((s) => s.profiles);
  const selectedPersonId = useAppStore((s) => s.selectedPersonId);
  const setSelectedPerson = useAppStore((s) => s.setSelectedPerson);
  const refreshProfiles = useAppStore((s) => s.refreshProfiles);
  const refreshProfileById = useAppStore((s) => s.refreshProfileById);
  const deletePersonalProfile = useAppStore((s) => s.deletePersonalProfile);
  const savedOutfitsCount = useAppStore((s) => s.savedOutfits.length);
  const wardrobeCount = useAppStore((s) => s.wardrobeIds.length);

  // Account preferences form
  const [displayName, setDisplayName] = useState(userProfile.displayName);
  const [location, setLocation] = useState(userProfile.location);
  const [preferredCategories, setPreferredCategories] = useState<GarmentCategory[]>(
    userProfile.preferredCategories
  );
  const [preferredStyles, setPreferredStyles] = useState<StyleType[]>(userProfile.preferredStyles);
  const [savingPrefs, setSavingPrefs] = useState(false);
  const [savedFeedback, setSavedFeedback] = useState(false);
  const [prefsError, setPrefsError] = useState<string | null>(null);

  useEffect(() => {
    setDisplayName(userProfile.displayName);
    setLocation(userProfile.location);
    setPreferredCategories(userProfile.preferredCategories);
    setPreferredStyles(userProfile.preferredStyles);
  }, [userProfile]);

  // Create profile + itemized consents modal
  const [createOpen, setCreateOpen] = useState(false);
  const [newProfileName, setNewProfileName] = useState('');
  const [newFramingType, setNewFramingType] = useState<'upper_body' | 'full_body'>('upper_body');
  const [selfAttested, setSelfAttested] = useState(false);
  const [consentIndia, setConsentIndia] = useState(false);
  const [consentSingapore, setConsentSingapore] = useState(false);
  const [consentNoTraining, setConsentNoTraining] = useState(false);
  const [creatingProfile, setCreatingProfile] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  // Rename / Delete personal profile modals
  const [renamingProfile, setRenamingProfile] = useState<PersonModel | null>(null);
  const [renameText, setRenameText] = useState('');
  const [deletingProfile, setDeletingProfile] = useState<PersonModel | null>(null);
  const [isDeletingProfile, setIsDeletingProfile] = useState(false);

  // Direct S3 portrait upload state
  const [uploadTargetProfile, setUploadTargetProfile] = useState<PersonModel | null>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [filePreviewUrl, setFilePreviewUrl] = useState<string | null>(null);
  const [uploadStepMessage, setUploadStepMessage] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [pollingProfileId, setPollingProfileId] = useState<string | null>(null);

  const personalProfiles = profiles.filter((p) => !p.isSampleModel);
  const sampleModels = profiles.filter((p) => p.isSampleModel);

  // Poll validation status automatically for validating profiles
  useEffect(() => {
    const validatingTarget =
      profiles.find((p) => p.id === pollingProfileId) ||
      profiles.find((p) => !p.isSampleModel && p.validationStatus === 'validating');
    if (!validatingTarget) return;

    const timer = window.setInterval(() => {
      void (async () => {
        try {
          const res = await profilesApi.getValidationStatus(validatingTarget.id);
          if (res.validation_status !== 'validating') {
            setPollingProfileId(null);
            await refreshProfileById(validatingTarget.id);
          }
        } catch {
          setPollingProfileId(null);
        }
      })();
    }, 1500);

    return () => window.clearInterval(timer);
  }, [pollingProfileId, profiles, refreshProfileById]);

  useEffect(() => {
    return () => {
      if (filePreviewUrl) URL.revokeObjectURL(filePreviewUrl);
    };
  }, [filePreviewUrl]);

  const toggleCategory = (cat: GarmentCategory) => {
    setPreferredCategories((prev) =>
      prev.includes(cat) ? prev.filter((c) => c !== cat) : [...prev, cat]
    );
  };

  const toggleStyle = (st: StyleType) => {
    setPreferredStyles((prev) =>
      prev.includes(st) ? prev.filter((s) => s !== st) : [...prev, st]
    );
  };

  const handleSavePrefs = async (e: React.FormEvent) => {
    e.preventDefault();
    setPrefsError(null);
    setSavingPrefs(true);
    try {
      await updateUserMe({
        display_name: displayName.trim(),
        preferences: {
          location: location.trim() || null,
          preferred_categories: preferredCategories,
          preferred_styles: preferredStyles,
        },
      });
      setSavedFeedback(true);
      setTimeout(() => setSavedFeedback(false), 2500);
    } catch (err) {
      setPrefsError(err instanceof Error ? err.message : 'Failed to update account details.');
    } finally {
      setSavingPrefs(false);
    }
  };

  const handleCreateProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreateError(null);
    if (newProfileName.trim().length < 2) {
      setCreateError('Profile name must contain at least 2 characters.');
      return;
    }
    if (!selfAttested || !consentIndia || !consentSingapore || !consentNoTraining) {
      setCreateError('Self-portrait attestation and all three privacy consents are required.');
      return;
    }

    setCreatingProfile(true);
    try {
      const created = await profilesApi.create({
        name: newProfileName.trim(),
        framing_type: newFramingType,
        is_self_portrait_attested: true,
        consents: [
          {
            consent_type: 'portrait_storage_india',
            policy_version: 'v1-2026-12',
            granted: true,
          },
          {
            consent_type: 'ephemeral_inference_singapore',
            policy_version: 'v1-2026-12',
            granted: true,
          },
          {
            consent_type: 'no_training_policy',
            policy_version: 'v1-2026-12',
            granted: true,
          },
        ],
      });
      await refreshProfiles();
      setSelectedPerson(created.id);
      setCreateOpen(false);
      setNewProfileName('');
      setSelfAttested(false);
      setConsentIndia(false);
      setConsentSingapore(false);
      setConsentNoTraining(false);
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : 'Could not create profile.');
    } finally {
      setCreatingProfile(false);
    }
  };

  const handleFileSelected = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    setUploadError(null);
    setUploadStepMessage(null);
    if (!file) return;

    if (!ALLOWED_PORTRAIT_TYPES.has(file.type)) {
      setUploadError('Unsupported format. Please select a JPEG, PNG, or WebP photograph.');
      setSelectedFile(null);
      return;
    }
    if (file.size < MIN_UPLOAD_BYTES || file.size > MAX_UPLOAD_BYTES) {
      setUploadError('Portrait size must be between 1 KB and 15 MB.');
      setSelectedFile(null);
      return;
    }

    if (filePreviewUrl) URL.revokeObjectURL(filePreviewUrl);
    setSelectedFile(file);
    setFilePreviewUrl(URL.createObjectURL(file));
  };

  const handleExecutePortraitUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!uploadTargetProfile || !selectedFile) return;

    setIsUploading(true);
    setUploadError(null);
    try {
      setUploadStepMessage('Computing SHA-256 & requesting 5-minute upload ticket...');
      const shaB64 = await computeFileSha256Base64(selectedFile);
      const mimeType = selectedFile.type as 'image/jpeg' | 'image/png' | 'image/webp';
      const ticket = await profilesApi.requestUploadUrl(uploadTargetProfile.id, {
        content_type: mimeType,
        byte_size: selectedFile.size,
        sha256_base64: shaB64,
      });

      setUploadStepMessage('Uploading portrait directly to private S3 storage...');
      await uploadFileToPresignedS3(ticket.upload_url, ticket.required_headers, selectedFile);

      setUploadStepMessage('Confirming upload & running sanitization/pose gate...');
      await profilesApi.confirmUpload(uploadTargetProfile.id, ticket.upload_id);

      setPollingProfileId(uploadTargetProfile.id);
      await refreshProfileById(uploadTargetProfile.id);
      setUploadTargetProfile(null);
      setSelectedFile(null);
      setUploadStepMessage(null);
    } catch (err) {
      if (err instanceof ApiError) {
        setUploadError(
          err.code === 'UPLOAD_TICKET_MISMATCH_OR_EXPIRED'
            ? 'Upload ticket expired or mismatch occurred. Please retry uploading.'
            : err.message
        );
      } else {
        setUploadError(err instanceof Error ? err.message : 'Portrait upload failed.');
      }
      setUploadStepMessage(null);
    } finally {
      setIsUploading(false);
    }
  };

  const handleRenameSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!renamingProfile || renameText.trim().length < 2) return;
    await profilesApi.rename(renamingProfile.id, renameText.trim());
    await refreshProfileById(renamingProfile.id);
    setRenamingProfile(null);
  };

  const handleConfirmDeleteProfile = async () => {
    if (!deletingProfile) return;
    setIsDeletingProfile(true);
    try {
      await deletePersonalProfile(deletingProfile.id);
      setDeletingProfile(null);
    } finally {
      setIsDeletingProfile(false);
    }
  };

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      {/* Account Summary Hero */}
      <div className="flex flex-col justify-between gap-4 rounded-2xl border border-neutral-200 bg-white p-6 sm:flex-row sm:items-center dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center gap-4">
          <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-violet-600 text-xl font-bold text-white shadow-sm">
            {userProfile.avatarInitials}
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-xl font-bold text-neutral-900 dark:text-neutral-100">
                {userProfile.displayName}
              </h2>
              <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300">
                Active Account
              </span>
            </div>
            <p className="mt-0.5 text-sm text-neutral-500 dark:text-neutral-400">
              {userProfile.email}
              {userProfile.location ? ` · ${userProfile.location}` : ''}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-6 border-t border-neutral-100 pt-4 sm:border-t-0 sm:pt-0 dark:border-neutral-800">
          <div>
            <span className="block text-xs text-neutral-400">Personal Profiles</span>
            <span className="text-lg font-bold text-neutral-900 dark:text-neutral-100">
              {userMe?.counts.profiles_count ?? personalProfiles.length}
            </span>
          </div>
          <div>
            <span className="block text-xs text-neutral-400">Wardrobe Items</span>
            <span className="text-lg font-bold text-neutral-900 dark:text-neutral-100">
              {userMe?.counts.wardrobe_count ?? wardrobeCount}
            </span>
          </div>
          <div>
            <span className="block text-xs text-neutral-400">Saved Outfits</span>
            <span className="text-lg font-bold text-neutral-900 dark:text-neutral-100">
              {userMe?.counts.saved_outfits_count ?? savedOutfitsCount}
            </span>
          </div>
        </div>
      </div>

      {/* Personal Try-On Profiles + Direct S3 Upload */}
      <section className="rounded-2xl border border-neutral-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex flex-col justify-between gap-3 border-b border-neutral-100 pb-4 sm:flex-row sm:items-center dark:border-neutral-800">
          <div>
            <h3 className="text-base font-semibold text-neutral-900 dark:text-neutral-100">
              Personal Try-On Profiles ({personalProfiles.length})
            </h3>
            <p className="mt-0.5 text-xs text-neutral-500 dark:text-neutral-400">
              Create private front-facing profiles with explicit consent, upload directly to encrypted S3 staging,
              and inspect validation readiness.
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              setCreateError(null);
              setCreateOpen(true);
            }}
            className="inline-flex items-center gap-1.5 rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-violet-700"
          >
            <Plus className="h-4 w-4" />
            Create Personal Profile
          </button>
        </div>

        {personalProfiles.length === 0 ? (
          <div className="mt-4 rounded-2xl border border-dashed border-neutral-300 bg-neutral-50/70 p-6 text-center dark:border-neutral-700 dark:bg-neutral-800/30">
            <p className="text-sm font-medium text-neutral-800 dark:text-neutral-200">
              No personal profiles created yet
            </p>
            <p className="mt-1 text-xs text-neutral-500 dark:text-neutral-400">
              Create a named profile and upload a front-facing standing portrait (JPEG, PNG, or WebP, 1 KB–15 MB).
            </p>
          </div>
        ) : (
          <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
            {personalProfiles.map((prof) => {
              const isActive = prof.id === selectedPersonId;
              return (
                <div
                  key={prof.id}
                  className={`flex flex-col rounded-2xl border p-4 transition ${
                    isActive
                      ? 'border-violet-600 bg-violet-50/30 dark:border-violet-500 dark:bg-violet-950/20'
                      : 'border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-900'
                  }`}
                >
                  <div className="flex items-start gap-3">
                    <div className="h-20 w-16 shrink-0 overflow-hidden rounded-xl border border-neutral-200 bg-neutral-100 dark:border-neutral-700 dark:bg-neutral-800">
                      <ImageWithFallback
                        src={prof.previewImage}
                        alt={prof.name}
                        onRefreshSrc={async () => {
                          const fresh = await refreshProfileById(prof.id);
                          return fresh?.previewImage || null;
                        }}
                        className="h-full w-full object-cover object-top"
                      />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-start justify-between gap-2">
                        <h4 className="truncate text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                          {prof.name}
                        </h4>
                        <span
                          className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${validationStatusBadge(
                            prof.validationStatus
                          )}`}
                        >
                          {prof.validationStatus === 'validating' && (
                            <Loader2 className="h-2.5 w-2.5 animate-spin" />
                          )}
                          {prof.validationStatus}
                        </span>
                      </div>
                      <p className="mt-0.5 text-[11px] capitalize text-neutral-500 dark:text-neutral-400">
                        {(prof.framingType || 'upper_body').replace('_', ' ')}
                      </p>

                      {(prof.rejectionCode || prof.rejectionMessage) && (
                        <p className="mt-1.5 flex items-start gap-1 text-[11px] text-rose-600 dark:text-rose-400">
                          <AlertCircle className="mt-0.5 h-3 w-3 shrink-0" />
                          <span>
                            {prof.rejectionMessage || prof.rejectionCode}
                          </span>
                        </p>
                      )}
                    </div>
                  </div>

                  <div className="mt-4 flex flex-wrap items-center gap-1.5 border-t border-neutral-100 pt-3 dark:border-neutral-800">
                    <button
                      type="button"
                      onClick={() => {
                        setUploadTargetProfile(prof);
                        setSelectedFile(null);
                        setFilePreviewUrl(null);
                        setUploadError(null);
                        setUploadStepMessage(null);
                      }}
                      className="inline-flex flex-1 items-center justify-center gap-1 rounded-lg bg-violet-600 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-violet-700"
                    >
                      <Upload className="h-3.5 w-3.5" />
                      Upload Photo
                    </button>
                    {prof.validationStatus === 'validating' && (
                      <button
                        type="button"
                        onClick={() => void refreshProfileById(prof.id)}
                        className="rounded-lg border border-neutral-200 p-1.5 text-neutral-600 hover:bg-neutral-50 dark:border-neutral-700 dark:text-neutral-300"
                        title="Refresh validation status"
                      >
                        <RefreshCw className="h-3.5 w-3.5" />
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => setSelectedPerson(prof.id)}
                      className={`rounded-lg border px-2.5 py-1.5 text-xs font-medium ${
                        isActive
                          ? 'border-violet-600 bg-violet-50 text-violet-700 dark:border-violet-500 dark:bg-violet-950/40 dark:text-violet-300'
                          : 'border-neutral-200 text-neutral-700 hover:bg-neutral-50 dark:border-neutral-700 dark:text-neutral-300'
                      }`}
                    >
                      {isActive ? 'Selected' : 'Select'}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setRenamingProfile(prof);
                        setRenameText(prof.name);
                      }}
                      className="rounded-lg border border-neutral-200 p-1.5 text-neutral-600 hover:bg-neutral-50 dark:border-neutral-700 dark:text-neutral-300"
                      title="Rename profile"
                      aria-label={`Rename ${prof.name}`}
                    >
                      <Edit3 className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setDeletingProfile(prof)}
                      className="rounded-lg border border-neutral-200 p-1.5 text-neutral-500 hover:border-rose-200 hover:bg-rose-50 hover:text-rose-600 dark:border-neutral-700 dark:hover:bg-rose-950/30"
                      title="Delete profile"
                      aria-label={`Delete ${prof.name}`}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Account Details & Style Preferences */}
        <form
          onSubmit={handleSavePrefs}
          className="space-y-5 rounded-2xl border border-neutral-200 bg-white p-6 lg:col-span-2 dark:border-neutral-800 dark:bg-neutral-900"
        >
          <div className="flex items-center justify-between border-b border-neutral-100 pb-4 dark:border-neutral-800">
            <div className="flex items-center gap-2">
              <User className="h-4.5 w-4.5 text-violet-600 dark:text-violet-400" />
              <h3 className="text-base font-semibold text-neutral-900 dark:text-neutral-100">
                Account Details &amp; Preferences
              </h3>
            </div>
            {savedFeedback && (
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300">
                <Check className="h-3.5 w-3.5" /> Saved to account
              </span>
            )}
          </div>

          {prefsError && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs text-rose-700">
              {prefsError}
            </div>
          )}

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1.5 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
                Display Name
              </label>
              <input
                type="text"
                required
                minLength={2}
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm text-neutral-900 focus:border-violet-500 focus:bg-white focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
              />
            </div>
            <div>
              <label className="mb-1.5 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
                Location
              </label>
              <input
                type="text"
                value={location}
                onChange={(e) => setLocation(e.target.value)}
                placeholder="Bengaluru, IN"
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm text-neutral-900 focus:border-violet-500 focus:bg-white focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
              />
            </div>
          </div>

          <div>
            <label className="mb-2 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
              Preferred Fashion Categories
            </label>
            <div className="space-y-2">
              {CATEGORY_OPTIONS.map((opt) => {
                const active = preferredCategories.includes(opt.id);
                return (
                  <label
                    key={opt.id}
                    className={`flex cursor-pointer items-center justify-between rounded-xl border px-3.5 py-2.5 text-sm transition ${
                      active
                        ? 'border-violet-500 bg-violet-50/60 text-violet-900 dark:border-violet-500 dark:bg-violet-950/30 dark:text-violet-200'
                        : 'border-neutral-200 text-neutral-700 hover:bg-neutral-50 dark:border-neutral-700 dark:text-neutral-300 dark:hover:bg-neutral-800'
                    }`}
                  >
                    <span>{opt.label}</span>
                    <input
                      type="checkbox"
                      checked={active}
                      onChange={() => toggleCategory(opt.id)}
                      className="h-4 w-4 accent-violet-600"
                    />
                  </label>
                );
              })}
            </div>
          </div>

          <div>
            <label className="mb-2 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
              Preferred Aesthetics
            </label>
            <div className="flex flex-wrap gap-2">
              {STYLE_OPTIONS.map((style) => {
                const active = preferredStyles.includes(style);
                return (
                  <button
                    key={style}
                    type="button"
                    onClick={() => toggleStyle(style)}
                    className={`rounded-full border px-3 py-1.5 text-xs font-medium transition ${
                      active
                        ? 'border-violet-600 bg-violet-600 text-white'
                        : 'border-neutral-200 bg-white text-neutral-600 hover:border-neutral-300 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300'
                    }`}
                  >
                    {style}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="flex justify-end pt-2">
            <button
              type="submit"
              disabled={savingPrefs}
              className="rounded-xl bg-violet-600 px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-violet-700 disabled:opacity-50"
            >
              {savingPrefs ? 'Saving...' : 'Save Account Preferences'}
            </button>
          </div>
        </form>

        {/* Built-In Studio Models (Read-only catalog reference) */}
        <div className="space-y-4">
          <div className="rounded-2xl border border-neutral-200 bg-white p-5 dark:border-neutral-800 dark:bg-neutral-900">
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-violet-600 dark:text-violet-400" />
              <h3 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                Built-In Studio Models
              </h3>
            </div>
            <p className="mt-1 text-xs text-neutral-500 dark:text-neutral-400">
              Read-only reference models. Sample models without validated server representations show{' '}
              <code>pending_upload</code> until server representations are provisioned.
            </p>
            <div className="mt-3">
              <PersonSelector
                people={sampleModels}
                selectedPersonId={selectedPersonId}
                onSelect={setSelectedPerson}
                variant="compact"
              />
            </div>
          </div>

          <div className="rounded-2xl border border-neutral-200 bg-white p-5 dark:border-neutral-800 dark:bg-neutral-900">
            <div className="flex items-center gap-2">
              <Shield className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
              <h3 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                Privacy &amp; Consent Guarantees
              </h3>
            </div>
            <p className="mt-1.5 text-xs leading-relaxed text-neutral-500 dark:text-neutral-400">
              Portraits upload directly to private S3 via 5-minute presigned PUT URLs, strip GPS/EXIF metadata,
              and are never used for AI model training. Deleting a profile revokes access immediately and purges
              storage within 72 hours.
            </p>
          </div>
        </div>
      </div>

      {/* Create Profile Modal */}
      <Modal
        open={createOpen}
        onClose={() => !creatingProfile && setCreateOpen(false)}
        title="Create Personal Try-On Profile"
        subtitle="Self-portrait attestation and itemized privacy consents are required."
        maxWidthClass="max-w-lg"
      >
        <form onSubmit={handleCreateProfile} className="space-y-4">
          <div>
            <label
              htmlFor="new-profile-name"
              className="mb-1.5 block text-xs font-semibold text-neutral-700 dark:text-neutral-300"
            >
              Profile Name
            </label>
            <input
              id="new-profile-name"
              type="text"
              required
              minLength={2}
              maxLength={80}
              value={newProfileName}
              onChange={(e) => setNewProfileName(e.target.value)}
              placeholder="Standing Casual Framing"
              className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm text-neutral-900 focus:border-violet-500 focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
            />
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
              Framing Type
            </label>
            <div className="grid grid-cols-2 gap-2">
              {(['upper_body', 'full_body'] as const).map((framing) => (
                <button
                  key={framing}
                  type="button"
                  onClick={() => setNewFramingType(framing)}
                  className={`rounded-xl border px-3 py-2 text-xs font-semibold capitalize transition ${
                    newFramingType === framing
                      ? 'border-violet-600 bg-violet-50 text-violet-700 dark:border-violet-500 dark:bg-violet-950/40 dark:text-violet-300'
                      : 'border-neutral-200 text-neutral-600 dark:border-neutral-700 dark:text-neutral-300'
                  }`}
                >
                  {framing.replace('_', ' ')}
                </button>
              ))}
            </div>
          </div>

          <div className="space-y-2 rounded-xl border border-neutral-200 bg-neutral-50/70 p-3.5 text-xs text-neutral-700 dark:border-neutral-800 dark:bg-neutral-800/40 dark:text-neutral-300">
            <label className="flex cursor-pointer items-start gap-2">
              <input
                type="checkbox"
                checked={selfAttested}
                onChange={(e) => setSelfAttested(e.target.checked)}
                className="mt-0.5 h-4 w-4 accent-violet-600"
              />
              <span>
                <strong>Self-Portrait Attestation:</strong> I confirm this photograph is of myself and I am 18+.
              </span>
            </label>
            <label className="flex cursor-pointer items-start gap-2">
              <input
                type="checkbox"
                checked={consentIndia}
                onChange={(e) => setConsentIndia(e.target.checked)}
                className="mt-0.5 h-4 w-4 accent-violet-600"
              />
              <span>
                <strong>Portrait Storage (India):</strong> Store private portrait &amp; representation in Mumbai region.
              </span>
            </label>
            <label className="flex cursor-pointer items-start gap-2">
              <input
                type="checkbox"
                checked={consentSingapore}
                onChange={(e) => setConsentSingapore(e.target.checked)}
                className="mt-0.5 h-4 w-4 accent-violet-600"
              />
              <span>
                <strong>Ephemeral Inference Processing:</strong> Allow ephemeral cross-border try-on inference when enabled.
              </span>
            </label>
            <label className="flex cursor-pointer items-start gap-2">
              <input
                type="checkbox"
                checked={consentNoTraining}
                onChange={(e) => setConsentNoTraining(e.target.checked)}
                className="mt-0.5 h-4 w-4 accent-violet-600"
              />
              <span>
                <strong>No Model Training Policy:</strong> Acknowledge personal photos are never used to train AI models.
              </span>
            </label>
          </div>

          {createError && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {createError}
            </div>
          )}

          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setCreateOpen(false)}
              className="rounded-xl border border-neutral-200 px-4 py-2 text-xs font-semibold text-neutral-700 dark:border-neutral-700 dark:text-neutral-300"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={creatingProfile}
              className="rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-700 disabled:opacity-50"
            >
              {creatingProfile ? 'Creating...' : 'Create Profile'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Portrait Upload Modal */}
      <Modal
        open={Boolean(uploadTargetProfile)}
        onClose={() => !isUploading && setUploadTargetProfile(null)}
        title={`Upload Portrait — ${uploadTargetProfile?.name || ''}`}
        subtitle="Direct encrypted upload to private S3 staging (JPEG, PNG, or WebP · 1 KB–15 MB)."
        maxWidthClass="max-w-md"
      >
        <form onSubmit={handleExecutePortraitUpload} className="space-y-4">
          <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-neutral-300 bg-neutral-50 p-6 text-center hover:border-violet-400 dark:border-neutral-700 dark:bg-neutral-800/40">
            {filePreviewUrl ? (
              <img
                src={filePreviewUrl}
                alt="Portrait preview"
                className="max-h-48 rounded-xl object-contain"
              />
            ) : (
              <Upload className="h-7 w-7 text-neutral-400" />
            )}
            <span className="text-xs font-semibold text-neutral-700 dark:text-neutral-200">
              {selectedFile ? selectedFile.name : 'Click to select front-facing portrait'}
            </span>
            <input
              type="file"
              accept="image/jpeg,image/png,image/webp"
              onChange={handleFileSelected}
              className="hidden"
            />
          </label>

          {uploadStepMessage && (
            <div className="flex items-center gap-2 rounded-xl border border-violet-200 bg-violet-50 px-3 py-2 text-xs text-violet-800">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              {uploadStepMessage}
            </div>
          )}

          {uploadError && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {uploadError}
            </div>
          )}

          <div className="flex justify-end gap-2">
            <button
              type="button"
              disabled={isUploading}
              onClick={() => setUploadTargetProfile(null)}
              className="rounded-xl border border-neutral-200 px-4 py-2 text-xs font-semibold text-neutral-700 dark:border-neutral-700 dark:text-neutral-300"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isUploading || !selectedFile}
              className="inline-flex items-center gap-1.5 rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-700 disabled:opacity-50"
            >
              <CheckCircle2 className="h-3.5 w-3.5" />
              {isUploading ? 'Uploading...' : 'Upload & Validate'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Rename Modal */}
      <Modal
        open={Boolean(renamingProfile)}
        onClose={() => setRenamingProfile(null)}
        title="Rename Personal Profile"
        maxWidthClass="max-w-sm"
      >
        <form onSubmit={handleRenameSubmit} className="space-y-4">
          <input
            type="text"
            value={renameText}
            onChange={(e) => setRenameText(e.target.value)}
            required
            minLength={2}
            maxLength={80}
            className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm text-neutral-900 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setRenamingProfile(null)}
              className="rounded-xl border border-neutral-200 px-3.5 py-2 text-xs font-semibold text-neutral-700 dark:border-neutral-700 dark:text-neutral-300"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-700"
            >
              Save Name
            </button>
          </div>
        </form>
      </Modal>

      {/* Delete Profile Confirmation Modal */}
      <Modal
        open={Boolean(deletingProfile)}
        onClose={() => !isDeletingProfile && setDeletingProfile(null)}
        title="Delete Personal Profile"
        subtitle="Immediate access revocation + 72h permanent S3/DB purge."
        maxWidthClass="max-w-sm"
      >
        <div className="space-y-4">
          <p className="text-xs leading-relaxed text-neutral-600 dark:text-neutral-300">
            Are you sure you want to delete <strong>{deletingProfile?.name}</strong>? Its portrait and
            processed representations will become inaccessible immediately and purge permanently within 72 hours.
          </p>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              disabled={isDeletingProfile}
              onClick={() => setDeletingProfile(null)}
              className="rounded-xl border border-neutral-200 px-3.5 py-2 text-xs font-semibold text-neutral-700 dark:border-neutral-700 dark:text-neutral-300"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={isDeletingProfile}
              onClick={() => void handleConfirmDeleteProfile()}
              className="rounded-xl bg-rose-600 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
            >
              {isDeletingProfile ? 'Deleting...' : 'Delete Profile'}
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
