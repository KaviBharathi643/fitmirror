import { useState } from 'react';
import {
  AlertTriangle,
  DatabaseZap,
  Download,
  Eye,
  Loader2,
  Maximize2,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  SplitSquareHorizontal,
  XCircle,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import { Garment, PersonModel } from '@/types';
import { TryOnJobOut } from '@/api/types';
import { tryonApi } from '@/api/endpoints';
import { ImageWithFallback } from '@/components/common/ImageWithFallback';

interface TryOnCanvasProps {
  person: PersonModel | null;
  upperGarment: Garment | null;
  activeJob: TryOnJobOut | null;
  isSubmitting: boolean;
  errorMsg: string | null;
  canGenerate: boolean;
  blockingReason: string | null;
  onGenerate: () => void;
  onRegenerate: (jobId: string) => void;
  onCancel: (jobId: string) => void;
  onRefreshResultUrl: (resultId: string) => Promise<string | null>;
}

const ACTIVE_JOB_STATUSES = new Set(['queued', 'processing', 'retrying', 'moderating']);

export function TryOnCanvas({
  person,
  upperGarment,
  activeJob,
  isSubmitting,
  errorMsg,
  canGenerate,
  blockingReason,
  onGenerate,
  onRegenerate,
  onCancel,
  onRefreshResultUrl,
}: TryOnCanvasProps) {
  const [zoom, setZoom] = useState<number>(100);
  const [viewMode, setViewMode] = useState<'current' | 'original'>('current');
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);

  const isRunning =
    isSubmitting || (activeJob ? ACTIVE_JOB_STATUSES.has(activeJob.status) : false);
  const succeededResult = activeJob?.status === 'succeeded' ? activeJob.result : null;
  const displayImage =
    viewMode === 'original'
      ? person?.previewImage || ''
      : succeededResult?.preview_url.url || person?.previewImage || '';

  const handleDownloadExport = async () => {
    if (!succeededResult) return;
    setExporting(true);
    setExportError(null);
    try {
      const exp = await tryonApi.getResultExportUrl(succeededResult.id);
      window.open(exp.url, '_blank', 'noopener,noreferrer');
    } catch (err) {
      setExportError(err instanceof Error ? err.message : 'Failed to prepare download.');
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="flex h-full flex-col rounded-2xl border border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
      {/* Top Studio Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-neutral-100 px-4 py-3 dark:border-neutral-800">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="inline-flex items-center gap-1 rounded-full border border-violet-200 bg-violet-50 px-2.5 py-0.5 text-[11px] font-semibold text-violet-700 dark:border-violet-800/60 dark:bg-violet-950/50 dark:text-violet-300">
            <Sparkles className="h-3 w-3" />
            AI-Generated Preview
          </span>
          {activeJob?.cache_hit && (
            <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700 dark:border-emerald-800/60 dark:bg-emerald-950/40 dark:text-emerald-300">
              <DatabaseZap className="h-3 w-3" />
              Cache Hit
            </span>
          )}
          {succeededResult && (
            <span className="inline-flex items-center gap-1 rounded-full border border-neutral-200 bg-neutral-50 px-2.5 py-0.5 text-[11px] font-medium text-neutral-700 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300">
              <ShieldCheck className="h-3 w-3" />
              {succeededResult.provenance_status}
            </span>
          )}
        </div>

        <div className="flex items-center gap-1.5">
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
              Result
            </button>
          </div>

          <div className="inline-flex items-center rounded-xl border border-neutral-200 bg-neutral-50 p-0.5 dark:border-neutral-700 dark:bg-neutral-800">
            <button
              type="button"
              onClick={() => setZoom((z) => Math.max(100, z - 25))}
              disabled={zoom <= 100}
              className="rounded-lg p-1.5 text-neutral-600 transition hover:bg-white disabled:opacity-40 dark:text-neutral-300 dark:hover:bg-neutral-900"
              aria-label="Zoom out"
            >
              <ZoomOut className="h-3.5 w-3.5" />
            </button>
            <span className="px-1.5 text-[11px] font-semibold text-neutral-700 dark:text-neutral-200">
              {zoom}%
            </span>
            <button
              type="button"
              onClick={() => setZoom((z) => Math.min(150, z + 25))}
              disabled={zoom >= 150}
              className="rounded-lg p-1.5 text-neutral-600 transition hover:bg-white disabled:opacity-40 dark:text-neutral-300 dark:hover:bg-neutral-900"
              aria-label="Zoom in"
            >
              <ZoomIn className="h-3.5 w-3.5" />
            </button>
            {zoom > 100 && (
              <button
                type="button"
                onClick={() => setZoom(100)}
                className="rounded-lg p-1.5 text-neutral-500 hover:bg-white dark:hover:bg-neutral-900"
                aria-label="Reset zoom"
              >
                <Maximize2 className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Main Preview Viewport */}
      <div className="relative flex flex-1 flex-col items-center justify-center overflow-hidden bg-gradient-to-b from-neutral-100/80 to-neutral-50 px-4 pt-12 pb-4 dark:from-neutral-900 dark:to-neutral-950">
        <div className="absolute top-3 left-3 z-10 flex flex-wrap items-center gap-1.5">
          {person && (
            <span className="rounded-full bg-white/90 px-3 py-1 text-[11px] font-semibold text-neutral-800 shadow-xs backdrop-blur-xs dark:bg-neutral-900/90 dark:text-neutral-200">
              {person.name} · {person.validationStatus}
            </span>
          )}
          {upperGarment && (
            <span className="rounded-full bg-white/90 px-3 py-1 text-[11px] font-medium text-neutral-700 shadow-xs backdrop-blur-xs dark:bg-neutral-900/90 dark:text-neutral-300">
              {upperGarment.name}
            </span>
          )}
        </div>

        <div className="relative flex h-[430px] w-full items-center justify-center overflow-auto sm:h-[500px]">
          <div
            className="relative flex items-center justify-center transition-transform duration-300 ease-out"
            style={{ transform: `scale(${zoom / 100})`, transformOrigin: 'center center' }}
          >
            <ImageWithFallback
              src={displayImage}
              alt={person ? `${person.name} preview` : 'Try-on viewport'}
              fallbackLabel="Upload a validated profile portrait to preview"
              onRefreshSrc={
                viewMode === 'current' && succeededResult
                  ? () => onRefreshResultUrl(succeededResult.id)
                  : undefined
              }
              className="max-h-[410px] w-auto rounded-2xl object-contain shadow-sm sm:max-h-[480px]"
            />
          </div>
        </div>

        {isRunning && activeJob && (
          <div className="absolute inset-0 z-20 flex flex-col items-center justify-center bg-white/80 backdrop-blur-xs dark:bg-neutral-950/80">
            <div className="flex flex-col items-center rounded-2xl border border-neutral-200 bg-white px-6 py-5 text-center shadow-lg dark:border-neutral-800 dark:bg-neutral-900">
              <Loader2 className="h-6 w-6 animate-spin text-violet-600" />
              <p className="mt-2.5 text-xs font-semibold capitalize text-neutral-900 dark:text-neutral-100">
                Try-On Status: {activeJob.status}
              </p>
              <span className="mt-1 text-[11px] text-neutral-500 dark:text-neutral-400">
                Provider: {activeJob.provider} ({activeJob.model_version})
              </span>
              {activeJob.status === 'queued' && (
                <button
                  type="button"
                  onClick={() => onCancel(activeJob.job_id)}
                  className="mt-3 inline-flex items-center gap-1 rounded-lg border border-neutral-200 px-3 py-1 text-xs font-medium text-neutral-700 hover:bg-neutral-50 dark:border-neutral-700 dark:text-neutral-200"
                >
                  <XCircle className="h-3.5 w-3.5 text-rose-500" /> Cancel Job
                </button>
              )}
            </div>
          </div>
        )}
      </div>

      {/* Honest Error / Provider Unavailable / Moderation Feedback */}
      {(errorMsg || (activeJob && activeJob.error) || exportError) && (
        <div
          role="alert"
          className="border-t border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800 dark:border-rose-900 dark:bg-rose-950/30 dark:text-rose-200"
        >
          <div className="flex items-start gap-2">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600 dark:text-rose-400" />
            <div>
              <p className="font-semibold">
                {activeJob?.error ? `${activeJob.error.code}` : 'Try-On Notice'}
              </p>
              <p className="mt-0.5">{exportError || activeJob?.error?.message || errorMsg}</p>
            </div>
          </div>
        </div>
      )}

      {/* Action Footer */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-neutral-100 bg-neutral-50/70 px-4 py-3 dark:border-neutral-800 dark:bg-neutral-900/60">
        <div className="text-[11px] text-neutral-500 dark:text-neutral-400">
          {blockingReason ||
            (succeededResult
              ? `Generated (${succeededResult.width_px}x${succeededResult.height_px}) · 7-day unsaved retention`
              : 'Ready for V1 upper-body try-on generation')}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {activeJob && (
            <button
              type="button"
              disabled={isRunning}
              onClick={() => onRegenerate(activeJob.job_id)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-neutral-200 bg-white px-3 py-2 text-xs font-semibold text-neutral-700 hover:bg-neutral-50 disabled:opacity-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Regenerate
            </button>
          )}
          {succeededResult && (
            <button
              type="button"
              disabled={exporting}
              onClick={() => void handleDownloadExport()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-neutral-200 bg-white px-3 py-2 text-xs font-semibold text-neutral-700 hover:bg-neutral-50 disabled:opacity-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200"
            >
              <Download className="h-3.5 w-3.5" />
              {exporting ? 'Preparing...' : 'Download Export'}
            </button>
          )}
          <button
            type="button"
            disabled={!canGenerate || isRunning}
            onClick={onGenerate}
            className="inline-flex items-center gap-1.5 rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-violet-700 disabled:opacity-50"
          >
            <Sparkles className="h-3.5 w-3.5" />
            {isRunning ? 'Running...' : 'Generate Try-On'}
          </button>
        </div>
      </div>
    </div>
  );
}
