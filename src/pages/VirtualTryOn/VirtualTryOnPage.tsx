import React, { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Search, Sparkles, User } from 'lucide-react';
import { Garment, GarmentCategory, PersonModel } from '@/types';
import { useAppStore } from '@/store/useAppStore';
import { SAMPLE_PEOPLE } from '@/data/samplePeople';
import { PersonSelector } from '@/components/person/PersonSelector';
import { GarmentCard } from '@/components/garments/GarmentCard';
import { GarmentDetailModal } from '@/components/garments/GarmentDetailModal';
import { TryOnCanvas } from '@/components/tryon/TryOnCanvas';
import { TryOnControlsPanel } from '@/components/tryon/TryOnControlsPanel';
import { Modal } from '@/components/common/Modal';
import { PrototypeBadge } from '@/components/common/PrototypeBadge';

type MobileTab = 'catalog' | 'preview' | 'customize';

export function VirtualTryOnPage() {
  const navigate = useNavigate();

  const selectedPersonId = useAppStore((s) => s.selectedPersonId);
  const selectedGarments = useAppStore((s) => s.selectedGarments);
  const customization = useAppStore((s) => s.customization);
  const wardrobeIds = useAppStore((s) => s.wardrobeIds);
  const tryOnResult = useAppStore((s) => s.tryOnResult);
  const isRenderingTryOn = useAppStore((s) => s.isRenderingTryOn);
  const allGarments = useAppStore((s) => s.allGarments);

  const setSelectedPerson = useAppStore((s) => s.setSelectedPerson);
  const selectGarment = useAppStore((s) => s.selectGarment);
  const clearGarmentSlot = useAppStore((s) => s.clearGarmentSlot);
  const updateCustomization = useAppStore((s) => s.updateCustomization);
  const applyPresetLook = useAppStore((s) => s.applyPresetLook);
  const resetOutfit = useAppStore((s) => s.resetOutfit);
  const toggleWardrobe = useAppStore((s) => s.toggleWardrobe);
  const saveCurrentOutfit = useAppStore((s) => s.saveCurrentOutfit);
  const addToCompare = useAppStore((s) => s.addToCompare);
  const runSimulatedTryOn = useAppStore((s) => s.runSimulatedTryOn);

  const [mobileTab, setMobileTab] = useState<MobileTab>('preview');
  const [categoryTab, setCategoryTab] = useState<'all' | GarmentCategory>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [detailGarment, setDetailGarment] = useState<Garment | null>(null);
  const [inspectPerson, setInspectPerson] = useState<PersonModel | null>(null);
  const [saveModalOpen, setSaveModalOpen] = useState(false);
  const [outfitName, setOutfitName] = useState('');
  const [outfitNotes, setOutfitNotes] = useState('');
  const [saveBanner, setSaveBanner] = useState<string | null>(null);

  useEffect(() => {
    if (!tryOnResult) {
      void runSimulatedTryOn();
    }
  }, [tryOnResult, runSimulatedTryOn]);

  const activePerson = useMemo(
    () => SAMPLE_PEOPLE.find((p) => p.id === selectedPersonId) || SAMPLE_PEOPLE[0],
    [selectedPersonId]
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

  const handleOpenSaveModal = () => {
    const suggested =
      [activePerson.name.split(' ')[0], outerGarment?.color || upperGarment?.color, 'Look']
        .filter(Boolean)
        .join(' ');
    setOutfitName(suggested);
    setOutfitNotes('');
    setSaveModalOpen(true);
  };

  const handleConfirmSave = (e: React.FormEvent) => {
    e.preventDefault();
    const saved = saveCurrentOutfit(outfitName, outfitNotes);
    setSaveModalOpen(false);
    setSaveBanner(`Saved "${saved.name}" to Saved Outfits`);
    setTimeout(() => setSaveBanner(null), 3500);
  };

  const handleAddAndCompare = () => {
    const autoName = `${activePerson.name.split(' ')[0]} ${
      outerGarment?.subcategory || upperGarment?.subcategory || 'Studio'
    } Look`;
    const saved = saveCurrentOutfit(autoName, 'Added from Virtual Try-On workspace');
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

      {/* Mobile / Tablet Tab Switcher */}
      <div className="grid grid-cols-3 gap-1.5 rounded-2xl border border-neutral-200 bg-white p-1.5 xl:hidden dark:border-neutral-800 dark:bg-neutral-900">
        {(
          [
            { id: 'catalog', label: '1. Model & Clothes' },
            { id: 'preview', label: '2. Studio Preview' },
            { id: 'customize', label: '3. Customize & Save' },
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

      {/* 3-Column Fitting Room Layout */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        {/* LEFT PANEL: Model Selector + Clothing Library */}
        <section
          className={`flex flex-col gap-4 xl:col-span-3 ${
            mobileTab === 'catalog' ? 'block' : 'hidden xl:flex'
          }`}
        >
          {/* Person Selector */}
          <div className="rounded-2xl border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
            <div className="mb-2.5 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <User className="h-4 w-4 text-violet-600 dark:text-violet-400" />
                <h2 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                  Sample Model
                </h2>
              </div>
              <button
                type="button"
                onClick={() => setInspectPerson(activePerson)}
                className="text-[11px] font-medium text-violet-600 hover:underline dark:text-violet-400"
              >
                Model Info
              </button>
            </div>
            <PersonSelector
              people={SAMPLE_PEOPLE}
              selectedPersonId={selectedPersonId}
              onSelect={setSelectedPerson}
              variant="compact"
            />
            <div className="mt-2.5">
              <PrototypeBadge type="person_processing" />
            </div>
          </div>

          {/* Clothing Selector */}
          <div className="flex flex-1 flex-col rounded-2xl border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                Garments ({filteredGarments.length})
              </h2>
              <PrototypeBadge type="garment_detection" />
            </div>

            <div className="relative mb-2.5">
              <Search className="pointer-events-none absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-neutral-400" />
              <input
                type="search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search shirts, blazers, trousers..."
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
                  />
                );
              })}
            </div>
          </div>
        </section>

        {/* CENTER PANEL: Model Preview Canvas */}
        <section
          className={`xl:col-span-5 ${mobileTab === 'preview' ? 'block' : 'hidden xl:block'}`}
        >
          <TryOnCanvas
            person={activePerson}
            upperGarment={upperGarment}
            lowerGarment={lowerGarment}
            outerGarment={outerGarment}
            customization={customization}
            tryOnResult={tryOnResult}
            isRendering={isRenderingTryOn}
            onResetOutfit={resetOutfit}
            onApplyPreset={(preset) =>
              applyPresetLook(preset.personId, preset.garmentIds, preset.customization)
            }
          />
        </section>

        {/* RIGHT PANEL: Outfit Summary & Customization */}
        <section
          className={`xl:col-span-4 ${mobileTab === 'customize' ? 'block' : 'hidden xl:block'}`}
        >
          <TryOnControlsPanel
            person={activePerson}
            upperGarment={upperGarment}
            lowerGarment={lowerGarment}
            outerGarment={outerGarment}
            customization={customization}
            onUpdateCustomization={updateCustomization}
            onClearSlot={clearGarmentSlot}
            onOpenSaveModal={handleOpenSaveModal}
            onAddAndCompare={handleAddAndCompare}
          />
        </section>
      </div>

      {/* Save Outfit Modal */}
      <Modal
        open={saveModalOpen}
        onClose={() => setSaveModalOpen(false)}
        title="Save Outfit Combination"
        subtitle="Persisted in browser LocalStorage for quick reopening or comparison."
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
              placeholder="e.g. Friday Client Meeting Look"
              className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm text-neutral-900 focus:border-violet-500 focus:bg-white focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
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
              placeholder="Sleeve length, occasion, or fit preference..."
              className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm text-neutral-900 focus:border-violet-500 focus:bg-white focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
            />
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setSaveModalOpen(false)}
              className="rounded-xl border border-neutral-200 px-4 py-2 text-xs font-semibold text-neutral-700 dark:border-neutral-700 dark:text-neutral-300"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="inline-flex items-center gap-1.5 rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-700"
            >
              <Sparkles className="h-3.5 w-3.5" />
              Save Outfit
            </button>
          </div>
        </form>
      </Modal>

      {/* Garment Detail Modal */}
      <GarmentDetailModal
        garment={detailGarment}
        open={Boolean(detailGarment)}
        onClose={() => setDetailGarment(null)}
        isInWardrobe={detailGarment ? wardrobeIds.includes(detailGarment.id) : false}
        onToggleWardrobe={toggleWardrobe}
        onTryOn={selectGarment}
      />

      {/* Sample Model Detail Modal */}
      <Modal
        open={Boolean(inspectPerson)}
        onClose={() => setInspectPerson(null)}
        title={inspectPerson?.name || 'Sample Model'}
        subtitle="Built-in studio sample model (not AI-generated)"
        maxWidthClass="max-w-lg"
      >
        {inspectPerson && (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <img
              src={inspectPerson.fullBodyImage}
              alt={inspectPerson.name}
              className="aspect-[3/4] w-full rounded-xl object-cover object-top"
            />
            <div className="space-y-3 text-xs">
              <p className="text-sm leading-relaxed text-neutral-600 dark:text-neutral-300">
                {inspectPerson.description}
              </p>
              <div className="space-y-1.5 rounded-xl bg-neutral-50 p-3 dark:bg-neutral-800">
                <div>
                  <span className="text-neutral-400">Body Proportions:</span>{' '}
                  <strong className="text-neutral-800 dark:text-neutral-200">
                    {inspectPerson.bodyType}
                  </strong>
                </div>
                <div>
                  <span className="text-neutral-400">Height:</span>{' '}
                  <strong className="text-neutral-800 dark:text-neutral-200">
                    {inspectPerson.heightCm} cm
                  </strong>
                </div>
                <div>
                  <span className="text-neutral-400">Skin Tone:</span>{' '}
                  <strong className="text-neutral-800 dark:text-neutral-200">
                    {inspectPerson.skinTone}
                  </strong>
                </div>
                <div>
                  <span className="text-neutral-400">Hairstyle:</span>{' '}
                  <strong className="text-neutral-800 dark:text-neutral-200">
                    {inspectPerson.hairStyle}
                  </strong>
                </div>
                <div>
                  <span className="text-neutral-400">Chest / Waist / Shoulder:</span>{' '}
                  <strong className="text-neutral-800 dark:text-neutral-200">
                    {inspectPerson.measurements.chest} / {inspectPerson.measurements.waist} /{' '}
                    {inspectPerson.measurements.shoulder}
                  </strong>
                </div>
              </div>
              <PrototypeBadge type="person_processing" />
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
