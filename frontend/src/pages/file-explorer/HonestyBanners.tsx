import { Calculator, FileWarning, Info, ShieldAlert, type LucideIcon } from 'lucide-react';
import type { ReactNode } from 'react';

import type { FileInspection } from '@/api/types';
import { cn } from '@/components/ui';

import { HONESTY_TEXT, honestyFlags } from './inspectionModel';

function Banner({ tone, icon: Icon, children, testId }: { tone: 'warning' | 'info' | 'danger'; icon: LucideIcon; children: ReactNode; testId: string }) {
  return (
    <div
      role="note"
      data-testid={testId}
      className={cn(
        'flex items-start gap-2.5 rounded-md border px-3 py-2 text-[13px] text-fg',
        tone === 'warning' && 'border-warning/50 bg-warning-soft',
        tone === 'danger' && 'border-danger/50 bg-danger-soft',
        tone === 'info' && 'border-info/40 bg-info-soft',
      )}
    >
      <Icon
        size={16}
        aria-hidden="true"
        className={cn('mt-0.5 shrink-0', tone === 'warning' && 'text-warning', tone === 'danger' && 'text-danger', tone === 'info' && 'text-info')}
      />
      <p className="min-w-0">{children}</p>
    </div>
  );
}

/** Non-dismissable statements about what the shown values are and are not. */
export function HonestyBanners({ inspection }: { inspection: FileInspection }) {
  const f = honestyFlags(inspection);
  if (!f.excelCached && f.missingCachedCount <= 0 && !f.hasMacros && !f.heuristic) return null;
  return (
    <div className="flex flex-col gap-2" aria-label="Data honesty notices">
      {f.excelCached && (
        <Banner tone="warning" icon={Calculator} testId="banner-excel-cached">
          {HONESTY_TEXT.excelCached}
        </Banner>
      )}
      {f.missingCachedCount > 0 && (
        <Banner tone="warning" icon={FileWarning} testId="banner-missing-cached">
          {HONESTY_TEXT.missingCached(f.missingCachedCount, f.emptyTextCount)}
        </Banner>
      )}
      {f.hasMacros && (
        <Banner tone="danger" icon={ShieldAlert} testId="banner-macros">
          {HONESTY_TEXT.macros}
        </Banner>
      )}
      {f.heuristic && (
        <Banner tone="info" icon={Info} testId="banner-heuristic">
          {HONESTY_TEXT.heuristic}
        </Banner>
      )}
    </div>
  );
}
