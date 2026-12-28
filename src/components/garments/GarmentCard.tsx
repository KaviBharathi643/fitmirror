import { Bookmark, Check, Eye, Sparkles } from 'lucide-react';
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
}

export function GarmentCard({
  garment,
  isSelected = false,
  isInWardrobe = false,
  compact = false,
  onSelect,
  onToggleWardrobe,
  onViewDetails,
}: GarmentCardProps) {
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
              className="inline-block h-2.5 w-2.5 rounded-full border border-black/15"
              style={{ backgroundColor: garment.colorHex }}
            />
            <span className="truncate text-[11px] text-neutral-500 dark:text-neutral-400">
              {garment.color} · {garment.subcategory}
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
          className="h-full w-full object-contain p-4 transition duration-300 group-hover:scale-[1.03]"
        />
        <div className="absolute top-2.5 left-2.5 flex flex-wrap gap-1">
          <span className="rounded-full bg-white/90 px-2.5 py-0.5 text-[11px] font-medium text-neutral-700 shadow-xs backdrop-blur-xs dark:bg-neutral-900/90 dark:text-neutral-200">
            {garment.subcategory}
          </span>
          {garment.isImported && (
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
          <span>{garment.color}</span>
          <span>·</span>
          <span>{garment.styleType}</span>
        </div>

        <div className="mt-4 flex items-center gap-2 pt-1">
          {onSelect && (
            <button
              type="button"
              onClick={() => onSelect(garment)}
              className={`inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl px-3 py-2 text-xs font-semibold transition ${
                isSelected
                  ? 'bg-violet-600 text-white hover:bg-violet-700'
                  : 'bg-neutral-900 text-white hover:bg-neutral-800 dark:bg-neutral-100 dark:text-neutral-900 dark:hover:bg-white'
              }`}
            >
              {isSelected ? <Check className="h-3.5 w-3.5" /> : <Sparkles className="h-3.5 w-3.5" />}
              {isSelected ? 'Selected' : 'Try On'}
            </button>
          )}
          {onViewDetails && (
            <button
              type="button"
              onClick={() => onViewDetails(garment)}
              className="inline-flex items-center justify-center rounded-xl border border-neutral-200 px-3 py-2 text-xs font-medium text-neutral-700 transition hover:bg-neutral-50 dark:border-neutral-700 dark:text-neutral-300 dark:hover:bg-neutral-800"
            >
              Details
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
