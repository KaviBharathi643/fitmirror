import {
  BookmarkPlus,
  Columns3,
  Layers,
  Lock,
  Shirt,
  SlidersHorizontal,
  Trash2,
} from 'lucide-react';
import { Garment, PersonModel } from '@/types';
import { formatCurrency } from '@/utils/format';
import { ImageWithFallback } from '@/components/common/ImageWithFallback';

interface TryOnControlsPanelProps {
  person: PersonModel | null;
  upperGarment: Garment | null;
  lowerGarment: Garment | null;
  outerGarment: Garment | null;
  hasSaveableResult: boolean;
  onClearSlot: (slot: 'upper' | 'lower' | 'outer') => void;
  onOpenSaveModal: () => void;
  onAddAndCompare: () => void;
}

const DEFERRED_CONTROLS = [
  { group: 'Layering Mode', items: ['Shirt Only', 'Shirt + Blazer', 'Shirt + Jacket'] },
  { group: 'Shirt Sleeves & Tucking', items: ['Full / Half / Folded', 'Tucked / Untucked'] },
  { group: 'Blazers & Outerwear State', items: ['Open', 'Closed', 'Buttoned'] },
  { group: 'Trousers & Bottoms', items: ['Tailored Fit', 'Chinos / Denim Swap'] },
];

export function TryOnControlsPanel({
  person,
  upperGarment,
  lowerGarment,
  outerGarment,
  hasSaveableResult,
  onClearSlot,
  onOpenSaveModal,
  onAddAndCompare,
}: TryOnControlsPanelProps) {
  return (
    <div className="flex h-full flex-col gap-4">
      {/* Current V1 Outfit Selection */}
      <div className="rounded-2xl border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-violet-600 dark:text-violet-400" />
            <h3 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
              Selected Outfit Inputs
            </h3>
          </div>
          {upperGarment && (
            <span className="text-sm font-bold text-neutral-900 dark:text-neutral-100">
              {formatCurrency(upperGarment.price)}
            </span>
          )}
        </div>
        <p className="mt-1 text-xs text-neutral-500 dark:text-neutral-400">
          Profile:{' '}
          <strong className="font-medium text-neutral-700 dark:text-neutral-200">
            {person ? person.name : 'None selected'}
          </strong>
        </p>

        {/* Slots */}
        <div className="mt-3 space-y-2">
          {[
            { slot: 'upper' as const, label: 'Upper Body (V1 Active)', item: upperGarment, deferred: false },
            { slot: 'lower' as const, label: 'Lower Body (Coming Post-V1)', item: lowerGarment, deferred: true },
            { slot: 'outer' as const, label: 'Outerwear (Coming Post-V1)', item: outerGarment, deferred: true },
          ].map(({ slot, label, item, deferred }) => (
            <div
              key={slot}
              className={`flex items-center justify-between gap-2.5 rounded-xl border p-2 ${
                deferred
                  ? 'border-dashed border-neutral-200 bg-neutral-50/50 opacity-75 dark:border-neutral-800 dark:bg-neutral-900/40'
                  : 'border-neutral-100 bg-neutral-50/70 dark:border-neutral-800 dark:bg-neutral-800/40'
              }`}
            >
              {item ? (
                <>
                  <div className="flex min-w-0 items-center gap-2.5">
                    <div className="h-10 w-10 shrink-0 overflow-hidden rounded-lg border border-neutral-200 bg-white p-0.5 dark:border-neutral-700 dark:bg-neutral-900">
                      <ImageWithFallback
                        src={item.image}
                        alt={item.name}
                        className="h-full w-full object-contain"
                      />
                    </div>
                    <div className="min-w-0">
                      <span className="block text-[10px] font-medium uppercase tracking-wider text-neutral-400">
                        {label}
                      </span>
                      <p className="truncate text-xs font-semibold text-neutral-900 dark:text-neutral-100">
                        {item.name}
                      </p>
                      <span className="text-[11px] text-neutral-500 dark:text-neutral-400">
                        {item.brand} · {formatCurrency(item.price)}
                      </span>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => onClearSlot(slot)}
                    className="rounded-lg p-1.5 text-neutral-400 transition hover:bg-neutral-200/70 hover:text-rose-600 dark:hover:bg-neutral-700"
                    title={`Remove ${label}`}
                    aria-label={`Remove ${label}`}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </>
              ) : (
                <div className="flex w-full items-center justify-between px-1 py-1.5">
                  <span className="text-xs text-neutral-400">
                    {deferred ? label : 'No upper-body top selected'}
                  </span>
                  <Shirt className="h-3.5 w-3.5 text-neutral-300 dark:text-neutral-600" />
                </div>
              )}
            </div>
          ))}
        </div>

        {/* Save & Compare Actions */}
        <div className="mt-4 grid grid-cols-2 gap-2">
          <button
            type="button"
            disabled={!hasSaveableResult}
            onClick={onOpenSaveModal}
            className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-violet-600 px-3 py-2.5 text-xs font-semibold text-white transition hover:bg-violet-700 disabled:opacity-50"
          >
            <BookmarkPlus className="h-3.5 w-3.5" />
            Save Outfit
          </button>
          <button
            type="button"
            disabled={!hasSaveableResult}
            onClick={onAddAndCompare}
            className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-neutral-200 bg-white px-3 py-2.5 text-xs font-semibold text-neutral-800 transition hover:bg-neutral-50 disabled:opacity-50 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:hover:bg-neutral-800"
          >
            <Columns3 className="h-3.5 w-3.5" />
            Save &amp; Compare
          </button>
        </div>
        {!hasSaveableResult && (
          <p className="mt-2 text-center text-[11px] text-neutral-400">
            Generate a succeeded AI try-on preview first to save or compare.
          </p>
        )}
      </div>

      {/* Deferred Post-V1 Customization Controls */}
      <div className="rounded-2xl border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="mb-3 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <SlidersHorizontal className="h-4 w-4 text-neutral-400" />
            <h3 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
              Advanced Styling Controls
            </h3>
          </div>
          <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-0.5 text-[10px] font-semibold text-amber-800 dark:bg-amber-950/60 dark:text-amber-300">
            <Lock className="h-2.5 w-2.5" />
            Coming Post-V1
          </span>
        </div>

        <p className="mb-3 text-xs text-neutral-500 dark:text-neutral-400">
          V1 focuses strictly on reliable upper-body try-on accuracy. Sleeves, tucking, blazers, trousers,
          and multi-garment layering unlock in Post-V1 releases.
        </p>

        <div className="space-y-3 opacity-60">
          {DEFERRED_CONTROLS.map((section) => (
            <div
              key={section.group}
              className="border-t border-neutral-100 pt-2.5 first:border-t-0 first:pt-0 dark:border-neutral-800"
            >
              <div className="mb-1.5 flex items-center justify-between">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-neutral-500">
                  {section.group}
                </span>
                <span className="text-[10px] font-medium text-amber-700 dark:text-amber-400">
                  Coming Post-V1
                </span>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {section.items.map((lbl) => (
                  <button
                    key={lbl}
                    type="button"
                    disabled
                    aria-disabled="true"
                    className="cursor-not-allowed rounded-lg border border-neutral-200 bg-neutral-100 px-2.5 py-1 text-[11px] font-medium text-neutral-500 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-400"
                  >
                    {lbl}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
