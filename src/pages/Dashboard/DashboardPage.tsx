import { Link, useNavigate } from 'react-router-dom';
import {
  ArrowRight,
  Bookmark,
  CheckCircle2,
  Columns3,
  Layers,
  PlusCircle,
  Shirt,
  Sparkles,
  User,
} from 'lucide-react';
import { useAppStore } from '@/store/useAppStore';
import { SAMPLE_PEOPLE } from '@/data/samplePeople';
import { PREPREPARED_COMPOSITES } from '@/data/sampleOutfits';
import { formatCurrency, formatRelativeTime } from '@/utils/format';
import { PrototypeBadge } from '@/components/common/PrototypeBadge';
import { ImageWithFallback } from '@/components/common/ImageWithFallback';

export function DashboardPage() {
  const navigate = useNavigate();
  const userProfile = useAppStore((s) => s.userProfile);
  const selectedPersonId = useAppStore((s) => s.selectedPersonId);
  const selectedGarments = useAppStore((s) => s.selectedGarments);
  const savedOutfits = useAppStore((s) => s.savedOutfits);
  const wardrobeIds = useAppStore((s) => s.wardrobeIds);
  const recentTryOns = useAppStore((s) => s.recentTryOns);
  const allGarments = useAppStore((s) => s.allGarments);
  const applyPresetLook = useAppStore((s) => s.applyPresetLook);
  const selectGarment = useAppStore((s) => s.selectGarment);
  const setSelectedPerson = useAppStore((s) => s.setSelectedPerson);

  const activePerson =
    SAMPLE_PEOPLE.find((p) => p.id === selectedPersonId) || SAMPLE_PEOPLE[0];

  const recentlySelectedGarments = [
    selectedGarments.upperId,
    selectedGarments.outerId,
    selectedGarments.lowerId,
  ]
    .map((id) => allGarments.find((g) => g.id === id))
    .filter(Boolean) as typeof allGarments;

  const fallbackGarments =
    recentlySelectedGarments.length > 0 ? recentlySelectedGarments : allGarments.slice(0, 3);

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      {/* Welcome Hero Banner */}
      <section className="relative overflow-hidden rounded-3xl border border-neutral-200 bg-white p-6 sm:p-8 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex flex-col justify-between gap-6 lg:flex-row lg:items-center">
          <div className="max-w-2xl">
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <span className="rounded-full bg-violet-50 px-3 py-1 text-xs font-semibold text-violet-700 dark:bg-violet-950/50 dark:text-violet-300">
                FitMirror Studio · Phase 1 Prototype
              </span>
              <PrototypeBadge type="ai_preview" />
            </div>
            <h2 className="text-2xl font-bold tracking-tight text-neutral-900 sm:text-3xl dark:text-neutral-100">
              Welcome back, {userProfile.displayName.split(' ')[0]}
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-neutral-600 dark:text-neutral-300">
              Visualize shirts, tailored blazers, jackets, and trousers on diverse studio models before making a purchase. Switch outfits, customize sleeves and layering, and compare looks side-by-side.
            </p>
            <div className="mt-5 flex flex-wrap items-center gap-3">
              <button
                type="button"
                onClick={() => navigate('/try-on')}
                className="inline-flex items-center gap-2 rounded-xl bg-violet-600 px-5 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-violet-700"
              >
                <Sparkles className="h-4 w-4" />
                Start New Try-On
              </button>
              <Link
                to="/import"
                className="inline-flex items-center gap-2 rounded-xl border border-neutral-200 bg-white px-4 py-3 text-sm font-semibold text-neutral-800 transition hover:bg-neutral-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
              >
                <PlusCircle className="h-4 w-4" />
                Import Product
              </Link>
            </div>
          </div>

          {/* Active Model Quick Card */}
          <div className="flex items-center gap-4 rounded-2xl border border-neutral-200 bg-neutral-50/80 p-4 lg:w-80 dark:border-neutral-800 dark:bg-neutral-800/50">
            <img
              src={activePerson.profileImage}
              alt={activePerson.name}
              className="h-24 w-20 shrink-0 rounded-xl object-cover object-top"
            />
            <div className="min-w-0 flex-1">
              <span className="text-[10px] font-semibold uppercase tracking-wider text-violet-600 dark:text-violet-400">
                Active Studio Model
              </span>
              <h3 className="truncate text-base font-bold text-neutral-900 dark:text-neutral-100">
                {activePerson.name}
              </h3>
              <p className="text-xs text-neutral-500 dark:text-neutral-400">
                {activePerson.bodyType}
              </p>
              <div className="mt-2.5 flex gap-1.5">
                {SAMPLE_PEOPLE.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => setSelectedPerson(p.id)}
                    title={`Switch active model to ${p.name}`}
                    className={`h-6 w-6 overflow-hidden rounded-full border-2 transition ${
                      p.id === activePerson.id
                        ? 'border-violet-600 scale-110'
                        : 'border-white opacity-70 hover:opacity-100 dark:border-neutral-700'
                    }`}
                  >
                    <img
                      src={p.profileImage}
                      alt={p.name}
                      className="h-full w-full object-cover object-top"
                    />
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Metrics & Quick Stats */}
      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Link
          to="/saved-outfits"
          className="rounded-2xl border border-neutral-200 bg-white p-5 transition hover:border-violet-300 hover:shadow-xs dark:border-neutral-800 dark:bg-neutral-900"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-neutral-500 dark:text-neutral-400">
              Saved Outfits
            </span>
            <Layers className="h-4 w-4 text-violet-600 dark:text-violet-400" />
          </div>
          <p className="mt-2 text-2xl font-bold text-neutral-900 dark:text-neutral-100">
            {savedOutfits.length}
          </p>
          <span className="mt-1 block text-xs text-neutral-400">Stored in LocalStorage</span>
        </Link>

        <Link
          to="/wardrobe"
          className="rounded-2xl border border-neutral-200 bg-white p-5 transition hover:border-violet-300 hover:shadow-xs dark:border-neutral-800 dark:bg-neutral-900"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-neutral-500 dark:text-neutral-400">
              My Wardrobe
            </span>
            <Bookmark className="h-4 w-4 text-violet-600 dark:text-violet-400" />
          </div>
          <p className="mt-2 text-2xl font-bold text-neutral-900 dark:text-neutral-100">
            {wardrobeIds.length}
          </p>
          <span className="mt-1 block text-xs text-neutral-400">Curated garments ready</span>
        </Link>

        <Link
          to="/library"
          className="rounded-2xl border border-neutral-200 bg-white p-5 transition hover:border-violet-300 hover:shadow-xs dark:border-neutral-800 dark:bg-neutral-900"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-neutral-500 dark:text-neutral-400">
              Clothing Catalog
            </span>
            <Shirt className="h-4 w-4 text-violet-600 dark:text-violet-400" />
          </div>
          <p className="mt-2 text-2xl font-bold text-neutral-900 dark:text-neutral-100">
            {allGarments.length}
          </p>
          <span className="mt-1 block text-xs text-neutral-400">Shirts, blazers, trousers</span>
        </Link>

        <Link
          to="/profile"
          className="rounded-2xl border border-neutral-200 bg-white p-5 transition hover:border-violet-300 hover:shadow-xs dark:border-neutral-800 dark:bg-neutral-900"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-neutral-500 dark:text-neutral-400">
              Sample Profile
            </span>
            <User className="h-4 w-4 text-violet-600 dark:text-violet-400" />
          </div>
          <p className="mt-2 truncate text-lg font-bold text-neutral-900 dark:text-neutral-100">
            {userProfile.displayName}
          </p>
          <span className="mt-1 block text-xs text-neutral-400">
            {userProfile.preferredStyles.slice(0, 2).join(' · ')}
          </span>
        </Link>
      </section>

      {/* Main Content Split: Recently Tried Outfits + Getting Started & Shortcuts */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Recently Tried Outfits */}
        <section className="space-y-4 rounded-2xl border border-neutral-200 bg-white p-5 lg:col-span-2 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-base font-semibold text-neutral-900 dark:text-neutral-100">
                Recently Tried Outfits
              </h3>
              <p className="text-xs text-neutral-500 dark:text-neutral-400">
                Jump back into any recent session or studio lookbook preset.
              </p>
            </div>
            <Link
              to="/try-on"
              className="inline-flex items-center gap-1 text-xs font-semibold text-violet-600 hover:text-violet-700 dark:text-violet-400"
            >
              Open Studio <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            {(recentTryOns.length > 0 ? recentTryOns.slice(0, 3) : PREPREPARED_COMPOSITES.slice(0, 3)).map(
              (entry) => {
                const person = SAMPLE_PEOPLE.find((p) => p.id === entry.personId);
                return (
                  <button
                    key={entry.id}
                    type="button"
                    onClick={() => {
                      applyPresetLook(entry.personId, entry.garmentIds, entry.customization);
                      navigate('/try-on');
                    }}
                    className="group overflow-hidden rounded-2xl border border-neutral-200 bg-neutral-50/50 text-left transition hover:border-violet-400 hover:shadow-sm dark:border-neutral-800 dark:bg-neutral-800/40"
                  >
                    <div className="aspect-[3/4] overflow-hidden bg-neutral-100 dark:bg-neutral-800">
                      <ImageWithFallback
                        src={entry.previewImage}
                        alt={entry.label}
                        className="h-full w-full object-cover object-top transition duration-300 group-hover:scale-[1.03]"
                      />
                    </div>
                    <div className="p-3">
                      <p className="truncate text-xs font-semibold text-neutral-900 dark:text-neutral-100">
                        {entry.label}
                      </p>
                      <div className="mt-1 flex items-center justify-between text-[11px] text-neutral-500 dark:text-neutral-400">
                        <span>{person?.name.split(' ')[0]}</span>
                        {'timestamp' in entry && typeof entry.timestamp === 'string' && (
                          <span>{formatRelativeTime(entry.timestamp)}</span>
                        )}
                      </div>
                    </div>
                  </button>
                );
              }
            )}
          </div>
        </section>

        {/* Getting Started Guide & Feature Shortcuts */}
        <section className="flex flex-col justify-between gap-5 rounded-2xl border border-neutral-200 bg-white p-5 dark:border-neutral-800 dark:bg-neutral-900">
          <div>
            <h3 className="text-base font-semibold text-neutral-900 dark:text-neutral-100">
              Getting Started Guide
            </h3>
            <p className="mt-0.5 text-xs text-neutral-500 dark:text-neutral-400">
              Explore FitMirror&apos;s Phase 1 interactive workflow.
            </p>

            <ol className="mt-4 space-y-3">
              {[
                {
                  title: '1. Choose a Sample Model',
                  desc: 'Pick from 4 diverse studio fashion models with unique proportions.',
                },
                {
                  title: '2. Mix Garments & Customize Fit',
                  desc: 'Toggle sleeves (full/half/folded), tuck state, blazer buttons, and layers.',
                },
                {
                  title: '3. Save & Compare Combinations',
                  desc: 'Persist favorite outfits locally and evaluate up to 3 looks side-by-side.',
                },
              ].map((step) => (
                <li key={step.title} className="flex items-start gap-2.5">
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-violet-600 dark:text-violet-400" />
                  <div>
                    <p className="text-xs font-semibold text-neutral-900 dark:text-neutral-100">
                      {step.title}
                    </p>
                    <p className="text-[11px] text-neutral-500 dark:text-neutral-400">{step.desc}</p>
                  </div>
                </li>
              ))}
            </ol>
          </div>

          <div className="border-t border-neutral-100 pt-4 dark:border-neutral-800">
            <span className="mb-2.5 block text-[11px] font-semibold uppercase tracking-wider text-neutral-400">
              Feature Shortcuts
            </span>
            <div className="grid grid-cols-2 gap-2">
              <Link
                to="/try-on"
                className="flex items-center gap-2 rounded-xl border border-neutral-200 p-2.5 text-xs font-semibold text-neutral-800 transition hover:border-violet-400 hover:text-violet-700 dark:border-neutral-700 dark:text-neutral-200"
              >
                <Sparkles className="h-3.5 w-3.5 text-violet-600" />
                Try-On Studio
              </Link>
              <Link
                to="/compare"
                className="flex items-center gap-2 rounded-xl border border-neutral-200 p-2.5 text-xs font-semibold text-neutral-800 transition hover:border-violet-400 hover:text-violet-700 dark:border-neutral-700 dark:text-neutral-200"
              >
                <Columns3 className="h-3.5 w-3.5 text-violet-600" />
                Compare Looks
              </Link>
              <Link
                to="/import"
                className="flex items-center gap-2 rounded-xl border border-neutral-200 p-2.5 text-xs font-semibold text-neutral-800 transition hover:border-violet-400 hover:text-violet-700 dark:border-neutral-700 dark:text-neutral-200"
              >
                <PlusCircle className="h-3.5 w-3.5 text-violet-600" />
                Import URL
              </Link>
              <Link
                to="/wardrobe"
                className="flex items-center gap-2 rounded-xl border border-neutral-200 p-2.5 text-xs font-semibold text-neutral-800 transition hover:border-violet-400 hover:text-violet-700 dark:border-neutral-700 dark:text-neutral-200"
              >
                <Bookmark className="h-3.5 w-3.5 text-violet-600" />
                My Wardrobe
              </Link>
            </div>
          </div>
        </section>
      </div>

      {/* Quick Access Categories & Recently Selected Garments */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Quick Access Categories */}
        <section className="rounded-2xl border border-neutral-200 bg-white p-5 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-base font-semibold text-neutral-900 dark:text-neutral-100">
              Quick Access Categories
            </h3>
            <Link
              to="/library"
              className="text-xs font-semibold text-violet-600 hover:underline dark:text-violet-400"
            >
              Browse All
            </Link>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            {[
              {
                title: 'Upper Body',
                subtitle: 'Formal, casual shirts, tees, polos & sweats',
                count: allGarments.filter((g) => g.category === 'upper_body').length,
              },
              {
                title: 'Lower Body',
                subtitle: 'Formal trousers, selvedge jeans & chinos',
                count: allGarments.filter((g) => g.category === 'lower_body').length,
              },
              {
                title: 'Outerwear',
                subtitle: 'Tailored blazers, casual blazers & jackets',
                count: allGarments.filter((g) => g.category === 'outerwear').length,
              },
            ].map((cat) => (
              <Link
                key={cat.title}
                to="/library"
                className="rounded-xl border border-neutral-200 bg-neutral-50/70 p-4 transition hover:border-violet-400 hover:bg-violet-50/30 dark:border-neutral-800 dark:bg-neutral-800/40"
              >
                <span className="text-xs font-bold text-violet-600 dark:text-violet-400">
                  {cat.count} Items
                </span>
                <h4 className="mt-1 text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                  {cat.title}
                </h4>
                <p className="mt-1 text-[11px] text-neutral-500 dark:text-neutral-400">
                  {cat.subtitle}
                </p>
              </Link>
            ))}
          </div>
        </section>

        {/* Recently Selected Garments */}
        <section className="rounded-2xl border border-neutral-200 bg-white p-5 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-base font-semibold text-neutral-900 dark:text-neutral-100">
              Recently Selected Garments
            </h3>
            <Link
              to="/try-on"
              className="text-xs font-semibold text-violet-600 hover:underline dark:text-violet-400"
            >
              Adjust Outfit
            </Link>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            {fallbackGarments.map((g) => (
              <button
                key={g.id}
                type="button"
                onClick={() => {
                  selectGarment(g);
                  navigate('/try-on');
                }}
                className="flex flex-col rounded-xl border border-neutral-200 bg-neutral-50/60 p-3 text-left transition hover:border-violet-400 dark:border-neutral-800 dark:bg-neutral-800/40"
              >
                <img
                  src={g.image}
                  alt={g.name}
                  className="mb-2 h-24 w-full rounded-lg bg-white object-contain p-2 dark:bg-neutral-900"
                />
                <span className="truncate text-xs font-semibold text-neutral-900 dark:text-neutral-100">
                  {g.name}
                </span>
                <span className="mt-0.5 text-[11px] text-neutral-500 dark:text-neutral-400">
                  {g.subcategory} · {formatCurrency(g.price)}
                </span>
              </button>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}
