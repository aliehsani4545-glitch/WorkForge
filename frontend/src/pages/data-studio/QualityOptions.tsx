import { SlidersHorizontal } from 'lucide-react';
import { useId, useState } from 'react';

import type { OutlierMethodName } from '@/api/types';
import { Button, Checkbox, Input, Select } from '@/components/ui';

import { DEFAULT_QUALITY_DRAFT, OUTLIER_DEFAULT_THRESHOLD, parseQualityOptions, type QualityOptionsDraft } from './qualityModel';

export interface QualityOptionsProps {
  draft: QualityOptionsDraft;
  onChange: (d: QualityOptionsDraft) => void;
  /** Columns of the latest record for the selected table; null when unknown. */
  columns: readonly string[] | null;
}

/** Collapsible analysis parameters, validated before a run. Values apply to the next Analyze. */
export function QualityOptions({ draft, onChange, columns }: QualityOptionsProps) {
  const [open, setOpen] = useState(false);
  const regionId = useId();
  const parsed = parseQualityOptions(draft);
  const errors = parsed.ok ? {} : parsed.errors;
  const set = (p: Partial<QualityOptionsDraft>) => onChange({ ...draft, ...p });
  const toggleKey = (c: string, on: boolean) =>
    set({ duplicateKeyColumns: on ? [...draft.duplicateKeyColumns, c] : draft.duplicateKeyColumns.filter((x) => x !== c) });
  const staleKeys = columns ? draft.duplicateKeyColumns.filter((c) => !columns.includes(c)) : [];
  const methods = [draft.pearson && 'pearson', draft.spearman && 'spearman'].filter(Boolean).join('+') || 'none';

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <Button
          size="sm"
          variant="ghost"
          icon={<SlidersHorizontal size={13} aria-hidden="true" />}
          aria-expanded={open}
          aria-controls={regionId}
          onClick={() => setOpen((o) => !o)}
        >
          Analysis options
        </Button>
        <span className="text-xs text-fg-subtle">
          duplicates by {draft.duplicateKeyColumns.length ? draft.duplicateKeyColumns.join(', ') : 'whole row'} · outliers {draft.outlierMethod}{' '}
          {draft.outlierThreshold || `${OUTLIER_DEFAULT_THRESHOLD[draft.outlierMethod]} (default)`} · correlations {methods} · missing {draft.missingWarn}/
          {draft.missingHigh}
        </span>
        {!parsed.ok && <span className="text-xs text-danger">Fix the options before analysing.</span>}
      </div>
      {open && (
        <div id={regionId} className="flex flex-col gap-3 rounded-md border border-line bg-surface-2 p-3">
          <fieldset className="flex flex-col gap-1">
            <legend className="text-xs font-medium text-fg-muted">Duplicate key columns</legend>
            {columns && columns.length > 0 ? (
              <div className="flex max-h-32 flex-wrap gap-x-4 gap-y-1 overflow-auto" data-testid="duplicate-key-columns">
                {columns.map((c) => (
                  <Checkbox key={c} label={c} checked={draft.duplicateKeyColumns.includes(c)} onChange={(on) => toggleKey(c, on)} />
                ))}
              </div>
            ) : (
              <p className="text-xs text-fg-subtle">Columns become selectable after the first analysis of this table.</p>
            )}
            <p className="text-xs text-fg-subtle">None selected = whole-row exact duplicates.</p>
            {staleKeys.length > 0 && (
              <p className="text-xs text-warning">
                Not in this table: {staleKeys.join(', ')}.{' '}
                <button type="button" className="underline" onClick={() => set({ duplicateKeyColumns: draft.duplicateKeyColumns.filter((c) => columns!.includes(c)) })}>
                  Remove
                </button>
              </p>
            )}
          </fieldset>
          <div className="flex flex-wrap items-start gap-3">
            <div className="w-44">
              <Select<OutlierMethodName>
                label="Outlier method"
                value={draft.outlierMethod}
                onChange={(m) => set({ outlierMethod: m })}
                options={[
                  { value: 'iqr', label: 'IQR fences' },
                  { value: 'mad', label: 'MAD (modified z-score)' },
                ]}
              />
            </div>
            <div className="w-52">
              <Input
                label={draft.outlierMethod === 'iqr' ? 'IQR multiplier k' : 'Modified z-score cutoff'}
                inputMode="decimal"
                placeholder={`default ${OUTLIER_DEFAULT_THRESHOLD[draft.outlierMethod]}`}
                value={draft.outlierThreshold}
                onChange={(e) => set({ outlierThreshold: e.target.value })}
                error={errors.outlierThreshold}
                hint="Greater than 0. Empty = default."
              />
            </div>
            <fieldset className="flex flex-col gap-1">
              <legend className="text-xs font-medium text-fg-muted">Correlation methods</legend>
              <Checkbox label="Pearson" checked={draft.pearson} onChange={(v) => set({ pearson: v })} />
              <Checkbox label="Spearman" checked={draft.spearman} onChange={(v) => set({ spearman: v })} />
            </fieldset>
            <div className="w-44">
              <Input
                label="Missing: warn fraction"
                inputMode="decimal"
                value={draft.missingWarn}
                onChange={(e) => set({ missingWarn: e.target.value })}
                error={errors.missingWarn}
                hint="0–1, default 0.05"
              />
            </div>
            <div className="w-44">
              <Input
                label="Missing: high fraction"
                inputMode="decimal"
                value={draft.missingHigh}
                onChange={(e) => set({ missingHigh: e.target.value })}
                error={errors.missingHigh}
                hint="0–1, default 0.30"
              />
            </div>
            <div className="pt-5">
              <Button size="sm" variant="ghost" onClick={() => onChange(DEFAULT_QUALITY_DRAFT)}>
                Reset to defaults
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
