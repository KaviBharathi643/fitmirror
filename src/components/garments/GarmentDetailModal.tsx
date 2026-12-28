import { Bookmark, Sparkles, Tag } from 'lucide-react';
import { Garment } from '@/types';
import { Modal } from '@/components/common/Modal';
import { PrototypeBadge } from '@/components/common/PrototypeBadge';
import { ImageWithFallback } from '@/components/common/ImageWithFallback';
import { formatCurrency } from '@/utils/format';

interface GarmentDetailModalProps {
  garment: Garment | null;
  open: boolean;
  onClose: () => void;
  isInWardrobe: boolean;
  onToggleWardrobe: (id: string) => void;
  onTryOn: (garment: Garment) => void;
}

export function GarmentDetailModal({
  garment,
  open,
  onClose,
  isInWardrobe,
  onToggleWardrobe,
  onTryOn,
}: GarmentDetailModalProps) {
  if (!garment) return null;

  const specs = [
    { label: 'Category', value: garment.category.replace('_', ' ') },
    { label: 'Subcategory', value: garment.subcategory },
    { label: 'Color', value: garment.color },
    { label: 'Pattern', value: garment.pattern },
    { label: 'Sleeve Type', value: garment.sleeveType },
    { label: 'Style', value: garment.styleType },
    { label: 'Fit', value: garment.fit },
    { label: 'Material', value: garment.material },
  ];

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={garment.name}
      subtitle={`${garment.brand} · Sample catalog item`}
      maxWidthClass="max-w-2xl"
    >
      <div className="grid grid-cols-1 gap-6 sm:grid-cols-2">
        <div className="flex flex-col items-center justify-center rounded-2xl border border-neutral-100 bg-neutral-50 p-6 dark:border-neutral-800 dark:bg-neutral-800/50">
          <ImageWithFallback
            src={garment.image}
            alt={garment.name}
            className="h-60 w-full object-contain"
          />
          <div className="mt-3 flex flex-wrap justify-center gap-1.5">
            <PrototypeBadge type="garment_detection" />
          </div>
        </div>

        <div className="flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between">
              <span className="text-2xl font-bold text-neutral-900 dark:text-neutral-100">
                {formatCurrency(garment.price)}
              </span>
              <span className="inline-flex items-center gap-1 rounded-full bg-neutral-100 px-2.5 py-1 text-xs font-medium text-neutral-600 dark:bg-neutral-800 dark:text-neutral-300">
                <Tag className="h-3 w-3" /> {garment.source || 'Built-in'}
              </span>
            </div>
            <p className="mt-2.5 text-sm leading-relaxed text-neutral-600 dark:text-neutral-300">
              {garment.description}
            </p>

            <div className="mt-4 grid grid-cols-2 gap-2.5 border-t border-neutral-100 pt-4 text-xs dark:border-neutral-800">
              {specs.map((spec) => (
                <div key={spec.label}>
                  <span className="block text-[11px] text-neutral-400">{spec.label}</span>
                  <span className="font-medium capitalize text-neutral-800 dark:text-neutral-200">
                    {spec.value}
                  </span>
                </div>
              ))}
            </div>
          </div>

          <div className="mt-6 flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => {
                onTryOn(garment);
                onClose();
              }}
              className="inline-flex flex-1 items-center justify-center gap-2 rounded-xl bg-violet-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-violet-700"
            >
              <Sparkles className="h-4 w-4" />
              Try On in Studio
            </button>
            <button
              type="button"
              onClick={() => onToggleWardrobe(garment.id)}
              className={`inline-flex items-center justify-center gap-1.5 rounded-xl border px-4 py-2.5 text-sm font-medium transition ${
                isInWardrobe
                  ? 'border-violet-200 bg-violet-50 text-violet-700 dark:border-violet-800 dark:bg-violet-950/40 dark:text-violet-300'
                  : 'border-neutral-200 text-neutral-700 hover:bg-neutral-50 dark:border-neutral-700 dark:text-neutral-300 dark:hover:bg-neutral-800'
              }`}
            >
              <Bookmark className={`h-4 w-4 ${isInWardrobe ? 'fill-current' : ''}`} />
              {isInWardrobe ? 'Saved' : 'Wardrobe'}
            </button>
          </div>
        </div>
      </div>
    </Modal>
  );
}
