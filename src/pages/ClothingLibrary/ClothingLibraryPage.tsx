import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { PlusCircle, Search, Shirt, SlidersHorizontal } from 'lucide-react';
import { Garment, GarmentCategory } from '@/types';
import { useAppStore } from '@/store/useAppStore';
import { GarmentCard } from '@/components/garments/GarmentCard';
import { GarmentDetailModal } from '@/components/garments/GarmentDetailModal';
import { EmptyState } from '@/components/common/EmptyState';
import { PrototypeBadge } from '@/components/common/PrototypeBadge';

const CATEGORY_TABS: Array<{ id: 'all' | GarmentCategory; label: string }> = [
  { id: 'all', label: 'All Garments' },
  { id: 'upper_body', label: 'Upper Body' },
  { id: 'lower_body', label: 'Lower Body' },
  { id: 'outerwear', label: 'Outerwear' },
];

export function ClothingLibraryPage() {
  const navigate = useNavigate();
  const allGarments = useAppStore((s) => s.allGarments);
  const selectedGarments = useAppStore((s) => s.selectedGarments);
  const wardrobeIds = useAppStore((s) => s.wardrobeIds);
  const selectGarment = useAppStore((s) => s.selectGarment);
  const toggleWardrobe = useAppStore((s) => s.toggleWardrobe);
  const globalSearch = useAppStore((s) => s.globalSearch);
  const setGlobalSearch = useAppStore((s) => s.setGlobalSearch);

  const [categoryFilter, setCategoryFilter] = useState<'all' | GarmentCategory>('all');
  const [subcategoryFilter, setSubcategoryFilter] = useState<string>('all');
  const [styleFilter, setStyleFilter] = useState<string>('all');
  const [detailGarment, setDetailGarment] = useState<Garment | null>(null);

  const availableSubcategories = useMemo(() => {
    const filteredByCat =
      categoryFilter === 'all'
        ? allGarments
        : allGarments.filter((g) => g.category === categoryFilter);
    return Array.from(new Set(filteredByCat.map((g) => g.subcategory)));
  }, [allGarments, categoryFilter]);

  const filteredGarments = useMemo(() => {
    const query = globalSearch.trim().toLowerCase();
    return allGarments.filter((g) => {
      if (categoryFilter !== 'all' && g.category !== categoryFilter) return false;
      if (subcategoryFilter !== 'all' && g.subcategory !== subcategoryFilter) return false;
      if (styleFilter !== 'all' && g.styleType !== styleFilter) return false;
      if (query) {
        const hay = `${g.name} ${g.brand} ${g.color} ${g.subcategory} ${g.styleType}`.toLowerCase();
        if (!hay.includes(query)) return false;
      }
      return true;
    });
  }, [allGarments, categoryFilter, subcategoryFilter, styleFilter, globalSearch]);

  const handleTryOn = (garment: Garment) => {
    selectGarment(garment);
    navigate('/try-on');
  };

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      {/* Header */}
      <div className="flex flex-col justify-between gap-4 rounded-2xl border border-neutral-200 bg-white p-5 sm:flex-row sm:items-center dark:border-neutral-800 dark:bg-neutral-900">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-lg font-bold text-neutral-900 dark:text-neutral-100">
              Built-In Clothing Library ({allGarments.length} Items)
            </h2>
            <PrototypeBadge type="garment_detection" />
          </div>
          <p className="mt-1 text-sm text-neutral-500 dark:text-neutral-400">
            Browse curated upper-body, lower-body, and outerwear sample garments. Select any piece to test it in the Virtual Try-On studio.
          </p>
        </div>
        <Link
          to="/import"
          className="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl bg-violet-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-violet-700"
        >
          <PlusCircle className="h-4 w-4" />
          Import Product
        </Link>
      </div>

      {/* Filters Toolbar */}
      <div className="space-y-3 rounded-2xl border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
          {/* Category Pills */}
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

          {/* Search & Style */}
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative flex-1 sm:w-64 sm:flex-none">
              <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-neutral-400" />
              <input
                type="search"
                value={globalSearch}
                onChange={(e) => setGlobalSearch(e.target.value)}
                placeholder="Filter by name, brand, color..."
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 py-2 pr-3 pl-9 text-xs text-neutral-900 focus:border-violet-500 focus:bg-white focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
              />
            </div>

            <div className="flex items-center gap-1.5">
              <SlidersHorizontal className="h-3.5 w-3.5 text-neutral-400" />
              <select
                value={styleFilter}
                onChange={(e) => setStyleFilter(e.target.value)}
                className="rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-2 text-xs font-medium text-neutral-700 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200"
              >
                <option value="all">All Styles</option>
                <option value="Formal">Formal</option>
                <option value="Business">Business</option>
                <option value="Smart Casual">Smart Casual</option>
                <option value="Casual">Casual</option>
                <option value="Minimalist">Minimalist</option>
                <option value="Streetwear">Streetwear</option>
              </select>
            </div>
          </div>
        </div>

        {/* Subcategory Chips */}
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
          {availableSubcategories.map((sub) => (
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
      </div>

      {/* Results Grid */}
      {filteredGarments.length === 0 ? (
        <EmptyState
          icon={Shirt}
          title="No matching garments found"
          description="Try clearing your search query or selecting a broader category filter."
          action={
            <button
              type="button"
              onClick={() => {
                setCategoryFilter('all');
                setSubcategoryFilter('all');
                setStyleFilter('all');
                setGlobalSearch('');
              }}
              className="rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-700"
            >
              Reset All Filters
            </button>
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {filteredGarments.map((garment) => {
            const isSelected =
              selectedGarments.upperId === garment.id ||
              selectedGarments.lowerId === garment.id ||
              selectedGarments.outerId === garment.id;
            return (
              <GarmentCard
                key={garment.id}
                garment={garment}
                isSelected={isSelected}
                isInWardrobe={wardrobeIds.includes(garment.id)}
                onSelect={handleTryOn}
                onToggleWardrobe={toggleWardrobe}
                onViewDetails={setDetailGarment}
              />
            );
          })}
        </div>
      )}

      <GarmentDetailModal
        garment={detailGarment}
        open={Boolean(detailGarment)}
        onClose={() => setDetailGarment(null)}
        isInWardrobe={detailGarment ? wardrobeIds.includes(detailGarment.id) : false}
        onToggleWardrobe={toggleWardrobe}
        onTryOn={handleTryOn}
      />
    </div>
  );
}
