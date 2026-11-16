import { SlidersHorizontal } from 'lucide-react';
import { useId, useState } from 'react';

import { XRAY_PARAM_BOUNDS } from '@/api/types';
import { Button, Input } from '@/components/ui';

import { DEFAULT_OPTIONS_DRAFT, parseXRayOptions, type XRayOptionsDraft } from './xrayModel';

export interface AnalysisOptionsProps {
  draft: XRayOptionsDraft;
  onChange: (d: XRayOptionsDraft) => void;
}

/** Inline, collapsible analysis parameters. Values apply to the next Analyze / Re-analyze. */
export function AnalysisOptions({ draft, onChange }: AnalysisOptionsProps) {
  const [open, setOpen] = useState(false);
  const regionId = useId();
  const parsed = parseXRayOptions(draft);
  const errors = parsed.ok ? {} : parsed.errors;
  const isDefault = draft.minNeighbors === DEFAULT_OPTIONS_DRAFT.minNeighbors && draft.maxFormulas === DEFAULT_OPTIONS_DRAFT.maxFormulas;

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
          min_neighbors {draft.minNeighbors || '—'} · max_formulas {draft.maxFormulas || '—'}
          {!isDefault && ' (custom)'}
        </span>
        {!parsed.ok && <span className="text-xs text-danger">Fix the options before analysing.</span>}
      </div>
      {open && (
        <div id={regionId} className="flex flex-wrap items-start gap-3 rounded-md border border-line bg-surface-2 p-3">
          <div className="w-56">
            <Input
              label="Minimum matching neighbours"
              inputMode="numeric"
              value={draft.minNeighbors}
              onChange={(e) => onChange({ ...draft, minNeighbors: e.target.value })}
              error={errors.minNeighbors}
              hint={`How many neighbours must share a form before a differing formula is flagged (${XRAY_PARAM_BOUNDS.min_neighbors.min}–${XRAY_PARAM_BOUNDS.min_neighbors.max}).`}
            />
          </div>
          <div className="w-56">
            <Input
              label="Maximum formulas returned"
              inputMode="numeric"
              value={draft.maxFormulas}
              onChange={(e) => onChange({ ...draft, maxFormulas: e.target.value })}
              error={errors.maxFormulas}
              hint={`Caps how many formulas are listed in the result (0–${XRAY_PARAM_BOUNDS.max_formulas.max.toLocaleString()}).`}
            />
          </div>
          <div className="pt-5">
            <Button size="sm" variant="ghost" onClick={() => onChange(DEFAULT_OPTIONS_DRAFT)} disabled={isDefault}>
              Reset to defaults
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
