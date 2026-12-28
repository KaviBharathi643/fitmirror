import React, { useState } from 'react';
import { Check, Shield, Sparkles, User } from 'lucide-react';
import { useAppStore } from '@/store/useAppStore';
import { GarmentCategory, StyleType } from '@/types';
import { SAMPLE_PEOPLE } from '@/data/samplePeople';
import { PersonSelector } from '@/components/person/PersonSelector';
import { PrototypeBadge } from '@/components/common/PrototypeBadge';

const CATEGORY_OPTIONS: Array<{ id: GarmentCategory; label: string }> = [
  { id: 'upper_body', label: 'Upper Body (Shirts, Tees, Polos)' },
  { id: 'lower_body', label: 'Lower Body (Trousers, Jeans, Chinos)' },
  { id: 'outerwear', label: 'Outerwear (Blazers & Jackets)' },
];

const STYLE_OPTIONS: StyleType[] = [
  'Formal',
  'Smart Casual',
  'Casual',
  'Minimalist',
  'Streetwear',
  'Business',
];

export function ProfilePage() {
  const userProfile = useAppStore((s) => s.userProfile);
  const updateProfile = useAppStore((s) => s.updateProfile);
  const selectedPersonId = useAppStore((s) => s.selectedPersonId);
  const setSelectedPerson = useAppStore((s) => s.setSelectedPerson);
  const savedOutfitsCount = useAppStore((s) => s.savedOutfits.length);
  const wardrobeCount = useAppStore((s) => s.wardrobeIds.length);

  const [displayName, setDisplayName] = useState(userProfile.displayName);
  const [email, setEmail] = useState(userProfile.email);
  const [role, setRole] = useState(userProfile.role);
  const [location, setLocation] = useState(userProfile.location);
  const [preferredCategories, setPreferredCategories] = useState<GarmentCategory[]>(
    userProfile.preferredCategories
  );
  const [preferredStyles, setPreferredStyles] = useState<StyleType[]>(userProfile.preferredStyles);
  const [savedFeedback, setSavedFeedback] = useState(false);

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

  const handleSave = (e: React.FormEvent) => {
    e.preventDefault();
    const initials = displayName
      .trim()
      .split(/\s+/)
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase() || '')
      .join('');

    updateProfile({
      displayName: displayName.trim() || 'Alex Mercer',
      email: email.trim() || 'alex.mercer@fitmirror.demo',
      role: role.trim() || 'Fashion Enthusiast',
      location: location.trim() || 'San Francisco, CA',
      preferredCategories,
      preferredStyles,
      avatarInitials: initials || 'AM',
    });
    setSavedFeedback(true);
    setTimeout(() => setSavedFeedback(false), 2500);
  };

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      {/* Profile Hero */}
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
              <span className="rounded-full bg-violet-50 px-2.5 py-0.5 text-xs font-medium text-violet-700 dark:bg-violet-950/50 dark:text-violet-300">
                Phase 1 Prototype Account
              </span>
            </div>
            <p className="mt-0.5 text-sm text-neutral-500 dark:text-neutral-400">
              {userProfile.email} · {userProfile.location}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-6 border-t border-neutral-100 pt-4 sm:border-t-0 sm:pt-0 dark:border-neutral-800">
          <div>
            <span className="block text-xs text-neutral-400">Wardrobe Items</span>
            <span className="text-lg font-bold text-neutral-900 dark:text-neutral-100">
              {wardrobeCount}
            </span>
          </div>
          <div>
            <span className="block text-xs text-neutral-400">Saved Outfits</span>
            <span className="text-lg font-bold text-neutral-900 dark:text-neutral-100">
              {savedOutfitsCount}
            </span>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Account Form */}
        <form
          onSubmit={handleSave}
          className="space-y-5 rounded-2xl border border-neutral-200 bg-white p-6 lg:col-span-2 dark:border-neutral-800 dark:bg-neutral-900"
        >
          <div className="flex items-center justify-between border-b border-neutral-100 pb-4 dark:border-neutral-800">
            <div className="flex items-center gap-2">
              <User className="h-4.5 w-4.5 text-violet-600 dark:text-violet-400" />
              <h3 className="text-base font-semibold text-neutral-900 dark:text-neutral-100">
                Personal Details &amp; Style Preferences
              </h3>
            </div>
            {savedFeedback && (
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300">
                <Check className="h-3.5 w-3.5" /> Saved locally
              </span>
            )}
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1.5 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
                Display Name
              </label>
              <input
                type="text"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm text-neutral-900 focus:border-violet-500 focus:bg-white focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
              />
            </div>
            <div>
              <label className="mb-1.5 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
                Email Address
              </label>
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm text-neutral-900 focus:border-violet-500 focus:bg-white focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
              />
            </div>
            <div>
              <label className="mb-1.5 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
                Profile Role
              </label>
              <input
                type="text"
                value={role}
                onChange={(e) => setRole(e.target.value)}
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
              className="rounded-xl bg-violet-600 px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-violet-700"
            >
              Save Profile Changes
            </button>
          </div>
        </form>

        {/* Side Account & Model Status */}
        <div className="space-y-6">
          <div className="rounded-2xl border border-neutral-200 bg-white p-5 dark:border-neutral-800 dark:bg-neutral-900">
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-violet-600 dark:text-violet-400" />
              <h3 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                Active Studio Model
              </h3>
            </div>
            <p className="mt-1 text-xs text-neutral-500 dark:text-neutral-400">
              Choose your default built-in sample model for try-on sessions.
            </p>
            <div className="mt-3">
              <PersonSelector
                people={SAMPLE_PEOPLE}
                selectedPersonId={selectedPersonId}
                onSelect={setSelectedPerson}
                variant="compact"
              />
            </div>
          </div>

          <div className="rounded-2xl border border-neutral-200 bg-white p-5 dark:border-neutral-800 dark:bg-neutral-900">
            <div className="flex items-center gap-2">
              <Shield className="h-4 w-4 text-violet-600 dark:text-violet-400" />
              <h3 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                Personal Photo Upload (Phase 2)
              </h3>
            </div>
            <p className="mt-1.5 text-xs leading-relaxed text-neutral-500 dark:text-neutral-400">
              Uploading your own full-body photograph and body-mesh calibration will be unlocked once the secure backend and virtual try-on pipeline are integrated.
            </p>
            <div className="mt-3 flex flex-wrap gap-1.5">
              <PrototypeBadge type="person_processing" />
              <PrototypeBadge type="tryon_model" />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
