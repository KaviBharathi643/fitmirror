import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Columns3, ExternalLink, Loader2, Sparkles, X } from 'lucide-react';
import { useAppStore } from '@/store/useAppStore';
import { formatCurrency } from '@/utils/format';
import { ImageWithFallback } from '@/components/common/ImageWithFallback';
import { EmptyState } from '@/components/common/EmptyState';

export function CompareOutfitsPage() {
  const navigate = useNavigate();
  const savedOutfits = useAppStore((s) => s.savedOutfits);
  const compareOutfitIds = useAppStore((s) => s.compareOutfitIds);
  const compareOutfitsData = useAppStore((s) => s.compareOutfitsData);
  const addToCompare = useAppStore((s) => s.addToCompare);
  const removeFromCompare = useAppStore((s) => s.removeFromCompare);
  const replaceCompareSlot = useAppStore((s) => s.replaceCompareSlot);
  const loadCompareOutfits = useAppStore((s) => s.loadCompareOutfits);
  const refreshOutfitById = useAppStore((s) => s.refreshOutfitById);
  const loadOutfitIntoTryOn = useAppStore((s) => s.loadOutfitIntoTryOn);

  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    setErrorMsg(null);
    void loadCompareOutfits()
      .catch((err) => {
        setErrorMsg(err instanceof Error ? err.message : 'Failed to load outfit comparison.');
      })
      .finally(() => setLoading(false));
  }, [compareOutfitIds, loadCompareOutfits]);

  const unselectedOutfits = savedOutfits.filter((o) => !compareOutfitIds.includes(o.id));

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <div className="flex flex-col justify-between gap-4 rounded-2xl border border-neutral-200 bg-white p-5 sm:flex-row sm:items-center dark:border-neutral-800 dark:bg-neutral-900">
        <div>
          <h2 className="text-lg font-bold text-neutral-900 dark:text-neutral-100">
            Compare Outfits Side-by-Side ({compareOutfitsData.length}/3)
          </h2>
          <p className="mt-1 text-sm text-neutral-500 dark:text-neutral-400">
            Compare 1 to 3 owned saved outfits across silhouette, garment metadata, and price.
          </p>
        </div>
        <Link
          to="/saved-outfits"
          className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-neutral-200 bg-white px-3.5 py-2 text-xs font-semibold text-neutral-800 hover:bg-neutral-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200"
        >
          Manage Saved Outfits
        </Link>
      </div>

      {errorMsg && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700">
          {errorMsg}
        </div>
      )}

      {loading && compareOutfitsData.length === 0 ? (
        <div className="flex items-center justify-center py-16 text-sm text-neutral-500">
          <Loader2 className="mr-2 h-4 w-4 animate-spin text-violet-600" /> Loading comparison...
        </div>
      ) : compareOutfitsData.length === 0 ? (
        <EmptyState
          icon={Columns3}
          title="No outfits selected for comparison"
          description="Select 1–3 saved outfits to inspect them side by side."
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
          {compareOutfitsData.map((outfit, index) => {
            const slots = outfit.garmentSlots || [];
            const totalPrice = slots.reduce((sum, item) => {
              const p = item.snapshot?.price_inr;
              return sum + (p ? Number.parseFloat(String(p)) || 0 : 0);
            }, 0);

            return (
              <div
                key={outfit.id}
                className="flex flex-col overflow-hidden rounded-2xl border border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-900"
              >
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
                    aria-label="Remove from comparison"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>

                <div className="relative aspect-[3/4] bg-neutral-100 dark:bg-neutral-800">
                  <ImageWithFallback
                    src={outfit.previewImage}
                    alt={outfit.name}
                    onRefreshSrc={async () => {
                      const fresh = await refreshOutfitById(outfit.id);
                      return fresh?.previewImage || null;
                    }}
                    className="h-full w-full object-cover object-top"
                  />
                  <div className="absolute bottom-2.5 left-2.5 flex flex-wrap gap-1">
                    {outfit.personMeta && (
                      <span className="rounded-full bg-white/90 px-2.5 py-0.5 text-[11px] font-medium text-neutral-800 backdrop-blur-xs dark:bg-neutral-900/90 dark:text-neutral-200">
                        {outfit.personMeta.name}
                      </span>
                    )}
                    <span className="inline-flex items-center gap-1 rounded-full bg-violet-600/90 px-2.5 py-0.5 text-[10px] font-semibold text-white">
                      <Sparkles className="h-2.5 w-2.5" />
                      {outfit.aiDisclosureBadge || 'AI-Generated Preview'}
                    </span>
                  </div>
                </div>

                <div className="flex flex-1 flex-col p-4">
                  <div className="flex items-center justify-between">
                    <h3 className="text-base font-bold text-neutral-900 dark:text-neutral-100">
                      {outfit.name}
                    </h3>
                    {totalPrice > 0 && (
                      <span className="text-base font-bold text-violet-600 dark:text-violet-400">
                        {formatCurrency(totalPrice)}
                      </span>
                    )}
                  </div>

                  <div className="mt-3 space-y-2 border-t border-neutral-100 pt-3 dark:border-neutral-800">
                    {slots.map((item, idx) => {
                      const snap = item.snapshot || {};
                      const colorHex = String(snap.color_hex || '#64748B');
                      const price = snap.price_inr ? Number.parseFloat(String(snap.price_inr)) || 0 : 0;
                      return (
                        <div key={`${item.slot}-${idx}`} className="flex items-center justify-between gap-2 text-xs">
                          <div className="min-w-0">
                            <span className="flex items-center gap-1.5 truncate font-medium text-neutral-900 dark:text-neutral-100">
                              <span
                                className="h-2.5 w-2.5 shrink-0 rounded-full border border-black/15"
                                style={{ backgroundColor: colorHex }}
                              />
                              {String(snap.name || item.slot)}
                            </span>
                            <span className="text-[11px] text-neutral-500">
                              {String(snap.subcategory || '')}
                              {snap.brand ? ` · ${String(snap.brand)}` : ''}
                            </span>
                          </div>
                          {price > 0 && (
                            <span className="shrink-0 font-semibold text-neutral-800 dark:text-neutral-200">
                              {formatCurrency(price)}
                            </span>
                          )}
                        </div>
                      );
                    })}
                  </div>

                  <button
                    type="button"
                    onClick={() => {
                      loadOutfitIntoTryOn(outfit);
                      navigate('/try-on');
                    }}
                    className="mt-auto inline-flex items-center justify-center gap-1.5 rounded-xl bg-neutral-900 py-2.5 text-xs font-semibold text-white transition hover:bg-neutral-800 dark:bg-neutral-100 dark:text-neutral-900"
                  >
                    <ExternalLink className="h-3.5 w-3.5" />
                    Open in Try-On Studio
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
