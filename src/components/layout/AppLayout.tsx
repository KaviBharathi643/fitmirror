import React, { useState } from 'react';
import { CheckCircle2, AlertTriangle, X } from 'lucide-react';
import { useAppStore } from '@/store/useAppStore';
import { Sidebar } from './Sidebar';
import { TopBar } from './TopBar';

interface AppLayoutProps {
  pageTitle: string;
  children: React.ReactNode;
}

export function AppLayout({ pageTitle, children }: AppLayoutProps) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const lastDeletionReceipt = useAppStore((s) => s.lastDeletionReceipt);
  const clearDeletionReceipt = useAppStore((s) => s.clearDeletionReceipt);
  const globalError = useAppStore((s) => s.globalError);
  const clearGlobalError = useAppStore((s) => s.clearGlobalError);

  return (
    <div className="flex min-h-screen bg-neutral-50 text-neutral-900 dark:bg-neutral-950 dark:text-neutral-100">
      <Sidebar mobileOpen={mobileOpen} onCloseMobile={() => setMobileOpen(false)} />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar pageTitle={pageTitle} onOpenMobileSidebar={() => setMobileOpen(true)} />
        <main className="flex-1 p-4 sm:p-6 lg:p-7">
          {globalError && (
            <div
              role="alert"
              className="mx-auto mb-4 flex max-w-7xl items-center justify-between gap-3 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200"
            >
              <span className="flex items-center gap-2">
                <AlertTriangle className="h-4 w-4 shrink-0" />
                {globalError}
              </span>
              <button
                type="button"
                onClick={clearGlobalError}
                className="rounded-lg p-1 hover:bg-rose-100 dark:hover:bg-rose-900"
                aria-label="Dismiss error"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          {lastDeletionReceipt && (
            <div className="mx-auto mb-4 flex max-w-7xl items-center justify-between gap-3 rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200">
              <span className="flex items-center gap-2">
                <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
                <span>
                  Access revoked immediately for <strong>{lastDeletionReceipt.target_type}</strong>.
                  Permanent storage &amp; database purge queued (request{' '}
                  <code>{lastDeletionReceipt.deletion_request_id.slice(0, 8)}</code>, SLA target:{' '}
                  {new Date(lastDeletionReceipt.sla_deadline_at).toLocaleString()}).
                </span>
              </span>
              <button
                type="button"
                onClick={clearDeletionReceipt}
                className="rounded-lg p-1 hover:bg-emerald-100 dark:hover:bg-emerald-900"
                aria-label="Dismiss notice"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          {children}
        </main>
      </div>
    </div>
  );
}
