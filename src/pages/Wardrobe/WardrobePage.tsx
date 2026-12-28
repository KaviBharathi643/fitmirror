import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Bookmark, Plus, PlusCircle, Search } from 'lucide-react';
import { Garment, GarmentCategory } from '@/types';
import { useAppStore } from '@/store/useAppStore';
import { GarmentCard } from '@/components/garments/GarmentCard';
import { GarmentDetailModal } from '@/components/garments/GarmentDetailModal';
import { EmptyState } from '@/components/common/EmptyState';

export function WardrobePage() {
  const navigate = useNavigate();
  const allGarments = useAppStore((s) => s.allGarments);
  const wardrobeIds = useAppStore((s) => s.wardrobeIds);
  const selectedGarments = useAppStore((s) => s.selectedGarments);
  const toggleWardrobe = useAppStore((s) => s.toggleWardrobe);
  const selectGarment = useAppStore((s) => s.selectGarment);

  const [search, setSearch] = useState('');
  const [categoryFilter, setCategoryFilter] = useState<'all' | GarmentCategory>('all');
  const [colorFilter, setColorFilter] = useState<string>('all');
  const [detailGarment, setDetailGarment] = useState<Garment | null>(null);
  const [showAddDrawer, setShowAddDrawer] = useState(false);

  const wardrobeGarments = useMemo(
    () => allGarments.filter((g) => wardrobeIds.includes(g.id)),
    [allGarments, wardrobeIds]
  );

  const nonWardrobeGarments = useMemo(
    () => allGarments.filter((g) => !wardrobeIds.includes(g.id)),
    [allGarments, wardrobeIds]
  );

  const availableColors = useMemo(
    () => Array.from(new Set(wardrobeGarments.map((g) => g.color))),
    [wardrobeGarments]
  );

  const filteredWardrobe = useMemo(() => {
    const q = search.trim().toLowerCase();
    return wardrobeGarments.filter((g) => {
      if (categoryFilter !== 'all' && g.category !== categoryFilter) return false;
      if (colorFilter !== 'all' && g.color !== colorFilter) return false;
      if (q) {
        const hay = `${g.name} ${g.brand} ${g.color} ${g.subcategory}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [wardrobeGarments, categoryFilter, colorFilter, search]);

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
            My Wardrobe ({wardrobeGarments.length} Saved Garments)
          </h2>
          <p className="mt-1 text-sm text-neutral-500 dark:text-neutral-400">
            Curate your personal collection of shirts, trousers, blazers, and imported garments stored in LocalStorage.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setShowAddDrawer((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-neutral-200 bg-white px-3.5 py-2 text-xs font-semibold text-neutral-800 transition hover:bg-neutral-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200"
          >
            <Plus className="h-4 w-4" />
            {showAddDrawer ? 'Hide Quick Add' : `Add from Library (${nonWardrobeGarments.length})`}
          </button>
          <Link
            to="/import"
            className="inline-flex items-center gap-1.5 rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-violet-700"
          >
            <PlusCircle className="h-4 w-4" />
            Import Product
          </Link>
        </div>
      </div>

      {/* Quick Add Panel */}
      {showAddDrawer && nonWardrobeGarments.length > 0 && (
        <div className="rounded-2xl border border-violet-200 bg-violet-50/40 p-4 dark:border-violet-800/60 dark:bg-violet-950/20">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
              Quick-Add Sample Garments to Wardrobe
            </h3>
            <button
              type="button"
              onClick={() => setShowAddDrawer(false)}
              className="text-xs font-medium text-neutral-500 hover:text-neutral-800 dark:hover:text-neutral-200"
            >
              Done
            </button>
          </div>
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
            {nonWardrobeGarments.slice(0, 9).map((g) => (
              <div
                key={g.id}
                className="flex items-center justify-between gap-2 rounded-xl border border-neutral-200 bg-white p-2.5 dark:border-neutral-800 dark:bg-neutral-900"
              >
                <div className="flex min-w-0 items-center gap-2.5">
                  <img src={g.image} alt={g.name} className="h-10 w-10 rounded-lg bg-neutral-50 object-contain p-0.5" />
                  <div className="min-w-0">
                    <p className="truncate text-xs font-semibold text-neutral-900 dark:text-neutral-100">
                      {g.name}
                    </p>
                    <p className="text-[11px] text-neutral-500">{g.subcategory}</p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => toggleWardrobe(g.id)}
                  className="shrink-0 rounded-lg bg-violet-600 px-2.5 py-1.5 text-[11px] font-semibold text-white hover:bg-violet-700"
                >
                  + Add
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Search & Filter Bar */}
      <div className="flex flex-col gap-3 rounded-2xl border border-neutral-200 bg-white p-4 sm:flex-row sm:items-center sm:justify-between dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex flex-wrap gap-1.5">
          {[
            { id: 'all', label: 'All' },
            { id: 'upper_body', label: 'Upper Body' },
            { id: 'lower_body', label: 'Lower Body' },
            { id: 'outerwear', label: 'Outerwear' },
          ].map((cat) => (
            <button
              key={cat.id}
              type="button"
              onClick={() => setCategoryFilter(cat.id as 'all' | GarmentCategory)}
              className={`rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                categoryFilter === cat.id
                  ? 'bg-neutral-900 text-white dark:bg-neutral-100 dark:text-neutral-900'
                  : 'bg-neutral-100 text-neutral-600 hover:bg-neutral-200/70 dark:bg-neutral-800 dark:text-neutral-300'
              }`}
            >
              {cat.label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative flex-1 sm:w-56 sm:flex-none">
            <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-neutral-400" />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search wardrobe..."
              className="w-full rounded-xl border border-neutral-200 bg-neutral-50 py-1.5 pr-3 pl-9 text-xs text-neutral-900 focus:border-violet-500 focus:bg-white focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
            />
          </div>

          <select
            value={colorFilter}
            onChange={(e) => setColorFilter(e.target.value)}
            className="rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-1.5 text-xs font-medium text-neutral-700 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200"
          >
            <option value="all">All Colors</option>
            {availableColors.map((col) => (
              <option key={col} value={col}>
                {col}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Wardrobe Grid */}
      {filteredWardrobe.length === 0 ? (
        <EmptyState
          icon={Bookmark}
          title="Your filtered wardrobe is empty"
          description="Add garments from the Clothing Library or import a product to populate your personal wardrobe."
          action={
            <Link
              to="/library"
              className="rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-700"
            >
              Browse Clothing Library
            </Link>
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {filteredWardrobe.map((garment) => {
            const isSelected =
              selectedGarments.upperId === garment.id ||
              selectedGarments.lowerId === garment.id ||
              selectedGarments.outerId === garment.id;
            return (
              <GarmentCard
                key={garment.id}
                garment={garment}
                isSelected={isSelected}
                isInWardrobe={true}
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
