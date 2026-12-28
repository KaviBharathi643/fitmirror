import { Link, useNavigate } from 'react-router-dom';
import { Columns3, ExternalLink, Plus, X } from 'lucide-react';
import { Garment, SavedOutfit } from '@/types';
import { useAppStore } from '@/store/useAppStore';
import { SAMPLE_PEOPLE } from '@/data/samplePeople';
import { formatCurrency } from '@/utils/format';
import { ImageWithFallback } from '@/components/common/ImageWithFallback';
import { EmptyState } from '@/components/common/EmptyState';

export function CompareOutfitsPage() {
  const navigate = useNavigate();
  const savedOutfits = useAppStore((s) => s.savedOutfits);
  const allGarments = useAppStore((s) => s.allGarments);
  const compareOutfitIds = useAppStore((s) => s.compareOutfitIds);
  const addToCompare = useAppStore((s) => s.addToCompare);
  const removeFromCompare = useAppStore((s) => s.removeFromCompare);
  const replaceCompareSlot = useAppStore((s) => s.replaceCompareSlot);
  const loadOutfitIntoTryOn = useAppStore((s) => s.loadOutfitIntoTryOn);

  const selectedOutfits = compareOutfitIds
    .map((id) => savedOutfits.find((o) => o.id === id))
    .filter(Boolean) as SavedOutfit[];

  const unselectedOutfits = savedOutfits.filter((o) => !compareOutfitIds.includes(o.id));

  const getGarments = (outfit: SavedOutfit): Garment[] => {
    const ids = [outfit.garmentIds.upperId, outfit.garmentIds.lowerId, outfit.garmentIds.outerId].filter(
      Boolean
    ) as string[];
    return ids.map((id) => allGarments.find((g) => g.id === id)).filter(Boolean) as Garment[];
  };

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <div className="flex flex-col justify-between gap-4 rounded-2xl border border-neutral-200 bg-white p-5 sm:flex-row sm:items-center dark:border-neutral-800 dark:bg-neutral-900">
        <div>
          <h2 className="text-lg font-bold text-neutral-900 dark:text-neutral-100">
            Compare Outfits Side-by-Side ({selectedOutfits.length}/3)
          </h2>
          <p className="mt-1 text-sm text-neutral-500 dark:text-neutral-400">
            Evaluate two or three saved outfit combinations across silhouette, color palette, garment breakdown, and sample price.
          </p>
        </div>
        <Link
          to="/saved-outfits"
          className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-neutral-200 bg-white px-3.5 py-2 text-xs font-semibold text-neutral-800 hover:bg-neutral-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200"
        >
          Manage Saved Outfits
        </Link>
      </div>

      {selectedOutfits.length === 0 ? (
        <EmptyState
          icon={Columns3}
          title="No outfits selected for comparison"
          description="Add two or three outfits from your Saved Outfits library to compare them side by side."
          action={
            savedOutfits.length > 0 ? (
              <div className="flex flex-wrap justify-center gap-2">
                {savedOutfits.slice(0, 3).map((outfit) => (
                  <button
                    key={outfit.id}
                    type="button"
                    onClick={() => addToCompare(outfit.id)}
                    className="rounded-xl bg-violet-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-violet-700"
                  >
                    + Add {outfit.name}
                  </button>
                ))}
              </div>
            ) : (
              <Link
                to="/try-on"
                className="rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white"
              >
                Create an Outfit
              </Link>
            )
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-5 md:grid-cols-2 lg:grid-cols-3">
          {selectedOutfits.map((outfit, index) => {
            const person = SAMPLE_PEOPLE.find((p) => p.id === outfit.personId);
            const garments = getGarments(outfit);
            const totalPrice = garments.reduce((sum, g) => sum + g.price, 0);

            return (
              <div
                key={outfit.id}
                className="flex flex-col overflow-hidden rounded-2xl border border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-900"
              >
                {/* Header & Replace Selector */}
                <div className="flex items-center justify-between gap-2 border-b border-neutral-100 p-3.5 dark:border-neutral-800">
                  <select
                    value={outfit.id}
                    onChange={(e) => replaceCompareSlot(index, e.target.value)}
                    className="min-w-0 flex-1 rounded-lg border border-neutral-200 bg-neutral-50 px-2.5 py-1.5 text-xs font-semibold text-neutral-900 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
                    aria-label={`Select outfit for comparison slot ${index + 1}`}
                  >
                    <option value={outfit.id}>{outfit.name}</option>
                    {unselectedOutfits.map((other) => (
                      <option key={other.id} value={other.id}>
                        Replace with: {other.name}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    onClick={() => removeFromCompare(outfit.id)}
                    className="rounded-lg p-1.5 text-neutral-400 transition hover:bg-neutral-100 hover:text-rose-600 dark:hover:bg-neutral-800"
                    title="Remove from comparison"
                    aria-label="Remove from comparison"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>

                {/* Preview Image */}
                <div className="relative aspect-[3/4] bg-neutral-100 dark:bg-neutral-800">
                  <ImageWithFallback
                    src={outfit.previewImage}
                    alt={outfit.name}
                    className="h-full w-full object-cover object-top"
                  />
                  {person && (
                    <span className="absolute bottom-2.5 left-2.5 rounded-full bg-white/90 px-2.5 py-0.5 text-[11px] font-medium text-neutral-800 backdrop-blur-xs dark:bg-neutral-900/90 dark:text-neutral-200">
                      {person.name}
                    </span>
                  )}
                </div>

                {/* Breakdown */}
                <div className="flex flex-1 flex-col p-4">
                  <div className="flex items-center justify-between">
                    <h3 className="text-base font-bold text-neutral-900 dark:text-neutral-100">
                      {outfit.name}
                    </h3>
                    <span className="text-base font-bold text-violet-600 dark:text-violet-400">
                      {formatCurrency(totalPrice)}
                    </span>
                  </div>

                  {/* Color Swatches */}
                  <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                    {garments.map((g) => (
                      <span
                        key={g.id}
                        className="inline-flex items-center gap-1.5 rounded-full border border-neutral-200 px-2 py-0.5 text-[11px] text-neutral-700 dark:border-neutral-700 dark:text-neutral-300"
                      >
                        <span
                          className="h-2.5 w-2.5 rounded-full border border-black/20"
                          style={{ backgroundColor: g.colorHex }}
                        />
                        {g.color}
                      </span>
                    ))}
                  </div>

                  {/* Garment List */}
                  <div className="mt-4 space-y-2 border-t border-neutral-100 pt-3 dark:border-neutral-800">
                    {garments.map((g) => (
                      <div key={g.id} className="flex items-center justify-between gap-2 text-xs">
                        <div className="min-w-0">
                          <span className="block truncate font-medium text-neutral-900 dark:text-neutral-100">
                            {g.name}
                          </span>
                          <span className="text-[11px] text-neutral-500">
                            {g.subcategory} · {g.brand}
                          </span>
                        </div>
                        <span className="shrink-0 font-semibold text-neutral-800 dark:text-neutral-200">
                          {formatCurrency(g.price)}
                        </span>
                      </div>
                    ))}
                  </div>

                  {/* Customization Specs */}
                  <div className="mt-4 rounded-xl bg-neutral-50 p-2.5 text-[11px] text-neutral-600 dark:bg-neutral-800/50 dark:text-neutral-400">
                    Sleeves: <strong className="capitalize">{outfit.customization.shirtSleeve}</strong> · Tuck:{' '}
                    <strong className="capitalize">{outfit.customization.shirtTuck}</strong> · Layer:{' '}
                    <strong className="capitalize">{outfit.customization.layerMode.replace('_', ' + ')}</strong>
                  </div>

                  <button
                    type="button"
                    onClick={() => {
                      loadOutfitIntoTryOn(outfit);
                      navigate('/try-on');
                    }}
                    className="mt-4 inline-flex items-center justify-center gap-1.5 rounded-xl bg-neutral-900 py-2.5 text-xs font-semibold text-white transition hover:bg-neutral-800 dark:bg-neutral-100 dark:text-neutral-900"
                  >
                    <ExternalLink className="h-3.5 w-3.5" />
                    Edit in Try-On Studio
                  </button>
                </div>
              </div>
            );
          })}

          {/* Empty Add Slot if fewer than 3 */}
          {selectedOutfits.length < 3 && unselectedOutfits.length > 0 && (
            <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-neutral-300 bg-white/50 p-6 text-center dark:border-neutral-700 dark:bg-neutral-900/40">
              <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-xl bg-violet-50 text-violet-600 dark:bg-violet-950/50 dark:text-violet-400">
                <Plus className="h-5 w-5" />
              </div>
              <h3 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                Add Outfit to Slot {selectedOutfits.length + 1}
              </h3>
              <p className="mt-1 text-xs text-neutral-500 dark:text-neutral-400">
                Pick another saved outfit to compare side by side.
              </p>
              <div className="mt-4 flex w-full max-w-xs flex-col gap-2">
                {unselectedOutfits.slice(0, 4).map((o) => (
                  <button
                    key={o.id}
                    type="button"
                    onClick={() => addToCompare(o.id)}
                    className="rounded-xl border border-neutral-200 bg-white px-3 py-2 text-xs font-medium text-neutral-800 transition hover:border-violet-400 hover:text-violet-700 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200"
                  >
                    + {o.name}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
