import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Loader2, PlusCircle, Search, Shirt, SlidersHorizontal } from 'lucide-react';
import { Garment, GarmentCategory } from '@/types';
import { useAppStore } from '@/store/useAppStore';
import { garmentsApi } from '@/api/endpoints';
import { mapGarmentFromApi } from '@/utils/mappers';
import { GarmentCard } from '@/components/garments/GarmentCard';
import { GarmentDetailModal } from '@/components/garments/GarmentDetailModal';
import { EmptyState } from '@/components/common/EmptyState';

const CATEGORY_TABS: Array<{ id: 'all' | GarmentCategory; label: string }> = [
  { id: 'all', label: 'All Garments' },
  { id: 'upper_body', label: 'Upper Body' },
  { id: 'lower_body', label: 'Lower Body' },
  { id: 'outerwear', label: 'Outerwear' },
];

export function ClothingLibraryPage() {
  const navigate = useNavigate();
  const selectedGarments = useAppStore((s) => s.selectedGarments);
  const wardrobeIds = useAppStore((s) => s.wardrobeIds);
  const selectGarment = useAppStore((s) => s.selectGarment);
  const toggleWardrobe = useAppStore((s) => s.toggleWardrobe);
  const refreshGarmentById = useAppStore((s) => s.refreshGarmentById);
  const deleteUserGarment = useAppStore((s) => s.deleteUserGarment);
  const globalSearch = useAppStore((s) => s.globalSearch);
  const setGlobalSearch = useAppStore((s) => s.setGlobalSearch);

  const [scope, setScope] = useState<'all' | 'catalog' | 'mine'>('all');
  const [categoryFilter, setCategoryFilter] = useState<'all' | GarmentCategory>('all');
  const [subcategoryFilter, setSubcategoryFilter] = useState<string>('all');
  const [tryonFilter, setTryonFilter] = useState<'all' | 'eligible' | 'unsupported'>('all');
  const [sort, setSort] = useState<'newest' | 'name_asc' | 'price_asc' | 'price_desc'>('name_asc');
  const [items, setItems] = useState<Garment[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [detailGarment, setDetailGarment] = useState<Garment | null>(null);

  const fetchCatalog = async (cursor?: string) => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await garmentsApi.list({
        scope,
        q: globalSearch.trim() || undefined,
        category: categoryFilter !== 'all' ? categoryFilter : undefined,
        subcategory: subcategoryFilter !== 'all' ? subcategoryFilter : undefined,
        tryon_supported:
          tryonFilter === 'eligible' ? true : tryonFilter === 'unsupported' ? false : undefined,
        sort,
        cursor,
        limit: 24,
      });
      const mapped = res.items.map(mapGarmentFromApi);
      setItems((prev) => (cursor ? [...prev, ...mapped] : mapped));
      setNextCursor(res.page.next_cursor);
      setHasMore(res.page.has_more);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to load garment catalog.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void fetchCatalog();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scope, categoryFilter, subcategoryFilter, tryonFilter, sort, globalSearch]);

  const subcategories = Array.from(new Set(items.map((g) => g.subcategory)));

  const handleTryOn = (garment: Garment) => {
    selectGarment(garment);
    navigate('/try-on');
  };

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      {/* Header */}
      <div className="flex flex-col justify-between gap-4 rounded-2xl border border-neutral-200 bg-white p-5 sm:flex-row sm:items-center dark:border-neutral-800 dark:bg-neutral-900">
        <div>
          <h2 className="text-lg font-bold text-neutral-900 dark:text-neutral-100">
            Clothing Library ({items.length}
            {hasMore ? '+' : ''} Loaded)
          </h2>
          <p className="mt-1 text-sm text-neutral-500 dark:text-neutral-400">
            Browse the system catalog and your uploaded garments with server-authoritative V1 try-on eligibility.
          </p>
        </div>
        <Link
          to="/import"
          className="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl bg-violet-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-violet-700"
        >
          <PlusCircle className="h-4 w-4" />
          Upload / Import Product
        </Link>
      </div>

      {/* Filters Toolbar */}
      <div className="space-y-3 rounded-2xl border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
          <div className="flex flex-wrap gap-1.5">
            {CATEGORY_TABS.map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => {
                  setCategoryFilter(tab.id);
                  setSubcategoryFilter('all');
                }}
                className={`rounded-xl px-3.5 py-2 text-xs font-semibold transition ${
                  categoryFilter === tab.id
                    ? 'bg-neutral-900 text-white dark:bg-neutral-100 dark:text-neutral-900'
                    : 'bg-neutral-100 text-neutral-600 hover:bg-neutral-200/70 dark:bg-neutral-800 dark:text-neutral-300'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative flex-1 sm:w-56 sm:flex-none">
              <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-neutral-400" />
              <input
                type="search"
                value={globalSearch}
                onChange={(e) => setGlobalSearch(e.target.value)}
                placeholder="Search name, brand, color..."
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 py-2 pr-3 pl-9 text-xs text-neutral-900 focus:border-violet-500 focus:bg-white focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
              />
            </div>

            <select
              value={scope}
              onChange={(e) => setScope(e.target.value as 'all' | 'catalog' | 'mine')}
              className="rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-2 text-xs font-medium text-neutral-700 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200"
            >
              <option value="all">All Sources</option>
              <option value="catalog">System Catalog</option>
              <option value="mine">My Uploads</option>
            </select>

            <select
              value={tryonFilter}
              onChange={(e) => setTryonFilter(e.target.value as 'all' | 'eligible' | 'unsupported')}
              className="rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-2 text-xs font-medium text-neutral-700 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200"
            >
              <option value="all">All V1 Eligibility</option>
              <option value="eligible">V1 Try-On Eligible</option>
              <option value="unsupported">Wardrobe Only (Post-V1)</option>
            </select>

            <div className="flex items-center gap-1.5">
              <SlidersHorizontal className="h-3.5 w-3.5 text-neutral-400" />
              <select
                value={sort}
                onChange={(e) =>
                  setSort(e.target.value as 'newest' | 'name_asc' | 'price_asc' | 'price_desc')
                }
                className="rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-2 text-xs font-medium text-neutral-700 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200"
              >
                <option value="name_asc">Name A–Z</option>
                <option value="newest">Newest</option>
                <option value="price_asc">Price Low–High</option>
                <option value="price_desc">Price High–Low</option>
              </select>
            </div>
          </div>
        </div>

        {/* Subcategory chips */}
        {subcategories.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 border-t border-neutral-100 pt-3 dark:border-neutral-800">
            <button
              type="button"
              onClick={() => setSubcategoryFilter('all')}
              className={`rounded-full border px-2.5 py-1 text-[11px] font-medium transition ${
                subcategoryFilter === 'all'
                  ? 'border-violet-600 bg-violet-50 text-violet-700 dark:border-violet-500 dark:bg-violet-950/40 dark:text-violet-300'
                  : 'border-neutral-200 text-neutral-600 hover:border-neutral-300 dark:border-neutral-700 dark:text-neutral-400'
              }`}
            >
              All Subcategories
            </button>
            {subcategories.map((sub) => (
              <button
                key={sub}
                type="button"
                onClick={() => setSubcategoryFilter(sub)}
                className={`rounded-full border px-2.5 py-1 text-[11px] font-medium transition ${
                  subcategoryFilter === sub
                    ? 'border-violet-600 bg-violet-50 text-violet-700 dark:border-violet-500 dark:bg-violet-950/40 dark:text-violet-300'
                    : 'border-neutral-200 text-neutral-600 hover:border-neutral-300 dark:border-neutral-700 dark:text-neutral-400'
                }`}
              >
                {sub}
              </button>
            ))}
          </div>
        )}
      </div>

      {errorMsg && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700">
          {errorMsg}
        </div>
      )}

      {loading && items.length === 0 ? (
        <div className="flex items-center justify-center py-16 text-sm text-neutral-500">
          <Loader2 className="mr-2 h-4 w-4 animate-spin text-violet-600" /> Loading garment catalog...
        </div>
      ) : items.length === 0 ? (
        <EmptyState
          icon={Shirt}
          title="No matching garments found"
          description="Clear search or filters to browse the full catalog and your custom uploads."
          action={
            <button
              type="button"
              onClick={() => {
                setScope('all');
                setCategoryFilter('all');
                setSubcategoryFilter('all');
                setTryonFilter('all');
                setGlobalSearch('');
              }}
              className="rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-700"
            >
              Reset Filters
            </button>
          }
        />
      ) : (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4">
            {items.map((garment) => (
              <GarmentCard
                key={garment.id}
                garment={garment}
                isSelected={
                  selectedGarments.upperId === garment.id ||
                  selectedGarments.lowerId === garment.id ||
                  selectedGarments.outerId === garment.id
                }
                isInWardrobe={wardrobeIds.includes(garment.id)}
                onSelect={handleTryOn}
                onToggleWardrobe={(id) => void toggleWardrobe(id)}
                onViewDetails={setDetailGarment}
                onRefreshImage={async (id) => {
                  const fresh = await refreshGarmentById(id);
                  if (fresh) {
                    setItems((prev) => prev.map((it) => (it.id === id ? fresh : it)));
                  }
                  return fresh?.image || null;
                }}
              />
            ))}
          </div>

          {hasMore && nextCursor && (
            <div className="flex justify-center pt-2">
              <button
                type="button"
                disabled={loading}
                onClick={() => void fetchCatalog(nextCursor)}
                className="rounded-xl border border-neutral-200 bg-white px-5 py-2.5 text-xs font-semibold text-neutral-700 hover:bg-neutral-50 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200"
              >
                {loading ? 'Loading...' : 'Load More Garments'}
              </button>
            </div>
          )}
        </>
      )}

      <GarmentDetailModal
        garment={detailGarment}
        open={Boolean(detailGarment)}
        onClose={() => setDetailGarment(null)}
        isInWardrobe={detailGarment ? wardrobeIds.includes(detailGarment.id) : false}
        onToggleWardrobe={(id) => void toggleWardrobe(id)}
        onTryOn={handleTryOn}
        onGarmentUpdated={async (id) => {
          const updated = await refreshGarmentById(id);
          if (updated) {
            setItems((prev) => prev.map((g) => (g.id === id ? updated : g)));
            setDetailGarment(updated);
          }
        }}
        onDeleteGarment={async (id) => {
          await deleteUserGarment(id);
          setItems((prev) => prev.filter((g) => g.id !== id));
        }}
      />
    </div>
  );
}
