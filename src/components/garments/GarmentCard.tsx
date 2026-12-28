import { Bookmark, Check, Eye } from 'lucide-react';
import { Garment } from '@/types';
import { formatCurrency } from '@/utils/format';
import { ImageWithFallback } from '@/components/common/ImageWithFallback';

interface GarmentCardProps {
  garment: Garment;
  isSelected?: boolean;
  isInWardrobe?: boolean;
  compact?: boolean;
  onSelect?: (garment: Garment) => void;
  onToggleWardrobe?: (garmentId: string) => void;
  onViewDetails?: (garment: Garment) => void;
  onRefreshImage?: (garmentId: string) => Promise<string | null>;
}

function getEligibilityBadge(garment: Garment): { label: string; cls: string } {
  if (garment.extractionStatus === 'rejected') {
    return {
      label: 'Rejected',
      cls: 'bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300',
    };
  }
  if (garment.extractionStatus === 'processing') {
    return {
      label: 'Processing',
      cls: 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300',
    };
  }
  if (garment.extractionStatus === 'needs_confirmation') {
    return {
      label: 'Confirm Metadata',
      cls: 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300',
    };
  }
  if (garment.isTryonSupported) {
    return {
      label: 'V1 Try-On Eligible',
      cls: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300',
    };
  }
  return {
    label: 'Unavailable for virtual try-on',
    cls: 'bg-neutral-200/80 text-neutral-700 dark:bg-neutral-800 dark:text-neutral-300',
  };
}

export function GarmentCard({
  garment,
  isSelected = false,
  isInWardrobe = false,
  compact = false,
  onSelect,
  onToggleWardrobe,
  onViewDetails,
  onRefreshImage,
}: GarmentCardProps) {
  const eligibility = getEligibilityBadge(garment);

  if (compact) {
    return (
      <div
        onClick={() => onSelect?.(garment)}
        className={`group relative flex cursor-pointer items-center gap-3 rounded-xl border p-2.5 transition ${
          isSelected
            ? 'border-violet-600 bg-violet-50/60 ring-1 ring-violet-500/30 dark:border-violet-500 dark:bg-violet-950/25'
            : 'border-neutral-200 bg-white hover:border-neutral-300 dark:border-neutral-800 dark:bg-neutral-900 dark:hover:border-neutral-700'
        }`}
      >
        <div className="relative h-16 w-14 shrink-0 overflow-hidden rounded-lg border border-neutral-100 bg-neutral-50 dark:border-neutral-800 dark:bg-neutral-800/70">
          <ImageWithFallback
            src={garment.image}
            alt={garment.name}
            onRefreshSrc={onRefreshImage ? () => onRefreshImage(garment.id) : undefined}
            className="h-full w-full object-contain p-1"
          />
          {isSelected && (
            <span className="absolute top-1 right-1 flex h-4 w-4 items-center justify-center rounded-full bg-violet-600 text-white">
              <Check className="h-2.5 w-2.5" />
            </span>
          )}
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between gap-1">
            <span className="truncate text-[11px] font-medium uppercase tracking-wider text-neutral-400">
              {garment.brand}
            </span>
            <span className="text-xs font-semibold text-neutral-800 dark:text-neutral-200">
              {formatCurrency(garment.price)}
            </span>
          </div>
          <h4 className="truncate text-xs font-semibold text-neutral-900 dark:text-neutral-100">
            {garment.name}
          </h4>
          <div className="mt-1 flex items-center gap-1.5">
            <span
              className="inline-block h-2.5 w-2.5 shrink-0 rounded-full border border-black/15"
              style={{ backgroundColor: garment.colorHex }}
            />
            <span className="truncate text-[11px] text-neutral-500 dark:text-neutral-400">
              {garment.isTryonSupported ? 'V1 Ready' : 'Post-V1'} · {garment.subcategory}
            </span>
          </div>
        </div>
        {onViewDetails && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onViewDetails(garment);
            }}
            className="rounded-lg p-1.5 text-neutral-400 opacity-70 transition hover:bg-neutral-100 hover:text-neutral-700 group-hover:opacity-100 dark:hover:bg-neutral-800 dark:hover:text-neutral-200"
            title="View garment details"
          >
            <Eye className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
    );
  }

  return (
    <div
      className={`group flex flex-col overflow-hidden rounded-2xl border bg-white transition-all hover:shadow-md dark:bg-neutral-900 ${
        isSelected
          ? 'border-violet-600 ring-2 ring-violet-500/20 dark:border-violet-500'
          : 'border-neutral-200 hover:border-neutral-300 dark:border-neutral-800 dark:hover:border-neutral-700'
      }`}
    >
      <div className="relative aspect-[4/4] overflow-hidden bg-neutral-50 dark:bg-neutral-800/60">
        <ImageWithFallback
          src={garment.image}
          alt={garment.name}
          onRefreshSrc={onRefreshImage ? () => onRefreshImage(garment.id) : undefined}
          className="h-full w-full object-contain p-4 transition duration-300 group-hover:scale-[1.03]"
        />
        <div className="absolute top-2.5 left-2.5 flex max-w-[75%] flex-wrap gap-1">
          <span className="rounded-full bg-white/90 px-2.5 py-0.5 text-[11px] font-medium text-neutral-700 shadow-xs backdrop-blur-xs dark:bg-neutral-900/90 dark:text-neutral-200">
            {garment.subcategory}
          </span>
          {garment.isImported && garment.source && (
            <span className="rounded-full bg-violet-600 px-2 py-0.5 text-[10px] font-semibold text-white">
              {garment.source}
            </span>
          )}
        </div>
        {onToggleWardrobe && (
          <button
            type="button"
            onClick={() => onToggleWardrobe(garment.id)}
            className={`absolute top-2.5 right-2.5 flex h-8 w-8 items-center justify-center rounded-full border shadow-xs transition ${
              isInWardrobe
                ? 'border-violet-600 bg-violet-600 text-white'
                : 'border-neutral-200 bg-white/90 text-neutral-600 hover:border-violet-300 hover:text-violet-600 dark:border-neutral-700 dark:bg-neutral-900/90 dark:text-neutral-300'
            }`}
            title={isInWardrobe ? 'Remove from My Wardrobe' : 'Save to My Wardrobe'}
            aria-label={isInWardrobe ? 'Remove from My Wardrobe' : 'Save to My Wardrobe'}
          >
            <Bookmark className={`h-4 w-4 ${isInWardrobe ? 'fill-current' : ''}`} />
          </button>
        )}
      </div>

      <div className="flex flex-1 flex-col p-4">
        <div className="flex items-center justify-between gap-2">
          <span className="text-[11px] font-medium uppercase tracking-wider text-neutral-400">
            {garment.brand}
          </span>
          <span className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
            {formatCurrency(garment.price)}
          </span>
        </div>
        <h3 className="mt-1 line-clamp-1 text-sm font-semibold text-neutral-900 dark:text-neutral-100">
          {garment.name}
        </h3>
        <div className="mt-1.5 flex items-center gap-2 text-xs text-neutral-500 dark:text-neutral-400">
          <span
            className="inline-block h-3 w-3 rounded-full border border-black/15"
            style={{ backgroundColor: garment.colorHex }}
          />
          <span className="truncate">{garment.color}</span>
          <span>·</span>
          <span className="truncate">{garment.fit}</span>
        </div>

        <div className="mt-2.5">
          <span
            className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-semibold ${eligibility.cls}`}
          >
            {eligibility.label}
          </span>
        </div>

        <div className="mt-auto flex items-center gap-2 pt-3.5">
          {onSelect && (
            <button
              type="button"
              onClick={() => onSelect(garment)}
              className={`flex-1 rounded-xl px-3 py-2 text-xs font-semibold transition ${
                isSelected
                  ? 'bg-violet-600 text-white'
                  : 'bg-neutral-900 text-white hover:bg-neutral-800 dark:bg-neutral-100 dark:text-neutral-900 dark:hover:bg-neutral-200'
              }`}
            >
              {isSelected ? 'Selected' : garment.isTryonSupported ? 'Try On' : 'Inspect'}
            </button>
          )}
          {onViewDetails && (
            <button
              type="button"
              onClick={() => onViewDetails(garment)}
              className="rounded-xl border border-neutral-200 px-3 py-2 text-xs font-medium text-neutral-700 transition hover:bg-neutral-50 dark:border-neutral-700 dark:text-neutral-300 dark:hover:bg-neutral-800"
            >
              Details
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
