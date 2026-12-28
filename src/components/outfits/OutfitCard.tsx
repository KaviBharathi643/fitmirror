import { Calendar, Columns3, Edit3, ExternalLink, Sparkles, Trash2 } from 'lucide-react';
import { Garment, PersonModel, SavedOutfit } from '@/types';
import { formatCurrency, formatDate } from '@/utils/format';
import { ImageWithFallback } from '@/components/common/ImageWithFallback';

interface OutfitCardProps {
  outfit: SavedOutfit;
  person: PersonModel | undefined;
  garments: Garment[];
  isCompared?: boolean;
  onReopen: (outfit: SavedOutfit) => void;
  onRename: (outfit: SavedOutfit) => void;
  onDelete: (outfit: SavedOutfit) => void;
  onToggleCompare: (id: string) => void;
  onRefreshImage?: (id: string) => Promise<string | null>;
}

export function OutfitCard({
  outfit,
  person,
  garments,
  isCompared = false,
  onReopen,
  onRename,
  onDelete,
  onToggleCompare,
  onRefreshImage,
}: OutfitCardProps) {
  const totalPrice = garments.reduce((sum, g) => sum + g.price, 0);
  const personLabel = outfit.personMeta?.name || person?.name;

  return (
    <div className="group flex flex-col overflow-hidden rounded-2xl border border-neutral-200 bg-white transition hover:shadow-md dark:border-neutral-800 dark:bg-neutral-900">
      <div className="relative aspect-[3/4] overflow-hidden bg-neutral-100 dark:bg-neutral-800">
        <ImageWithFallback
          src={outfit.previewImage}
          alt={outfit.name}
          onRefreshSrc={onRefreshImage ? () => onRefreshImage(outfit.id) : undefined}
          className="h-full w-full object-cover object-top transition duration-300 group-hover:scale-[1.02]"
        />
        <div className="absolute top-2.5 left-2.5 flex flex-wrap gap-1.5">
          {personLabel && (
            <span className="rounded-full bg-white/90 px-2.5 py-0.5 text-[11px] font-medium text-neutral-800 backdrop-blur-xs dark:bg-neutral-900/90 dark:text-neutral-200">
              {personLabel}
            </span>
          )}
          <span className="inline-flex items-center gap-1 rounded-full bg-violet-600/90 px-2.5 py-0.5 text-[10px] font-semibold text-white">
            <Sparkles className="h-2.5 w-2.5" />
            {outfit.aiDisclosureBadge || 'AI-Generated Preview'}
          </span>
        </div>
      </div>

      <div className="flex flex-1 flex-col p-4">
        <div className="flex items-start justify-between gap-2">
          <h3 className="line-clamp-1 text-base font-semibold text-neutral-900 dark:text-neutral-100">
            {outfit.name}
          </h3>
          {totalPrice > 0 && (
            <span className="shrink-0 text-sm font-bold text-neutral-900 dark:text-neutral-100">
              {formatCurrency(totalPrice)}
            </span>
          )}
        </div>

        <div className="mt-1 flex items-center gap-1.5 text-xs text-neutral-500 dark:text-neutral-400">
          <Calendar className="h-3.5 w-3.5" />
          <span>Saved {formatDate(outfit.createdAt)}</span>
        </div>

        {outfit.notes && (
          <p className="mt-1.5 line-clamp-2 text-xs text-neutral-500 dark:text-neutral-400">
            {outfit.notes}
          </p>
        )}

        <div className="mt-3 flex flex-wrap gap-1.5">
          {garments.map((g) => (
            <span
              key={g.id}
              className="inline-flex items-center gap-1 rounded-md border border-neutral-200 bg-neutral-50 px-2 py-0.5 text-[11px] text-neutral-700 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300"
            >
              <span
                className="h-2 w-2 rounded-full border border-black/15"
                style={{ backgroundColor: g.colorHex }}
              />
              {g.subcategory}
            </span>
          ))}
        </div>

        <div className="mt-auto flex items-center gap-2 pt-4">
          <button
            type="button"
            onClick={() => onReopen(outfit)}
            className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl bg-violet-600 px-3 py-2 text-xs font-semibold text-white transition hover:bg-violet-700"
          >
            <ExternalLink className="h-3.5 w-3.5" />
            Open in Studio
          </button>
          <button
            type="button"
            onClick={() => onToggleCompare(outfit.id)}
            className={`rounded-xl border p-2 transition ${
              isCompared
                ? 'border-violet-600 bg-violet-50 text-violet-700 dark:border-violet-500 dark:bg-violet-950/40 dark:text-violet-300'
                : 'border-neutral-200 text-neutral-600 hover:bg-neutral-50 dark:border-neutral-700 dark:text-neutral-300 dark:hover:bg-neutral-800'
            }`}
            title={isCompared ? 'Remove from comparison' : 'Add to comparison'}
            aria-label={isCompared ? 'Remove from comparison' : 'Add to comparison'}
          >
            <Columns3 className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => onRename(outfit)}
            className="rounded-xl border border-neutral-200 p-2 text-neutral-600 transition hover:bg-neutral-50 dark:border-neutral-700 dark:text-neutral-300 dark:hover:bg-neutral-800"
            title="Edit outfit"
            aria-label="Edit outfit"
          >
            <Edit3 className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => onDelete(outfit)}
            className="rounded-xl border border-neutral-200 p-2 text-neutral-500 transition hover:border-rose-200 hover:bg-rose-50 hover:text-rose-600 dark:border-neutral-700 dark:text-neutral-400 dark:hover:bg-rose-950/40 dark:hover:text-rose-400"
            title="Delete outfit"
            aria-label="Delete outfit"
          >
            <Trash2 className="h-4 w-4" />
          </button>
        </div>
      </div>
    </div>
  );
}
