import { useState } from 'react';
import { Check, Eye, Moon, RotateCcw, Shield, Sliders, Sun } from 'lucide-react';
import { useAppStore } from '@/store/useAppStore';
import { ImagePrivacyMode } from '@/types';
import { PrototypeBadge } from '@/components/common/PrototypeBadge';

const PRIVACY_OPTIONS: Array<{
  id: ImagePrivacyMode;
  title: string;
  description: string;
}> = [
  {
    id: 'local_only',
    title: 'Browser Local-Only Storage (Active in Phase 1)',
    description:
      'All preferences, imported previews, and saved outfits remain strictly inside your browser LocalStorage.',
  },
  {
    id: 'session_ephemeral',
    title: 'Ephemeral Session Mode (Phase 2 Ready)',
    description:
      'Future server-side person photographs will auto-expire immediately after try-on session close.',
  },
  {
    id: 'blur_metadata',
    title: 'Strip EXIF & Face Metadata (Phase 2 Ready)',
    description:
      'Automatically strips location and camera metadata before sending images to future AI inference APIs.',
  },
];

export function SettingsPage() {
  const settings = useAppStore((s) => s.settings);
  const updateSettings = useAppStore((s) => s.updateSettings);
  const resetPrototypeData = useAppStore((s) => s.resetPrototypeData);
  const [resetDone, setResetDone] = useState(false);

  const handleResetAll = () => {
    resetPrototypeData();
    setResetDone(true);
    setTimeout(() => setResetDone(false), 3000);
  };

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      {/* Appearance */}
      <section className="rounded-2xl border border-neutral-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center gap-2 border-b border-neutral-100 pb-4 dark:border-neutral-800">
          <Sun className="h-4.5 w-4.5 text-violet-600 dark:text-violet-400" />
          <div>
            <h2 className="text-base font-semibold text-neutral-900 dark:text-neutral-100">
              Appearance &amp; Theme
            </h2>
            <p className="text-xs text-neutral-500 dark:text-neutral-400">
              Light editorial theme is enabled by default for true-to-life color evaluation.
            </p>
          </div>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
          <button
            type="button"
            onClick={() => updateSettings({ theme: 'light' })}
            className={`flex items-center justify-between rounded-xl border p-4 text-left transition ${
              settings.theme === 'light'
                ? 'border-violet-600 bg-violet-50/50 ring-1 ring-violet-500/30 dark:border-violet-500 dark:bg-violet-950/30'
                : 'border-neutral-200 hover:bg-neutral-50 dark:border-neutral-800 dark:hover:bg-neutral-800'
            }`}
          >
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-neutral-100 text-neutral-700">
                <Sun className="h-5 w-5" />
              </div>
              <div>
                <p className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                  Light Studio Theme
                </p>
                <p className="text-xs text-neutral-500 dark:text-neutral-400">
                  Clean white &amp; neutral surfaces
                </p>
              </div>
            </div>
            {settings.theme === 'light' && <Check className="h-4 w-4 text-violet-600" />}
          </button>

          <button
            type="button"
            onClick={() => updateSettings({ theme: 'dark' })}
            className={`flex items-center justify-between rounded-xl border p-4 text-left transition ${
              settings.theme === 'dark'
                ? 'border-violet-600 bg-violet-50/50 ring-1 ring-violet-500/30 dark:border-violet-500 dark:bg-violet-950/30'
                : 'border-neutral-200 hover:bg-neutral-50 dark:border-neutral-800 dark:hover:bg-neutral-800'
            }`}
          >
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-neutral-800 text-neutral-200">
                <Moon className="h-5 w-5" />
              </div>
              <div>
                <p className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                  Dark Atelier Theme
                </p>
                <p className="text-xs text-neutral-500 dark:text-neutral-400">
                  Low-glare charcoal workspace
                </p>
              </div>
            </div>
            {settings.theme === 'dark' && <Check className="h-4 w-4 text-violet-500" />}
          </button>
        </div>
      </section>

      {/* Image Privacy Preferences */}
      <section className="rounded-2xl border border-neutral-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-neutral-100 pb-4 dark:border-neutral-800">
          <div className="flex items-center gap-2">
            <Shield className="h-4.5 w-4.5 text-violet-600 dark:text-violet-400" />
            <div>
              <h2 className="text-base font-semibold text-neutral-900 dark:text-neutral-100">
                Image Privacy Preferences
              </h2>
              <p className="text-xs text-neutral-500 dark:text-neutral-400">
                Configure how uploaded person and garment images are handled.
              </p>
            </div>
          </div>
          <PrototypeBadge type="person_processing" />
        </div>

        <div className="mt-4 space-y-2.5">
          {PRIVACY_OPTIONS.map((opt) => {
            const active = settings.imagePrivacy === opt.id;
            return (
              <label
                key={opt.id}
                className={`flex cursor-pointer items-start gap-3 rounded-xl border p-3.5 transition ${
                  active
                    ? 'border-violet-600 bg-violet-50/40 dark:border-violet-500 dark:bg-violet-950/20'
                    : 'border-neutral-200 hover:bg-neutral-50 dark:border-neutral-800 dark:hover:bg-neutral-800/50'
                }`}
              >
                <input
                  type="radio"
                  name="imagePrivacy"
                  checked={active}
                  onChange={() => updateSettings({ imagePrivacy: opt.id })}
                  className="mt-1 h-4 w-4 accent-violet-600"
                />
                <div>
                  <p className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                    {opt.title}
                  </p>
                  <p className="mt-0.5 text-xs text-neutral-500 dark:text-neutral-400">
                    {opt.description}
                  </p>
                </div>
              </label>
            );
          })}
        </div>
      </section>

      {/* Prototype Simulation Controls */}
      <section className="rounded-2xl border border-neutral-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center gap-2 border-b border-neutral-100 pb-4 dark:border-neutral-800">
          <Sliders className="h-4.5 w-4.5 text-violet-600 dark:text-violet-400" />
          <div>
            <h2 className="text-base font-semibold text-neutral-900 dark:text-neutral-100">
              Prototype Simulation Controls
            </h2>
            <p className="text-xs text-neutral-500 dark:text-neutral-400">
              Tune simulated rendering feedback and visibility of Phase 1 status labels.
            </p>
          </div>
        </div>

        <div className="mt-4 space-y-4">
          <div className="flex items-center justify-between gap-4">
            <div className="flex items-start gap-2.5">
              <Eye className="mt-0.5 h-4 w-4 text-neutral-400" />
              <div>
                <p className="text-sm font-medium text-neutral-900 dark:text-neutral-100">
                  Show Prototype AI Status Badges
                </p>
                <p className="text-xs text-neutral-500 dark:text-neutral-400">
                  Displays transparency indicators such as &ldquo;AI Preview: Simulated&rdquo; and &ldquo;Virtual Try-On Model: Not Integrated&rdquo;.
                </p>
              </div>
            </div>
            <input
              type="checkbox"
              checked={settings.showPrototypeStatusLabels}
              onChange={(e) => updateSettings({ showPrototypeStatusLabels: e.target.checked })}
              className="h-4 w-4 accent-violet-600"
            />
          </div>

          <div className="flex items-center justify-between gap-4 border-t border-neutral-100 pt-4 dark:border-neutral-800">
            <div>
              <p className="text-sm font-medium text-neutral-900 dark:text-neutral-100">
                Simulated Outfit Switch Latency
              </p>
              <p className="text-xs text-neutral-500 dark:text-neutral-400">
                Short loading transition when switching garments ({settings.simulatedLatencyMs} ms).
              </p>
            </div>
            <select
              value={settings.simulatedLatencyMs}
              onChange={(e) => updateSettings({ simulatedLatencyMs: Number(e.target.value) })}
              className="rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-1.5 text-xs font-medium text-neutral-800 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200"
            >
              <option value={150}>150 ms (Fast)</option>
              <option value={450}>450 ms (Realistic)</option>
              <option value={900}>900 ms (Slow Network)</option>
            </select>
          </div>
        </div>
      </section>

      {/* LocalStorage Reset */}
      <section className="flex flex-col justify-between gap-4 rounded-2xl border border-neutral-200 bg-white p-6 sm:flex-row sm:items-center dark:border-neutral-800 dark:bg-neutral-900">
        <div>
          <h3 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
            Reset Prototype Data
          </h3>
          <p className="mt-0.5 text-xs text-neutral-500 dark:text-neutral-400">
            Restores default sample outfits, wardrobe items, profile, and settings in LocalStorage.
          </p>
        </div>
        <button
          type="button"
          onClick={handleResetAll}
          className="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2 text-xs font-semibold text-rose-700 transition hover:bg-rose-100 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300"
        >
          <RotateCcw className="h-3.5 w-3.5" />
          {resetDone ? 'Prototype Data Reset!' : 'Reset LocalStorage'}
        </button>
      </section>
    </div>
  );
}
