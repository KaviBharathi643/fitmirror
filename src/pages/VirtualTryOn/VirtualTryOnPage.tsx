import React, { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { AlertCircle, Search, Sparkles, User } from 'lucide-react';
import { Garment, GarmentCategory } from '@/types';
import { useAppStore } from '@/store/useAppStore';
import { PersonSelector } from '@/components/person/PersonSelector';
import { GarmentCard } from '@/components/garments/GarmentCard';
import { GarmentDetailModal } from '@/components/garments/GarmentDetailModal';
import { TryOnCanvas } from '@/components/tryon/TryOnCanvas';
import { TryOnControlsPanel } from '@/components/tryon/TryOnControlsPanel';
import { Modal } from '@/components/common/Modal';

type MobileTab = 'catalog' | 'preview' | 'customize';

const IN_PROGRESS_STATUSES = new Set(['queued', 'processing', 'retrying', 'moderating']);

export function VirtualTryOnPage() {
  const navigate = useNavigate();

  const profiles = useAppStore((s) => s.profiles);
  const selectedPersonId = useAppStore((s) => s.selectedPersonId);
  const selectedGarments = useAppStore((s) => s.selectedGarments);
  const wardrobeIds = useAppStore((s) => s.wardrobeIds);
  const allGarments = useAppStore((s) => s.allGarments);
  const activeTryOnJob = useAppStore((s) => s.activeTryOnJob);
  const isSubmittingTryOn = useAppStore((s) => s.isSubmittingTryOn);
  const tryOnError = useAppStore((s) => s.tryOnError);

  const setSelectedPerson = useAppStore((s) => s.setSelectedPerson);
  const selectGarment = useAppStore((s) => s.selectGarment);
  const clearGarmentSlot = useAppStore((s) => s.clearGarmentSlot);
  const toggleWardrobe = useAppStore((s) => s.toggleWardrobe);
  const refreshGarmentById = useAppStore((s) => s.refreshGarmentById);
  const startTryOnJob = useAppStore((s) => s.startTryOnJob);
  const pollTryOnJob = useAppStore((s) => s.pollTryOnJob);
  const regenerateTryOnJob = useAppStore((s) => s.regenerateTryOnJob);
  const cancelTryOnJob = useAppStore((s) => s.cancelTryOnJob);
  const refreshTryOnResultUrl = useAppStore((s) => s.refreshTryOnResultUrl);
  const saveResultAsOutfit = useAppStore((s) => s.saveResultAsOutfit);
  const addToCompare = useAppStore((s) => s.addToCompare);

  const [mobileTab, setMobileTab] = useState<MobileTab>('preview');
  const [categoryTab, setCategoryTab] = useState<'all' | GarmentCategory>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [detailGarment, setDetailGarment] = useState<Garment | null>(null);
  const [saveModalOpen, setSaveModalOpen] = useState(false);
  const [outfitName, setOutfitName] = useState('');
  const [outfitNotes, setOutfitNotes] = useState('');
  const [savingOutfit, setSavingOutfit] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveBanner, setSaveBanner] = useState<string | null>(null);

  // Poll active background tryon job while running
  useEffect(() => {
    if (!activeTryOnJob || !IN_PROGRESS_STATUSES.has(activeTryOnJob.status)) return;
    const timer = window.setInterval(() => {
      void pollTryOnJob(activeTryOnJob.job_id);
    }, 1500);
    return () => window.clearInterval(timer);
  }, [activeTryOnJob, pollTryOnJob]);

  const activePerson = useMemo(
    () => profiles.find((p) => p.id === selectedPersonId) || profiles[0] || null,
    [profiles, selectedPersonId]
  );

  const upperGarment = useMemo(
    () => allGarments.find((g) => g.id === selectedGarments.upperId) || null,
    [allGarments, selectedGarments.upperId]
  );
  const lowerGarment = useMemo(
    () => allGarments.find((g) => g.id === selectedGarments.lowerId) || null,
    [allGarments, selectedGarments.lowerId]
  );
  const outerGarment = useMemo(
    () => allGarments.find((g) => g.id === selectedGarments.outerId) || null,
    [allGarments, selectedGarments.outerId]
  );

  const filteredGarments = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return allGarments.filter((g) => {
      if (categoryTab !== 'all' && g.category !== categoryTab) return false;
      if (q) {
        const hay = `${g.name} ${g.brand} ${g.color} ${g.subcategory}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [allGarments, categoryTab, searchQuery]);

  const blockingReason = useMemo(() => {
    if (!activePerson) return 'Create or select a personal profile in My Profile first.';
    if (activePerson.validationStatus !== 'ready') {
      return `Selected profile "${activePerson.name}" has status "${activePerson.validationStatus}" (requires validated "ready" representation).`;
    }
    if (!upperGarment) return 'Select an eligible V1 upper-body garment.';
    if (!upperGarment.isTryonSupported || upperGarment.extractionStatus !== 'ready') {
      return `Garment "${upperGarment.name}" is ${
        upperGarment.extractionStatus !== 'ready'
          ? `still "${upperGarment.extractionStatus}"`
          : 'unavailable for V1 virtual try-on'
      }.`;
    }
    return null;
  }, [activePerson, upperGarment]);

  const canGenerate = blockingReason === null;
  const succeededResultId =
    activeTryOnJob?.status === 'succeeded' ? activeTryOnJob.result?.id || null : null;

  const handleOpenSaveModal = () => {
    const suggested = [
      activePerson?.name.split(' ')[0],
      upperGarment?.color,
      upperGarment?.subcategory,
    ]
      .filter(Boolean)
      .join(' ');
    setOutfitName(suggested || 'My Look');
    setOutfitNotes('');
    setSaveError(null);
    setSaveModalOpen(true);
  };

  const handleConfirmSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!succeededResultId) return;
    setSavingOutfit(true);
    setSaveError(null);
    try {
      const saved = await saveResultAsOutfit(succeededResultId, outfitName, outfitNotes);
      setSaveModalOpen(false);
      setSaveBanner(`Saved "${saved.name}" permanently to Saved Outfits.`);
      setTimeout(() => setSaveBanner(null), 4000);
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : 'Failed to save outfit.');
    } finally {
      setSavingOutfit(false);
    }
  };

  const handleAddAndCompare = async () => {
    if (!succeededResultId) return;
    const autoName = `${activePerson?.name.split(' ')[0] || 'Look'} ${
      upperGarment?.subcategory || 'Outfit'
    }`;
    const saved = await saveResultAsOutfit(succeededResultId, autoName, 'Saved for side-by-side comparison');
    addToCompare(saved.id);
    navigate('/compare');
  };

  return (
    <div className="mx-auto max-w-[1440px] space-y-4">
      {saveBanner && (
        <div className="flex items-center justify-between rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200">
          <span>{saveBanner}</span>
          <button
            type="button"
            onClick={() => navigate('/saved-outfits')}
            className="underline hover:no-underline"
          >
            View Saved Outfits
          </button>
        </div>
      )}

      {/* Mobile Tab Switcher */}
      <div className="grid grid-cols-3 gap-1.5 rounded-2xl border border-neutral-200 bg-white p-1.5 xl:hidden dark:border-neutral-800 dark:bg-neutral-900">
        {(
          [
            { id: 'catalog', label: '1. Model & Tops' },
            { id: 'preview', label: '2. AI Studio' },
            { id: 'customize', label: '3. Outfit & Save' },
          ] as Array<{ id: MobileTab; label: string }>
        ).map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => setMobileTab(tab.id)}
            className={`rounded-xl px-2 py-2 text-xs font-semibold transition ${
              mobileTab === tab.id
                ? 'bg-violet-600 text-white'
                : 'text-neutral-600 hover:bg-neutral-100 dark:text-neutral-300 dark:hover:bg-neutral-800'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* 3-Column Fitting Room */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        {/* LEFT: Profile & Garment Picker */}
        <section
          className={`flex flex-col gap-4 xl:col-span-3 ${
            mobileTab === 'catalog' ? 'block' : 'hidden xl:flex'
          }`}
        >
          <div className="rounded-2xl border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
            <div className="mb-2.5 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <User className="h-4 w-4 text-violet-600 dark:text-violet-400" />
                <h2 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                  Person Profile
                </h2>
              </div>
              <Link
                to="/profile"
                className="text-[11px] font-medium text-violet-600 hover:underline dark:text-violet-400"
              >
                Manage / Upload
              </Link>
            </div>
            <PersonSelector
              people={profiles}
              selectedPersonId={selectedPersonId}
              onSelect={setSelectedPerson}
              variant="compact"
            />
            {activePerson && activePerson.validationStatus !== 'ready' && (
              <p className="mt-2.5 flex items-start gap-1.5 rounded-xl bg-amber-50 p-2 text-[11px] text-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
                <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>
                  This profile is not yet validated (`{activePerson.validationStatus}`). Upload a portrait in{' '}
                  <Link to="/profile" className="underline">
                    My Profile
                  </Link>
                  .
                </span>
              </p>
            )}
          </div>

          <div className="flex flex-1 flex-col rounded-2xl border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                Garments ({filteredGarments.length})
              </h2>
            </div>

            <div className="relative mb-2.5">
              <Search className="pointer-events-none absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-neutral-400" />
              <input
                type="search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search garments..."
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 py-1.5 pr-3 pl-8 text-xs text-neutral-900 focus:border-violet-500 focus:bg-white focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
              />
            </div>

            <div className="mb-3 grid grid-cols-4 gap-1">
              {(
                [
                  { id: 'all', label: 'All' },
                  { id: 'upper_body', label: 'Tops' },
                  { id: 'lower_body', label: 'Bottoms' },
                  { id: 'outerwear', label: 'Outer' },
                ] as Array<{ id: 'all' | GarmentCategory; label: string }>
              ).map((cat) => (
                <button
                  key={cat.id}
                  type="button"
                  onClick={() => setCategoryTab(cat.id)}
                  className={`rounded-lg py-1.5 text-[11px] font-semibold transition ${
                    categoryTab === cat.id
                      ? 'bg-neutral-900 text-white dark:bg-neutral-100 dark:text-neutral-900'
                      : 'bg-neutral-100 text-neutral-600 hover:bg-neutral-200/70 dark:bg-neutral-800 dark:text-neutral-300'
                  }`}
                >
                  {cat.label}
                </button>
              ))}
            </div>

            <div className="max-h-[460px] space-y-2 overflow-y-auto pr-1">
              {filteredGarments.map((garment) => {
                const isSelected =
                  selectedGarments.upperId === garment.id ||
                  selectedGarments.lowerId === garment.id ||
                  selectedGarments.outerId === garment.id;
                return (
                  <GarmentCard
                    key={garment.id}
                    garment={garment}
                    compact
                    isSelected={isSelected}
                    onSelect={(g) => {
                      selectGarment(g);
                      setMobileTab('preview');
                    }}
                    onViewDetails={setDetailGarment}
                    onRefreshImage={async (id) => {
                      const fresh = await refreshGarmentById(id);
                      return fresh?.image || null;
                    }}
                  />
                );
              })}
            </div>
          </div>
        </section>

        {/* CENTER: AI Try-On Canvas */}
        <section
          className={`xl:col-span-5 ${mobileTab === 'preview' ? 'block' : 'hidden xl:block'}`}
        >
          <TryOnCanvas
            person={activePerson}
            upperGarment={upperGarment}
            activeJob={activeTryOnJob}
            isSubmitting={isSubmittingTryOn}
            errorMsg={tryOnError}
            canGenerate={canGenerate}
            blockingReason={blockingReason}
            onGenerate={() => void startTryOnJob()}
            onRegenerate={(id) => void regenerateTryOnJob(id)}
            onCancel={(id) => void cancelTryOnJob(id)}
            onRefreshResultUrl={refreshTryOnResultUrl}
          />
        </section>

        {/* RIGHT: Outfit Summary & Coming Post-V1 Controls */}
        <section
          className={`xl:col-span-4 ${mobileTab === 'customize' ? 'block' : 'hidden xl:block'}`}
        >
          <TryOnControlsPanel
            person={activePerson}
            upperGarment={upperGarment}
            lowerGarment={lowerGarment}
            outerGarment={outerGarment}
            hasSaveableResult={Boolean(succeededResultId)}
            onClearSlot={clearGarmentSlot}
            onOpenSaveModal={handleOpenSaveModal}
            onAddAndCompare={() => void handleAddAndCompare()}
          />
        </section>
      </div>

      {/* Save Outfit Modal */}
      <Modal
        open={saveModalOpen}
        onClose={() => !savingOutfit && setSaveModalOpen(false)}
        title="Save Try-On Result as Outfit"
        subtitle="Promotes this unsaved preview permanently into private S3 storage."
        maxWidthClass="max-w-md"
      >
        <form onSubmit={handleConfirmSave} className="space-y-4">
          <div>
            <label className="mb-1.5 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
              Outfit Name
            </label>
            <input
              type="text"
              required
              value={outfitName}
              onChange={(e) => setOutfitName(e.target.value)}
              placeholder="e.g. Friday Oxford Look"
              className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm text-neutral-900 focus:border-violet-500 focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
            />
          </div>
          <div>
            <label className="mb-1.5 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
              Styling Notes (Optional)
            </label>
            <textarea
              rows={2}
              value={outfitNotes}
              onChange={(e) => setOutfitNotes(e.target.value)}
              placeholder="Fit observations, occasion..."
              className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm text-neutral-900 focus:border-violet-500 focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
            />
          </div>
          {saveError && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {saveError}
            </div>
          )}
          <div className="flex justify-end gap-2">
            <button
              type="button"
              disabled={savingOutfit}
              onClick={() => setSaveModalOpen(false)}
              className="rounded-xl border border-neutral-200 px-4 py-2 text-xs font-semibold text-neutral-700 dark:border-neutral-700 dark:text-neutral-300"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={savingOutfit}
              className="inline-flex items-center gap-1.5 rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-700 disabled:opacity-50"
            >
              <Sparkles className="h-3.5 w-3.5" />
              {savingOutfit ? 'Saving...' : 'Save Outfit'}
            </button>
          </div>
        </form>
      </Modal>

      <GarmentDetailModal
        garment={detailGarment}
        open={Boolean(detailGarment)}
        onClose={() => setDetailGarment(null)}
        isInWardrobe={detailGarment ? wardrobeIds.includes(detailGarment.id) : false}
        onToggleWardrobe={(id) => void toggleWardrobe(id)}
        onTryOn={selectGarment}
      />
    </div>
  );
}
