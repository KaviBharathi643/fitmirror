import { Sparkles, Cpu, ScanLine, UserCheck } from 'lucide-react';
import { useAppStore } from '@/store/useAppStore';

export type PrototypeStatusType =
  | 'ai_preview'
  | 'garment_detection'
  | 'person_processing'
  | 'tryon_model';

interface PrototypeBadgeProps {
  type: PrototypeStatusType;
  className?: string;
}

const BADGE_CONFIG: Record<
  PrototypeStatusType,
  { label: string; value: string; icon: typeof Sparkles; tone: string }
> = {
  ai_preview: {
    label: 'AI Preview',
    value: 'Simulated',
    icon: Sparkles,
    tone:
      'bg-violet-50 text-violet-700 border-violet-200 dark:bg-violet-950/50 dark:text-violet-300 dark:border-violet-800/60',
  },
  garment_detection: {
    label: 'Garment Detection',
    value: 'Sample Data',
    icon: ScanLine,
    tone:
      'bg-neutral-100 text-neutral-700 border-neutral-200 dark:bg-neutral-800 dark:text-neutral-300 dark:border-neutral-700',
  },
  person_processing: {
    label: 'Person Processing',
    value: 'Not Connected',
    icon: UserCheck,
    tone:
      'bg-amber-50 text-amber-800 border-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-800/60',
  },
  tryon_model: {
    label: 'Virtual Try-On Model',
    value: 'Not Integrated',
    icon: Cpu,
    tone:
      'bg-slate-100 text-slate-700 border-slate-200 dark:bg-slate-800/70 dark:text-slate-300 dark:border-slate-700',
  },
};

export function PrototypeBadge({ type, className = '' }: PrototypeBadgeProps) {
  const showLabels = useAppStore((s) => s.settings.showPrototypeStatusLabels);
  if (!showLabels) return null;

  const cfg = BADGE_CONFIG[type];
  const Icon = cfg.icon;

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium tracking-tight ${cfg.tone} ${className}`}
      title="Phase 1 Frontend Prototype — simulated behavior without live AI inference"
    >
      <Icon className="h-3 w-3 shrink-0" />
      <span>
        {cfg.label}: <strong className="font-semibold">{cfg.value}</strong>
      </span>
    </span>
  );
}
