import { useState } from 'react';
import {
  Eye,
  Loader2,
  Maximize2,
  RotateCcw,
  Sparkles,
  SplitSquareHorizontal,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import {
  Garment,
  OutfitCustomization,
  PersonModel,
  TryOnRenderResult,
} from '@/types';
import { PREPREPARED_COMPOSITES, PrepreparedComposite } from '@/data/sampleOutfits';
import { PrototypeBadge } from '@/components/common/PrototypeBadge';
import { ImageWithFallback } from '@/components/common/ImageWithFallback';

interface TryOnCanvasProps {
  person: PersonModel;
  upperGarment: Garment | null;
  lowerGarment: Garment | null;
  outerGarment: Garment | null;
  customization: OutfitCustomization;
  tryOnResult: TryOnRenderResult | null;
  isRendering: boolean;
  onResetOutfit: () => void;
  onApplyPreset: (preset: PrepreparedComposite) => void;
}

export function TryOnCanvas({
  person,
  upperGarment,
  lowerGarment,
  outerGarment,
  customization,
  tryOnResult,
  isRendering,
  onResetOutfit,
  onApplyPreset,
}: TryOnCanvasProps) {
  const [zoom, setZoom] = useState<number>(100);
  const [viewMode, setViewMode] = useState<'current' | 'original'>('current');

  const showOuter = customization.layerMode !== 'shirt_only' && outerGarment;
  const activePieces = [
    upperGarment ? { slot: 'Upper', item: upperGarment } : null,
    showOuter && outerGarment ? { slot: 'Outer', item: outerGarment } : null,
    lowerGarment ? { slot: 'Lower', item: lowerGarment } : null,
  ].filter(Boolean) as Array<{ slot: string; item: Garment }>;

  const displayImage =
    viewMode === 'original'
      ? person.fullBodyImage
      : tryOnResult?.previewImage || person.fullBodyImage;

  const isIllustrative =
    viewMode === 'current' && tryOnResult?.renderMode === 'illustrative_studio_preview';

  const handleZoomIn = () => setZoom((z) => Math.min(150, z + 25));
  const handleZoomOut = () => setZoom((z) => Math.max(100, z - 25));

  return (
    <div className="flex h-full flex-col rounded-2xl border border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
      {/* Top Studio Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-neutral-100 px-4 py-3 dark:border-neutral-800">
        <div className="flex flex-wrap items-center gap-2">
          <PrototypeBadge type="ai_preview" />
          <PrototypeBadge type="tryon_model" />
        </div>

        <div className="flex items-center gap-1.5">
          {/* Before / After Toggle */}
          <div className="inline-flex rounded-xl border border-neutral-200 bg-neutral-50 p-0.5 dark:border-neutral-700 dark:bg-neutral-800">
            <button
              type="button"
              onClick={() => setViewMode('original')}
              className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                viewMode === 'original'
                  ? 'bg-white text-neutral-900 shadow-xs dark:bg-neutral-900 dark:text-neutral-100'
                  : 'text-neutral-500 hover:text-neutral-800 dark:text-neutral-400'
              }`}
            >
              <Eye className="h-3.5 w-3.5" />
              Original
            </button>
            <button
              type="button"
              onClick={() => setViewMode('current')}
              className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                viewMode === 'current'
                  ? 'bg-violet-600 text-white shadow-xs'
                  : 'text-neutral-500 hover:text-neutral-800 dark:text-neutral-400'
              }`}
            >
              <SplitSquareHorizontal className="h-3.5 w-3.5" />
              Current
            </button>
          </div>

          {/* Zoom Controls */}
          <div className="inline-flex items-center rounded-xl border border-neutral-200 bg-neutral-50 p-0.5 dark:border-neutral-700 dark:bg-neutral-800">
            <button
              type="button"
              onClick={handleZoomOut}
              disabled={zoom <= 100}
              className="rounded-lg p-1.5 text-neutral-600 transition hover:bg-white disabled:opacity-40 dark:text-neutral-300 dark:hover:bg-neutral-900"
              title="Zoom out"
              aria-label="Zoom out"
            >
              <ZoomOut className="h-3.5 w-3.5" />
            </button>
            <span className="px-1.5 text-[11px] font-semibold text-neutral-700 dark:text-neutral-200">
              {zoom}%
            </span>
            <button
              type="button"
              onClick={handleZoomIn}
              disabled={zoom >= 150}
              className="rounded-lg p-1.5 text-neutral-600 transition hover:bg-white disabled:opacity-40 dark:text-neutral-300 dark:hover:bg-neutral-900"
              title="Zoom in"
              aria-label="Zoom in"
            >
              <ZoomIn className="h-3.5 w-3.5" />
            </button>
            {zoom > 100 && (
              <button
                type="button"
                onClick={() => setZoom(100)}
                className="rounded-lg p-1.5 text-neutral-500 hover:bg-white dark:hover:bg-neutral-900"
                title="Reset zoom"
                aria-label="Reset zoom"
              >
                <Maximize2 className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          {/* Reset Outfit */}
          <button
            type="button"
            onClick={onResetOutfit}
            className="inline-flex items-center gap-1 rounded-xl border border-neutral-200 bg-white px-2.5 py-1.5 text-xs font-medium text-neutral-700 transition hover:bg-neutral-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
            title="Reset to default outfit for this model"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Reset</span>
          </button>
        </div>
      </div>

      {/* Main Preview Viewport */}
      <div className="relative flex flex-1 flex-col items-center justify-center overflow-hidden bg-gradient-to-b from-neutral-100/80 to-neutral-50 px-4 pt-14 pb-4 sm:pt-12 dark:from-neutral-900 dark:to-neutral-950">
        {/* Status Pill Top Left */}
        <div className="absolute top-3 left-3 z-10 flex flex-wrap items-center gap-1.5">
          <span className="rounded-full bg-white/90 px-3 py-1 text-[11px] font-semibold text-neutral-800 shadow-xs backdrop-blur-xs dark:bg-neutral-900/90 dark:text-neutral-200">
            {person.name} · {person.pose}
          </span>
          {viewMode === 'original' ? (
            <span className="rounded-full bg-neutral-800/85 px-2.5 py-1 text-[11px] font-medium text-white backdrop-blur-xs">
              Original Baseline Photo
            </span>
          ) : isIllustrative ? (
            <span className="rounded-full bg-amber-100/95 px-2.5 py-1 text-[11px] font-semibold text-amber-900 shadow-xs backdrop-blur-xs dark:bg-amber-950/90 dark:text-amber-200">
              Illustrative Preview (Custom Mix)
            </span>
          ) : (
            <span className="inline-flex items-center gap-1 rounded-full bg-violet-600/90 px-2.5 py-1 text-[11px] font-semibold text-white shadow-xs backdrop-blur-xs">
              <Sparkles className="h-3 w-3" />
              Pre-Prepared Studio Composite
            </span>
          )}
        </div>

        {/* Studio Model Viewport */}
        <div className="relative flex h-[430px] w-full items-center justify-center overflow-auto sm:h-[520px]">
          <div
            className="relative flex items-center justify-center transition-transform duration-300 ease-out"
            style={{ transform: `scale(${zoom / 100})`, transformOrigin: 'center center' }}
          >
            <ImageWithFallback
              src={displayImage}
              alt={`${person.name} virtual try-on preview`}
              className="max-h-[410px] w-auto rounded-2xl object-contain shadow-sm sm:max-h-[495px]"
            />
          </div>

          {/* Illustrative Lookbook Strip (Shown cleanly beside/bottom when custom mix has no pre-prepared photo) */}
          {isIllustrative && activePieces.length > 0 && (
            <div className="absolute right-3 bottom-3 left-3 z-10 rounded-2xl border border-neutral-200/90 bg-white/95 p-3 shadow-md backdrop-blur-md dark:border-neutral-700 dark:bg-neutral-900/95">
              <div className="mb-2 flex items-center justify-between gap-2">
                <span className="text-[11px] font-semibold text-neutral-800 dark:text-neutral-200">
                  Illustrative Outfit Composition (Live State)
                </span>
                <span className="text-[10px] text-neutral-500 dark:text-neutral-400">
                  {customization.shirtSleeve} sleeves · {customization.shirtTuck} ·{' '}
                  {customization.layerMode.replace('_', ' + ')}
                </span>
              </div>
              <div className="grid grid-cols-3 gap-2">
                {activePieces.map(({ slot, item }) => (
                  <div
                    key={item.id}
                    className="flex items-center gap-2 rounded-xl border border-neutral-100 bg-neutral-50 p-1.5 dark:border-neutral-800 dark:bg-neutral-800/70"
                  >
                    <img
                      src={item.image}
                      alt={item.name}
                      className="h-9 w-9 shrink-0 rounded-lg bg-white object-contain p-0.5 dark:bg-neutral-900"
                    />
                    <div className="min-w-0">
                      <span className="block text-[9px] font-semibold uppercase tracking-wider text-neutral-400">
                        {slot}
                      </span>
                      <p className="truncate text-[11px] font-medium text-neutral-800 dark:text-neutral-200">
                        {item.name}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Simulated Loading Overlay */}
        {isRendering && (
          <div className="absolute inset-0 z-20 flex flex-col items-center justify-center bg-white/75 backdrop-blur-xs dark:bg-neutral-950/75">
            <div className="flex flex-col items-center rounded-2xl border border-neutral-200 bg-white px-6 py-4 shadow-lg dark:border-neutral-800 dark:bg-neutral-900">
              <Loader2 className="h-6 w-6 animate-spin text-violet-600" />
              <p className="mt-2.5 text-xs font-semibold text-neutral-900 dark:text-neutral-100">
                Simulating Outfit Switch...
              </p>
              <span className="mt-0.5 text-[11px] text-neutral-500 dark:text-neutral-400">
                AI Preview: Simulated
              </span>
            </div>
          </div>
        )}
      </div>

      {/* Bottom Pre-Prepared Studio Looks Quick-Switcher */}
      <div className="border-t border-neutral-100 bg-neutral-50/70 px-4 py-3 dark:border-neutral-800 dark:bg-neutral-900/60">
        <div className="mb-2 flex items-center justify-between">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-neutral-500 dark:text-neutral-400">
            Pre-Prepared Studio Composites (Instant Realistic Looks)
          </span>
          <span className="text-[11px] text-neutral-400">
            {tryOnResult?.appliedSummary || 'Select garments or a preset look'}
          </span>
        </div>
        <div className="flex gap-2 overflow-x-auto pb-1">
          {PREPREPARED_COMPOSITES.map((preset) => {
            const isMatched =
              tryOnResult?.renderMode === 'preprepared_composite' &&
              tryOnResult.previewImage === preset.previewImage;
            return (
              <button
                key={preset.id}
                type="button"
                onClick={() => onApplyPreset(preset)}
                className={`flex shrink-0 items-center gap-2 rounded-xl border px-2.5 py-1.5 text-left transition ${
                  isMatched
                    ? 'border-violet-600 bg-violet-50 text-violet-900 dark:border-violet-500 dark:bg-violet-950/40 dark:text-violet-100'
                    : 'border-neutral-200 bg-white text-neutral-700 hover:border-neutral-300 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300'
                }`}
              >
                <img
                  src={preset.previewImage}
                  alt={preset.label}
                  className="h-8 w-6 rounded-md object-cover object-top"
                />
                <div>
                  <span className="block text-[11px] font-semibold">{preset.label}</span>
                  <span className="block text-[10px] text-neutral-500 dark:text-neutral-400">
                    {preset.personId.replace('p-', '').toUpperCase()}
                  </span>
                </div>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
