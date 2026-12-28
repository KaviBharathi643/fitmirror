import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Columns3, Layers, Sparkles } from 'lucide-react';
import { Garment, SavedOutfit } from '@/types';
import { useAppStore } from '@/store/useAppStore';
import { OutfitCard } from '@/components/outfits/OutfitCard';
import { EmptyState } from '@/components/common/EmptyState';
import { Modal } from '@/components/common/Modal';

export function SavedOutfitsPage() {
  const navigate = useNavigate();
  const savedOutfits = useAppStore((s) => s.savedOutfits);
  const profiles = useAppStore((s) => s.profiles);
  const allGarments = useAppStore((s) => s.allGarments);
  const compareOutfitIds = useAppStore((s) => s.compareOutfitIds);
  const loadOutfitIntoTryOn = useAppStore((s) => s.loadOutfitIntoTryOn);
  const renameSavedOutfit = useAppStore((s) => s.renameSavedOutfit);
  const deleteSavedOutfit = useAppStore((s) => s.deleteSavedOutfit);
  const refreshOutfitById = useAppStore((s) => s.refreshOutfitById);
  const addToCompare = useAppStore((s) => s.addToCompare);
  const removeFromCompare = useAppStore((s) => s.removeFromCompare);

  const [renamingOutfit, setRenamingOutfit] = useState<SavedOutfit | null>(null);
  const [newName, setNewName] = useState('');
  const [newNotes, setNewNotes] = useState('');
  const [savingRename, setSavingRename] = useState(false);

  const [deletingOutfit, setDeletingOutfit] = useState<SavedOutfit | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  const getGarmentsForOutfit = (outfit: SavedOutfit): Garment[] => {
    const ids = [outfit.garmentIds.upperId, outfit.garmentIds.lowerId, outfit.garmentIds.outerId].filter(
      Boolean
    ) as string[];
    const live = ids.map((id) => allGarments.find((g) => g.id === id)).filter(Boolean) as Garment[];
    if (live.length > 0) return live;

    // Fallback to persisted outfit_items snapshot if garment was later deleted
    return (outfit.garmentSlots || []).map((slot, idx) => {
      const snap = slot.snapshot || {};
      return {
        id: slot.garment_id || `snap-${idx}`,
        name: String(snap.name || 'Saved Garment'),
        category: (snap.category as Garment['category']) || 'upper_body',
        subcategory: String(snap.subcategory || 'Top'),
        image: '',
        color: String(snap.color || 'Neutral'),
        colorHex: String(snap.color_hex || '#64748B'),
        pattern: String(snap.pattern || 'Solid'),
        sleeveType: String(snap.sleeve_type || 'Full Sleeve'),
        styleType: String(snap.style_type || 'Smart Casual'),
        price: snap.price_inr ? Number.parseFloat(String(snap.price_inr)) || 0 : 0,
        brand: String(snap.brand || 'FitMirror'),
        material: 'Fabric',
        fit: String(snap.fit_type || 'Regular'),
        description: '',
      };
    });
  };

  const handleReopen = (outfit: SavedOutfit) => {
    loadOutfitIntoTryOn(outfit);
    navigate('/try-on');
  };

  const handleToggleCompare = (outfitId: string) => {
    if (compareOutfitIds.includes(outfitId)) {
      removeFromCompare(outfitId);
    } else {
      addToCompare(outfitId);
    }
  };

  const openRenameModal = (outfit: SavedOutfit) => {
    setRenamingOutfit(outfit);
    setNewName(outfit.name);
    setNewNotes(outfit.notes || '');
  };

  const handleSaveRename = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!renamingOutfit || !newName.trim()) return;
    setSavingRename(true);
    try {
      await renameSavedOutfit(renamingOutfit.id, newName.trim(), newNotes.trim() || null);
      setRenamingOutfit(null);
    } finally {
      setSavingRename(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deletingOutfit) return;
    setIsDeleting(true);
    try {
      await deleteSavedOutfit(deletingOutfit.id);
      setDeletingOutfit(null);
    } finally {
      setIsDeleting(false);
    }
  };

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <div className="flex flex-col justify-between gap-4 rounded-2xl border border-neutral-200 bg-white p-5 sm:flex-row sm:items-center dark:border-neutral-800 dark:bg-neutral-900">
        <div>
          <h2 className="text-lg font-bold text-neutral-900 dark:text-neutral-100">
            Saved Outfits ({savedOutfits.length})
          </h2>
          <p className="mt-1 text-sm text-neutral-500 dark:text-neutral-400">
            Permanently promoted try-on combinations stored in private S3. Reopen, rename, delete, or select
            up to 3 looks to compare side by side.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Link
            to="/compare"
            className="inline-flex items-center gap-1.5 rounded-xl border border-neutral-200 bg-white px-3.5 py-2 text-xs font-semibold text-neutral-800 transition hover:bg-neutral-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200"
          >
            <Columns3 className="h-4 w-4" />
            Compare ({compareOutfitIds.length}/3)
          </Link>
          <Link
            to="/try-on"
            className="inline-flex items-center gap-1.5 rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-violet-700"
          >
            <Sparkles className="h-4 w-4" />
            New Try-On
          </Link>
        </div>
      </div>

      {savedOutfits.length === 0 ? (
        <EmptyState
          icon={Layers}
          title="No saved outfits yet"
          description="Generate a look in the Virtual Try-On workspace and click Save Outfit to store it permanently."
          action={
            <Link
              to="/try-on"
              className="rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-700"
            >
              Open Virtual Try-On
            </Link>
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {savedOutfits.map((outfit) => (
            <OutfitCard
              key={outfit.id}
              outfit={outfit}
              person={profiles.find((p) => p.id === outfit.personId)}
              garments={getGarmentsForOutfit(outfit)}
              isCompared={compareOutfitIds.includes(outfit.id)}
              onReopen={handleReopen}
              onRename={openRenameModal}
              onDelete={setDeletingOutfit}
              onToggleCompare={handleToggleCompare}
              onRefreshImage={async (id) => {
                const fresh = await refreshOutfitById(id);
                return fresh?.previewImage || null;
              }}
            />
          ))}
        </div>
      )}

      {/* Rename Modal */}
      <Modal
        open={Boolean(renamingOutfit)}
        onClose={() => !savingRename && setRenamingOutfit(null)}
        title="Edit Saved Outfit"
        subtitle="Update outfit name and styling notes."
        maxWidthClass="max-w-md"
      >
        <form onSubmit={handleSaveRename} className="space-y-4">
          <input
            type="text"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            autoFocus
            required
            className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3.5 py-2.5 text-sm text-neutral-900 focus:border-violet-500 focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
          />
          <textarea
            rows={2}
            value={newNotes}
            onChange={(e) => setNewNotes(e.target.value)}
            placeholder="Notes (optional)"
            className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3.5 py-2.5 text-sm text-neutral-900 focus:border-violet-500 focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setRenamingOutfit(null)}
              className="rounded-xl border border-neutral-200 px-4 py-2 text-xs font-semibold text-neutral-700 dark:border-neutral-700 dark:text-neutral-300"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={savingRename}
              className="rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-700 disabled:opacity-50"
            >
              {savingRename ? 'Saving...' : 'Save Changes'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Delete Outfit Confirmation Modal */}
      <Modal
        open={Boolean(deletingOutfit)}
        onClose={() => !isDeleting && setDeletingOutfit(null)}
        title="Delete Saved Outfit"
        subtitle="Immediate access revocation + 72h permanent storage purge."
        maxWidthClass="max-w-sm"
      >
        <div className="space-y-4">
          <p className="text-xs leading-relaxed text-neutral-600 dark:text-neutral-300">
            Delete <strong>{deletingOutfit?.name}</strong>? Access is revoked immediately and the saved render
            is permanently removed from S3 and PostgreSQL within 72 hours.
          </p>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              disabled={isDeleting}
              onClick={() => setDeletingOutfit(null)}
              className="rounded-xl border border-neutral-200 px-4 py-2 text-xs font-semibold text-neutral-700 dark:border-neutral-700 dark:text-neutral-300"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={isDeleting}
              onClick={() => void handleConfirmDelete()}
              className="rounded-xl bg-rose-600 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
            >
              {isDeleting ? 'Deleting...' : 'Delete Outfit'}
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
