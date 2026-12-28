import { Check, User } from 'lucide-react';
import { PersonModel } from '@/types';
import { ImageWithFallback } from '@/components/common/ImageWithFallback';

interface PersonSelectorProps {
  people: PersonModel[];
  selectedPersonId: string;
  onSelect: (personId: string) => void;
  variant?: 'compact' | 'cards';
  onPreviewPerson?: (person: PersonModel) => void;
}

export function PersonSelector({
  people,
  selectedPersonId,
  onSelect,
  variant = 'compact',
  onPreviewPerson,
}: PersonSelectorProps) {
  if (variant === 'cards') {
    return (
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {people.map((person) => {
          const isActive = person.id === selectedPersonId;
          return (
            <div
              key={person.id}
              onClick={() => onSelect(person.id)}
              className={`group cursor-pointer overflow-hidden rounded-2xl border transition-all ${
                isActive
                  ? 'border-violet-600 bg-violet-50/40 ring-2 ring-violet-500/20 dark:border-violet-500 dark:bg-violet-950/20'
                  : 'border-neutral-200 bg-white hover:border-neutral-300 hover:shadow-sm dark:border-neutral-800 dark:bg-neutral-900 dark:hover:border-neutral-700'
              }`}
            >
              <div className="relative aspect-[3/4] overflow-hidden bg-neutral-100 dark:bg-neutral-800">
                <ImageWithFallback
                  src={person.previewImage}
                  alt={person.name}
                  className="h-full w-full object-cover object-top transition duration-300 group-hover:scale-[1.02]"
                />
                {isActive && (
                  <span className="absolute top-2.5 right-2.5 inline-flex items-center gap-1 rounded-full bg-violet-600 px-2.5 py-1 text-[11px] font-semibold text-white shadow-sm">
                    <Check className="h-3 w-3" /> Active Model
                  </span>
                )}
                <span className="absolute bottom-2.5 left-2.5 rounded-md bg-white/90 px-2 py-0.5 text-[10px] font-medium text-neutral-700 backdrop-blur-xs dark:bg-neutral-900/90 dark:text-neutral-200">
                  {person.pose}
                </span>
              </div>
              <div className="p-3.5">
                <div className="flex items-center justify-between gap-2">
                  <h4 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                    {person.name}
                  </h4>
                  <span className="text-[11px] font-medium text-neutral-500 dark:text-neutral-400">
                    {person.heightCm} cm
                  </span>
                </div>
                <p className="mt-0.5 text-xs font-medium text-violet-600 dark:text-violet-400">
                  {person.styleTag}
                </p>
                <p className="mt-1.5 line-clamp-2 text-xs text-neutral-500 dark:text-neutral-400">
                  {person.bodyType} · {person.hairStyle}
                </p>
                {onPreviewPerson && (
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      onPreviewPerson(person);
                    }}
                    className="mt-2.5 inline-flex items-center gap-1 text-xs font-medium text-neutral-600 hover:text-violet-600 dark:text-neutral-300 dark:hover:text-violet-400"
                  >
                    <User className="h-3.5 w-3.5" /> Inspect Profile
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>
    );
  }

  return (
    <div className="grid grid-cols-2 gap-2">
      {people.map((person) => {
        const isActive = person.id === selectedPersonId;
        return (
          <button
            key={person.id}
            type="button"
            onClick={() => onSelect(person.id)}
            className={`flex items-center gap-2 rounded-xl border p-1.5 text-left transition ${
              isActive
                ? 'border-violet-600 bg-violet-50/70 ring-1 ring-violet-500/30 dark:border-violet-500 dark:bg-violet-950/30'
                : 'border-neutral-200 bg-white hover:border-neutral-300 dark:border-neutral-800 dark:bg-neutral-900 dark:hover:border-neutral-700'
            }`}
          >
            <div className="relative h-10 w-8 shrink-0 overflow-hidden rounded-lg bg-neutral-100 dark:bg-neutral-800">
              <ImageWithFallback
                src={person.profileImage}
                alt={person.name}
                className="h-full w-full object-cover object-top"
              />
              {isActive && (
                <span className="absolute right-0.5 bottom-0.5 flex h-3.5 w-3.5 items-center justify-center rounded-full bg-violet-600 text-white shadow-xs">
                  <Check className="h-2.5 w-2.5" />
                </span>
              )}
            </div>
            <div className="min-w-0 flex-1">
              <span className="block truncate text-xs font-semibold text-neutral-900 dark:text-neutral-100">
                {person.name.split(' ')[0]}
              </span>
              <p className="truncate text-[10px] text-neutral-500 dark:text-neutral-400">
                {person.validationStatus === 'ready'
                  ? 'Ready'
                  : person.isSampleModel
                    ? 'Sample (Unvalidated)'
                    : person.validationStatus || 'Pending'}
              </p>
            </div>
          </button>
        );
      })}
    </div>
  );
}
