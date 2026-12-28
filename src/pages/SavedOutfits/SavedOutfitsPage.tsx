import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Columns3, Layers, Sparkles } from 'lucide-react';
import { SavedOutfit } from '@/types';
import { useAppStore } from '@/store/useAppStore';
import { SAMPLE_PEOPLE } from '@/data/samplePeople';
import { OutfitCard } from '@/components/outfits/OutfitCard';
import { EmptyState } from '@/components/common/EmptyState';
import { Modal } from '@/components/common/Modal';

export function SavedOutfitsPage() {
  const navigate = useNavigate();
  const savedOutfits = useAppStore((s) => s.savedOutfits);
  const allGarments = useAppStore((s) => s.allGarments);
  const compareOutfitIds = useAppStore((s) => s.compareOutfitIds);
  const loadOutfitIntoTryOn = useAppStore((s) => s.loadOutfitIntoTryOn);
  const renameSavedOutfit = useAppStore((s) => s.renameSavedOutfit);
  const deleteSavedOutfit = useAppStore((s) => s.deleteSavedOutfit);
  const addToCompare = useAppStore((s) => s.addToCompare);
  const removeFromCompare = useAppStore((s) => s.removeFromCompare);

  const [renamingOutfit, setRenamingOutfit] = useState<SavedOutfit | null>(null);
  const [newName, setNewName] = useState('');

  const getGarmentsForOutfit = (outfit: SavedOutfit) => {
    const ids = [outfit.garmentIds.upperId, outfit.garmentIds.lowerId, outfit.garmentIds.outerId].filter(
      Boolean
    ) as string[];
    return ids.map((id) => allGarments.find((g) => g.id === id)).filter(Boolean) as typeof allGarments;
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
  };

  const handleSaveRename = (e: React.FormEvent) => {
    e.preventDefault();
    if (renamingOutfit && newName.trim()) {
      renameSavedOutfit(renamingOutfit.id, newName.trim());
    }
    setRenamingOutfit(null);
  };

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <div className="flex flex-col justify-between gap-4 rounded-2xl border border-neutral-200 bg-white p-5 sm:flex-row sm:items-center dark:border-neutral-800 dark:bg-neutral-900">
        <div>
          <h2 className="text-lg font-bold text-neutral-900 dark:text-neutral-100">
            Saved Outfits ({savedOutfits.length})
          </h2>
          <p className="mt-1 text-sm text-neutral-500 dark:text-neutral-400">
            Reopen saved combinations directly inside the Virtual Try-On workspace, rename looks, or queue up to 3 outfits for comparison.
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
          description="Style a look in the Virtual Try-On workspace and click Save Outfit to store it here."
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
              person={SAMPLE_PEOPLE.find((p) => p.id === outfit.personId)}
              garments={getGarmentsForOutfit(outfit)}
              isCompared={compareOutfitIds.includes(outfit.id)}
              onReopen={handleReopen}
              onRename={openRenameModal}
              onDelete={deleteSavedOutfit}
              onToggleCompare={handleToggleCompare}
            />
          ))}
        </div>
      )}

      <Modal
        open={Boolean(renamingOutfit)}
        onClose={() => setRenamingOutfit(null)}
        title="Rename Saved Outfit"
        subtitle="Update the label for this look in LocalStorage."
        maxWidthClass="max-w-md"
      >
        <form onSubmit={handleSaveRename} className="space-y-4">
          <input
            type="text"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            autoFocus
            required
            className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3.5 py-2.5 text-sm text-neutral-900 focus:border-violet-500 focus:bg-white focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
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
              className="rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-700"
            >
              Save Name
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
