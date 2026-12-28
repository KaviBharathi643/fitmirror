import { useState } from 'react';
import {
  AlertTriangle,
  Check,
  Eye,
  LogOut,
  Moon,
  Shield,
  ShieldOff,
  Sun,
  Trash2,
} from 'lucide-react';
import { useAppStore } from '@/store/useAppStore';
import { Modal } from '@/components/common/Modal';
import { PrototypeBadge } from '@/components/common/PrototypeBadge';

export function SettingsPage() {
  const settings = useAppStore((s) => s.settings);
  const userMe = useAppStore((s) => s.userMe);
  const updateSettings = useAppStore((s) => s.updateSettings);
  const logout = useAppStore((s) => s.logout);
  const deleteAccount = useAppStore((s) => s.deleteAccount);

  const [saveMessage, setSaveMessage] = useState<string | null>(null);
  const [deleteModalOpen, setDeleteModalOpen] = useState(false);
  const [confirmWord, setConfirmWord] = useState('');
  const [ackDeletion, setAckDeletion] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleUpdate = async (partial: Parameters<typeof updateSettings>[0], label: string) => {
    setErrorMsg(null);
    try {
      await updateSettings(partial);
      setSaveMessage(label);
      setTimeout(() => setSaveMessage(null), 2500);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to update settings.');
    }
  };

  const handleConfirmAccountDeletion = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!ackDeletion || confirmWord.trim().toUpperCase() !== 'DELETE') return;
    setIsDeleting(true);
    setErrorMsg(null);
    try {
      await deleteAccount();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to initiate account deletion.');
      setIsDeleting(false);
    }
  };

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      {saveMessage && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200">
          <Check className="h-4 w-4" /> {saveMessage}
        </div>
      )}

      {errorMsg && (
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300"
        >
          {errorMsg}
        </div>
      )}

      {/* Appearance */}
      <section className="rounded-2xl border border-neutral-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center gap-2 border-b border-neutral-100 pb-4 dark:border-neutral-800">
          <Sun className="h-4.5 w-4.5 text-violet-600 dark:text-violet-400" />
          <div>
            <h2 className="text-base font-semibold text-neutral-900 dark:text-neutral-100">
              Appearance &amp; Theme
            </h2>
            <p className="text-xs text-neutral-500 dark:text-neutral-400">
              Saved across sessions to your FitMirror user preferences.
            </p>
          </div>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
          <button
            type="button"
            onClick={() => void handleUpdate({ theme: 'light' }, 'Light theme saved')}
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
            onClick={() => void handleUpdate({ theme: 'dark' }, 'Dark theme saved')}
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

      {/* Privacy & AI Transparency Controls */}
      <section className="rounded-2xl border border-neutral-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-neutral-100 pb-4 dark:border-neutral-800">
          <div className="flex items-center gap-2">
            <Shield className="h-4.5 w-4.5 text-violet-600 dark:text-violet-400" />
            <div>
              <h2 className="text-base font-semibold text-neutral-900 dark:text-neutral-100">
                Privacy, Storage &amp; AI Disclosure
              </h2>
              <p className="text-xs text-neutral-500 dark:text-neutral-400">
                All personal portraits and generated try-on outputs remain strictly private.
              </p>
            </div>
          </div>
          <PrototypeBadge type="person_processing" />
        </div>

        <div className="mt-4 space-y-4">
          <div className="rounded-xl border border-violet-200 bg-violet-50/40 p-4 dark:border-violet-800/60 dark:bg-violet-950/20">
            <p className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
              Active Privacy Mode: Private Signed S3 URLs
            </p>
            <p className="mt-1 text-xs leading-relaxed text-neutral-600 dark:text-neutral-300">
              Original portraits strip EXIF/GPS metadata during sanitization, unsaved generated previews expire
              after 7 days, and personal images are never used for AI model training.
            </p>
          </div>

          <div className="flex items-center justify-between gap-4 border-t border-neutral-100 pt-4 dark:border-neutral-800">
            <div className="flex items-start gap-2.5">
              <Eye className="mt-0.5 h-4 w-4 text-neutral-400" />
              <div>
                <p className="text-sm font-medium text-neutral-900 dark:text-neutral-100">
                  Show AI Transparency Badges
                </p>
                <p className="text-xs text-neutral-500 dark:text-neutral-400">
                  Displays &ldquo;AI-Generated Preview&rdquo; and V1 scope labels across try-on and outfit views.
                </p>
              </div>
            </div>
            <input
              type="checkbox"
              aria-label="Show AI Transparency Badges"
              checked={settings.showPrototypeStatusLabels}
              onChange={(e) =>
                void handleUpdate(
                  { showPrototypeStatusLabels: e.target.checked },
                  'Badge visibility preference updated'
                )
              }
              className="h-4 w-4 accent-violet-600"
            />
          </div>
        </div>
      </section>

      {/* Session Security */}
      <section className="rounded-2xl border border-neutral-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
          <div>
            <h2 className="text-base font-semibold text-neutral-900 dark:text-neutral-100">
              Active Session Security
            </h2>
            <p className="mt-0.5 text-xs text-neutral-500 dark:text-neutral-400">
              Signed in as <strong>{userMe?.email || 'Authenticated User'}</strong>. Single-use rotating refresh
              tokens protect this session.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => void logout(false)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-neutral-200 px-3.5 py-2 text-xs font-semibold text-neutral-700 hover:bg-neutral-50 dark:border-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-800"
            >
              <LogOut className="h-3.5 w-3.5" />
              Sign Out
            </button>
            <button
              type="button"
              onClick={() => void logout(true)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2 text-xs font-semibold text-amber-800 hover:bg-amber-100 dark:border-amber-800/60 dark:bg-amber-950/30 dark:text-amber-300"
            >
              <ShieldOff className="h-3.5 w-3.5" />
              Sign Out All Sessions
            </button>
          </div>
        </div>
      </section>

      {/* Danger Zone: T=0 Account Deletion */}
      <section className="flex flex-col justify-between gap-4 rounded-2xl border border-rose-200 bg-rose-50/40 p-6 sm:flex-row sm:items-center dark:border-rose-900/70 dark:bg-rose-950/20">
        <div>
          <div className="flex items-center gap-2 text-rose-700 dark:text-rose-400">
            <AlertTriangle className="h-4 w-4" />
            <h3 className="text-sm font-bold">Permanent Account Deletion</h3>
          </div>
          <p className="mt-1 text-xs leading-relaxed text-neutral-600 dark:text-neutral-300">
            Immediately revokes login access (`T=0`) and queues permanent deletion of all personal profiles,
            portraits, custom garments, previews, and saved outfits within 72 hours.
          </p>
        </div>
        <button
          type="button"
          onClick={() => {
            setConfirmWord('');
            setAckDeletion(false);
            setDeleteModalOpen(true);
          }}
          className="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl bg-rose-600 px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-rose-700"
        >
          <Trash2 className="h-3.5 w-3.5" />
          Delete Account
        </button>
      </section>

      <Modal
        open={deleteModalOpen}
        onClose={() => !isDeleting && setDeleteModalOpen(false)}
        title="Delete FitMirror Account Permanently"
        subtitle="This action cannot be undone once confirmed."
        maxWidthClass="max-w-md"
      >
        <form onSubmit={handleConfirmAccountDeletion} className="space-y-4">
          <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs leading-relaxed text-rose-900 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">
            <p className="font-semibold">Consequences of account deletion:</p>
            <ul className="mt-1.5 list-disc space-y-1 pl-4">
              <li>All active sessions and JWT/refresh tokens are revoked immediately.</li>
              <li>Personal profiles, portraits, representations, custom garments, and saved outfits are purged from primary storage and PostgreSQL within 72 hours.</li>
              <li>Immutable encrypted backups expire automatically on their rolling schedule.</li>
            </ul>
          </div>

          <label className="flex cursor-pointer items-start gap-2 text-xs text-neutral-700 dark:text-neutral-300">
            <input
              type="checkbox"
              checked={ackDeletion}
              onChange={(e) => setAckDeletion(e.target.checked)}
              className="mt-0.5 h-4 w-4 accent-rose-600"
            />
            <span>I understand my account and private visual assets will be permanently deleted.</span>
          </label>

          <div>
            <label
              htmlFor="delete-account-confirm"
              className="mb-1.5 block text-xs font-semibold text-neutral-700 dark:text-neutral-300"
            >
              Type <code>DELETE</code> to confirm
            </label>
            <input
              id="delete-account-confirm"
              type="text"
              value={confirmWord}
              onChange={(e) => setConfirmWord(e.target.value)}
              placeholder="DELETE"
              className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm text-neutral-900 focus:border-rose-500 focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
            />
          </div>

          <div className="flex justify-end gap-2">
            <button
              type="button"
              disabled={isDeleting}
              onClick={() => setDeleteModalOpen(false)}
              className="rounded-xl border border-neutral-200 px-4 py-2 text-xs font-semibold text-neutral-700 dark:border-neutral-700 dark:text-neutral-300"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isDeleting || !ackDeletion || confirmWord.trim().toUpperCase() !== 'DELETE'}
              className="rounded-xl bg-rose-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-rose-700 disabled:opacity-50"
            >
              {isDeleting ? 'Deleting...' : 'Confirm Permanent Deletion'}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
