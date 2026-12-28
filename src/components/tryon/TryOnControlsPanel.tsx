import {
  BookmarkPlus,
  Columns3,
  Layers,
  Shirt,
  SlidersHorizontal,
  Trash2,
} from 'lucide-react';
import {
  BlazerStateSetting,
  Garment,
  LayerModeSetting,
  OutfitCustomization,
  PersonModel,
  ShirtSleeveSetting,
  ShirtTuckSetting,
  TrouserStyleSetting,
} from '@/types';
import { formatCurrency } from '@/utils/format';
import { PrototypeBadge } from '@/components/common/PrototypeBadge';
import { ImageWithFallback } from '@/components/common/ImageWithFallback';

interface TryOnControlsPanelProps {
  person: PersonModel;
  upperGarment: Garment | null;
  lowerGarment: Garment | null;
  outerGarment: Garment | null;
  customization: OutfitCustomization;
  onUpdateCustomization: (partial: Partial<OutfitCustomization>) => void;
  onClearSlot: (slot: 'upper' | 'lower' | 'outer') => void;
  onOpenSaveModal: () => void;
  onAddAndCompare: () => void;
}

const TROUSER_COLOR_SWATCHES = [
  { label: 'Original', value: null, hex: 'transparent' },
  { label: 'Charcoal', value: '#334155', hex: '#334155' },
  { label: 'Midnight', value: '#18181B', hex: '#18181B' },
  { label: 'Camel', value: '#C8B08E', hex: '#C8B08E' },
  { label: 'Olive', value: '#4B5842', hex: '#4B5842' },
  { label: 'Stone', value: '#D8D4CC', hex: '#D8D4CC' },
];

export function TryOnControlsPanel({
  person,
  upperGarment,
  lowerGarment,
  outerGarment,
  customization,
  onUpdateCustomization,
  onClearSlot,
  onOpenSaveModal,
  onAddAndCompare,
}: TryOnControlsPanelProps) {
  const showOuter = customization.layerMode !== 'shirt_only' && outerGarment;
  const totalLookPrice =
    (upperGarment?.price || 0) +
    (lowerGarment?.price || 0) +
    (showOuter ? outerGarment?.price || 0 : 0);

  return (
    <div className="flex h-full flex-col gap-4">
      {/* Current Outfit Summary */}
      <div className="rounded-2xl border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-violet-600 dark:text-violet-400" />
            <h3 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
              Current Outfit
            </h3>
          </div>
          <span className="text-sm font-bold text-neutral-900 dark:text-neutral-100">
            {formatCurrency(totalLookPrice)}
          </span>
        </div>
        <p className="mt-1 text-xs text-neutral-500 dark:text-neutral-400">
          Model: <strong className="font-medium text-neutral-700 dark:text-neutral-200">{person.name}</strong>
        </p>

        {/* Selected Garments Slots */}
        <div className="mt-3 space-y-2">
          {[
            { slot: 'upper' as const, label: 'Upper Body', item: upperGarment },
            { slot: 'lower' as const, label: 'Lower Body', item: lowerGarment },
            {
              slot: 'outer' as const,
              label:
                customization.layerMode === 'shirt_only'
                  ? 'Outerwear (Hidden by Layer Mode)'
                  : 'Outerwear',
              item: outerGarment,
              muted: customization.layerMode === 'shirt_only',
            },
          ].map(({ slot, label, item, muted }) => (
            <div
              key={slot}
              className={`flex items-center justify-between gap-2.5 rounded-xl border p-2 ${
                muted
                  ? 'border-dashed border-neutral-200 bg-neutral-50/60 opacity-60 dark:border-neutral-800 dark:bg-neutral-900/40'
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
                  <span className="text-xs text-neutral-400">No {label.toLowerCase()} selected</span>
                  <Shirt className="h-3.5 w-3.5 text-neutral-300 dark:text-neutral-600" />
                </div>
              )}
            </div>
          ))}
        </div>

        {/* Actions */}
        <div className="mt-4 grid grid-cols-2 gap-2">
          <button
            type="button"
            onClick={onOpenSaveModal}
            className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-violet-600 px-3 py-2.5 text-xs font-semibold text-white transition hover:bg-violet-700"
          >
            <BookmarkPlus className="h-3.5 w-3.5" />
            Save Outfit
          </button>
          <button
            type="button"
            onClick={onAddAndCompare}
            className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-neutral-200 bg-white px-3 py-2.5 text-xs font-semibold text-neutral-800 transition hover:bg-neutral-50 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:hover:bg-neutral-800"
          >
            <Columns3 className="h-3.5 w-3.5" />
            Compare
          </button>
        </div>
      </div>

      {/* Interactive Customization Controls */}
      <div className="rounded-2xl border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <SlidersHorizontal className="h-4 w-4 text-violet-600 dark:text-violet-400" />
            <h3 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
              Fit &amp; Styling Controls
            </h3>
          </div>
          <PrototypeBadge type="ai_preview" />
        </div>

        <div className="space-y-4">
          {/* Layering Mode */}
          <div>
            <label className="mb-1.5 block text-[11px] font-semibold uppercase tracking-wider text-neutral-500 dark:text-neutral-400">
              Layering Mode
            </label>
            <div className="grid grid-cols-3 gap-1.5">
              {(
                [
                  { id: 'shirt_only', label: 'Shirt Only' },
                  { id: 'shirt_blazer', label: 'Shirt + Blazer' },
                  { id: 'shirt_jacket', label: 'Shirt + Jacket' },
                ] as Array<{ id: LayerModeSetting; label: string }>
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => onUpdateCustomization({ layerMode: opt.id })}
                  className={`rounded-lg border px-2 py-1.5 text-[11px] font-medium transition ${
                    customization.layerMode === opt.id
                      ? 'border-violet-600 bg-violet-600 text-white'
                      : 'border-neutral-200 bg-neutral-50 text-neutral-700 hover:border-neutral-300 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          {/* Shirt Controls */}
          <div className="border-t border-neutral-100 pt-3 dark:border-neutral-800">
            <label className="mb-1.5 block text-[11px] font-semibold uppercase tracking-wider text-neutral-500 dark:text-neutral-400">
              Shirt Sleeves &amp; Tuck
            </label>
            <div className="grid grid-cols-3 gap-1.5">
              {(
                [
                  { id: 'full', label: 'Full' },
                  { id: 'half', label: 'Half' },
                  { id: 'folded', label: 'Folded' },
                ] as Array<{ id: ShirtSleeveSetting; label: string }>
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => onUpdateCustomization({ shirtSleeve: opt.id })}
                  className={`rounded-lg border px-2 py-1.5 text-xs font-medium transition ${
                    customization.shirtSleeve === opt.id
                      ? 'border-violet-600 bg-violet-50 text-violet-700 dark:border-violet-500 dark:bg-violet-950/40 dark:text-violet-300'
                      : 'border-neutral-200 text-neutral-600 hover:bg-neutral-50 dark:border-neutral-700 dark:text-neutral-300 dark:hover:bg-neutral-800'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <div className="mt-2 grid grid-cols-2 gap-1.5">
              {(
                [
                  { id: 'tucked', label: 'Tucked' },
                  { id: 'untucked', label: 'Untucked' },
                ] as Array<{ id: ShirtTuckSetting; label: string }>
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => onUpdateCustomization({ shirtTuck: opt.id })}
                  className={`rounded-lg border px-2 py-1.5 text-xs font-medium transition ${
                    customization.shirtTuck === opt.id
                      ? 'border-violet-600 bg-violet-50 text-violet-700 dark:border-violet-500 dark:bg-violet-950/40 dark:text-violet-300'
                      : 'border-neutral-200 text-neutral-600 hover:bg-neutral-50 dark:border-neutral-700 dark:text-neutral-300 dark:hover:bg-neutral-800'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          {/* Blazer / Outerwear State */}
          <div className="border-t border-neutral-100 pt-3 dark:border-neutral-800">
            <label className="mb-1.5 block text-[11px] font-semibold uppercase tracking-wider text-neutral-500 dark:text-neutral-400">
              Blazer / Outerwear State
            </label>
            <div className="grid grid-cols-2 gap-1.5">
              {(
                [
                  { id: 'open', label: 'Open' },
                  { id: 'closed', label: 'Closed' },
                  { id: 'buttoned', label: 'Buttoned' },
                  { id: 'unbuttoned', label: 'Unbuttoned' },
                ] as Array<{ id: BlazerStateSetting; label: string }>
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => onUpdateCustomization({ blazerState: opt.id })}
                  className={`rounded-lg border px-2 py-1.5 text-xs font-medium transition ${
                    customization.blazerState === opt.id
                      ? 'border-violet-600 bg-violet-50 text-violet-700 dark:border-violet-500 dark:bg-violet-950/40 dark:text-violet-300'
                      : 'border-neutral-200 text-neutral-600 hover:bg-neutral-50 dark:border-neutral-700 dark:text-neutral-300 dark:hover:bg-neutral-800'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          {/* Trousers Controls */}
          <div className="border-t border-neutral-100 pt-3 dark:border-neutral-800">
            <label className="mb-1.5 block text-[11px] font-semibold uppercase tracking-wider text-neutral-500 dark:text-neutral-400">
              Trousers Silhouette &amp; Tone
            </label>
            <div className="grid grid-cols-3 gap-1.5">
              {(
                [
                  { id: 'tailored', label: 'Tailored' },
                  { id: 'slim', label: 'Slim' },
                  { id: 'relaxed', label: 'Relaxed' },
                ] as Array<{ id: TrouserStyleSetting; label: string }>
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => onUpdateCustomization({ trouserStyle: opt.id })}
                  className={`rounded-lg border px-2 py-1.5 text-xs font-medium transition ${
                    customization.trouserStyle === opt.id
                      ? 'border-violet-600 bg-violet-50 text-violet-700 dark:border-violet-500 dark:bg-violet-950/40 dark:text-violet-300'
                      : 'border-neutral-200 text-neutral-600 hover:bg-neutral-50 dark:border-neutral-700 dark:text-neutral-300 dark:hover:bg-neutral-800'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <div className="mt-2.5 flex flex-wrap items-center gap-2">
              {TROUSER_COLOR_SWATCHES.map((swatch) => {
                const isActive = customization.trouserColorOverride === swatch.value;
                return (
                  <button
                    key={swatch.label}
                    type="button"
                    onClick={() => onUpdateCustomization({ trouserColorOverride: swatch.value })}
                    title={`Trouser tone: ${swatch.label}`}
                    className={`flex items-center gap-1 rounded-full border px-2 py-1 text-[11px] transition ${
                      isActive
                        ? 'border-violet-600 bg-violet-50 font-semibold text-violet-700 dark:border-violet-500 dark:bg-violet-950/40 dark:text-violet-300'
                        : 'border-neutral-200 text-neutral-600 hover:border-neutral-300 dark:border-neutral-700 dark:text-neutral-400'
                    }`}
                  >
                    {swatch.value && (
                      <span
                        className="h-2.5 w-2.5 rounded-full border border-black/20"
                        style={{ backgroundColor: swatch.hex }}
                      />
                    )}
                    <span>{swatch.label}</span>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
