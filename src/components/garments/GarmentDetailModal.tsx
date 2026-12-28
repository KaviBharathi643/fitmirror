import { useState } from 'react';
import { Bookmark, Edit3, Sparkles, Tag, Trash2 } from 'lucide-react';
import { Garment } from '@/types';
import { Modal } from '@/components/common/Modal';
import { ImageWithFallback } from '@/components/common/ImageWithFallback';
import { garmentsApi } from '@/api/endpoints';
import { formatCurrency } from '@/utils/format';

interface GarmentDetailModalProps {
  garment: Garment | null;
  open: boolean;
  onClose: () => void;
  isInWardrobe: boolean;
  onToggleWardrobe: (id: string) => void;
  onTryOn: (garment: Garment) => void;
  onGarmentUpdated?: (garmentId: string) => Promise<void>;
  onDeleteGarment?: (garmentId: string) => Promise<void>;
}

export function GarmentDetailModal({
  garment,
  open,
  onClose,
  isInWardrobe,
  onToggleWardrobe,
  onTryOn,
  onGarmentUpdated,
  onDeleteGarment,
}: GarmentDetailModalProps) {
  const [editing, setEditing] = useState(false);
  const [editName, setEditName] = useState('');
  const [editColor, setEditColor] = useState('');
  const [saving, setSaving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);

  if (!garment) return null;

  const isOwned = garment.isSystemCatalog === false;

  const specs = [
    { label: 'Category', value: garment.category.replace('_', ' ') },
    { label: 'Subcategory', value: garment.subcategory },
    { label: 'V1 Try-On Status', value: garment.isTryonSupported ? 'Supported (V1 Top)' : 'Unavailable for V1 try-on' },
    { label: 'Extraction Status', value: garment.extractionStatus || 'catalog' },
    { label: 'Color', value: garment.color },
    { label: 'Pattern', value: garment.pattern },
    { label: 'Brand', value: garment.brand },
    { label: 'Fit', value: garment.fit },
  ];

  const handleStartEdit = () => {
    setEditName(garment.name);
    setEditColor(garment.color);
    setEditing(true);
  };

  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      await garmentsApi.update(garment.id, {
        name: editName.trim(),
        color: editColor.trim() || null,
      });
      await onGarmentUpdated?.(garment.id);
      setEditing(false);
    } finally {
      setSaving(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!onDeleteGarment) return;
    setDeleting(true);
    try {
      await onDeleteGarment(garment.id);
      setConfirmDelete(false);
      onClose();
    } finally {
      setDeleting(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={() => {
        setEditing(false);
        setConfirmDelete(false);
        onClose();
      }}
      title={garment.name}
      subtitle={`${garment.brand} · ${garment.isSystemCatalog ? 'System catalog item (read-only)' : 'Your custom garment'}`}
      maxWidthClass="max-w-2xl"
    >
      <div className="grid grid-cols-1 gap-6 sm:grid-cols-2">
        <div className="flex flex-col items-center justify-center rounded-2xl border border-neutral-100 bg-neutral-50 p-6 dark:border-neutral-800 dark:bg-neutral-800/50">
          <ImageWithFallback
            src={garment.image}
            alt={garment.name}
            className="h-60 w-full object-contain"
          />
          {garment.rejectionReason && (
            <p className="mt-3 rounded-lg bg-rose-50 px-2.5 py-1.5 text-center text-xs text-rose-700 dark:bg-rose-950/40 dark:text-rose-300">
              Rejected: {garment.rejectionReason}
            </p>
          )}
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

            {editing ? (
              <form onSubmit={handleSaveEdit} className="mt-4 space-y-3 border-t border-neutral-100 pt-3 dark:border-neutral-800">
                <input
                  type="text"
                  required
                  value={editName}
                  onChange={(e) => setEditName(e.target.value)}
                  className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-1.5 text-xs dark:border-neutral-700 dark:bg-neutral-800"
                />
                <input
                  type="text"
                  value={editColor}
                  onChange={(e) => setEditColor(e.target.value)}
                  placeholder="Color"
                  className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-1.5 text-xs dark:border-neutral-700 dark:bg-neutral-800"
                />
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => setEditing(false)}
                    className="rounded-lg border border-neutral-200 px-3 py-1.5 text-xs"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={saving}
                    className="rounded-lg bg-violet-600 px-3 py-1.5 text-xs font-semibold text-white"
                  >
                    {saving ? 'Saving...' : 'Save Changes'}
                  </button>
                </div>
              </form>
            ) : (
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
            )}
          </div>

          <div className="mt-6 space-y-2.5">
            {confirmDelete ? (
              <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs dark:border-rose-900 dark:bg-rose-950/30">
                <p className="font-semibold text-rose-800 dark:text-rose-200">
                  Delete custom garment permanently? Access revokes immediately; files purge within 72h.
                </p>
                <div className="mt-2 flex gap-2">
                  <button
                    type="button"
                    onClick={() => setConfirmDelete(false)}
                    className="rounded-lg border border-neutral-200 bg-white px-3 py-1 font-medium text-neutral-700"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    disabled={deleting}
                    onClick={() => void handleConfirmDelete()}
                    className="rounded-lg bg-rose-600 px-3 py-1 font-semibold text-white"
                  >
                    {deleting ? 'Deleting...' : 'Confirm Delete'}
                  </button>
                </div>
              </div>
            ) : null}

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  onTryOn(garment);
                  onClose();
                }}
                className="inline-flex flex-1 items-center justify-center gap-2 rounded-xl bg-violet-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-violet-700"
              >
                <Sparkles className="h-4 w-4" />
                {garment.isTryonSupported ? 'Try On in Studio' : 'Open in Studio'}
              </button>
              <button
                type="button"
                onClick={() => onToggleWardrobe(garment.id)}
                className={`inline-flex items-center justify-center gap-1.5 rounded-xl border px-3.5 py-2.5 text-sm font-medium transition ${
                  isInWardrobe
                    ? 'border-violet-200 bg-violet-50 text-violet-700 dark:border-violet-800 dark:bg-violet-950/40 dark:text-violet-300'
                    : 'border-neutral-200 text-neutral-700 hover:bg-neutral-50 dark:border-neutral-700 dark:text-neutral-300 dark:hover:bg-neutral-800'
                }`}
              >
                <Bookmark className={`h-4 w-4 ${isInWardrobe ? 'fill-current' : ''}`} />
                {isInWardrobe ? 'Saved' : 'Wardrobe'}
              </button>
              {isOwned && !editing && (
                <button
                  type="button"
                  onClick={handleStartEdit}
                  className="rounded-xl border border-neutral-200 p-2.5 text-neutral-600 hover:bg-neutral-50 dark:border-neutral-700 dark:text-neutral-300"
                  title="Edit garment metadata"
                >
                  <Edit3 className="h-4 w-4" />
                </button>
              )}
              {isOwned && onDeleteGarment && (
                <button
                  type="button"
                  onClick={() => setConfirmDelete(true)}
                  className="rounded-xl border border-neutral-200 p-2.5 text-neutral-500 hover:border-rose-200 hover:bg-rose-50 hover:text-rose-600 dark:border-neutral-700"
                  title="Delete garment"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    </Modal>
  );
}
