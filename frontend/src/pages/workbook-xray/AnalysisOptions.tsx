import { SlidersHorizontal } from 'lucide-react';
import { useId, useState } from 'react';

import { XRAY_PARAM_BOUNDS, type AnalysisMode } from '@/api/types';
import { Button, Input, Select, Textarea } from '@/components/ui';

import { DEFAULT_OPTIONS_DRAFT, isDefaultDraft, parsePriorityRanges, parseXRayOptions, type XRayOptionsDraft } from './xrayModel';

export interface AnalysisOptionsProps {
  draft: XRayOptionsDraft;
  onChange: (d: XRayOptionsDraft) => void;
}

const MODE_OPTIONS: ReadonlyArray<{ value: AnalysisMode; label: string }> = [
  { value: 'deep', label: 'Deep (thorough, slower)' },
  { value: 'fast', label: 'Fast (limited, marked incomplete)' },
];

/** Inline, collapsible analysis parameters. Values apply to the next Analyze / Re-analyze. */
export function AnalysisOptions({ draft, onChange }: AnalysisOptionsProps) {
  const [open, setOpen] = useState(false);
  const regionId = useId();
  const parsed = parseXRayOptions(draft);
  const errors = parsed.ok ? {} : parsed.errors;
  const isDefault = isDefaultDraft(draft);
  const mode = draft.mode ?? 'deep';
  const pr = parsePriorityRanges(draft.priorityRanges);
  const prCount = typeof pr === 'string' ? 0 : pr.length;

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
          {mode === 'deep' ? 'Deep' : 'Fast'} · min_neighbors {draft.minNeighbors || '—'} · max_formulas {draft.maxFormulas || '—'}
          {prCount > 0 && ` · ${prCount} priority range(s)`}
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
          <div className="w-72">
            <Select<AnalysisMode>
              label="Analysis mode"
              value={mode}
              options={MODE_OPTIONS}
              onChange={(m) => onChange({ ...draft, mode: m })}
              hint={mode === 'deep'
                ? 'Deep: full range-expansion budget and cell-level propagation of unknown cached values. A very large workbook can still use up the budget; the result then says it is incomplete.'
                : 'Fast: smaller expansion budget and no unknown propagation; the result is marked incomplete. Parsing the file takes the same time in both modes.'}
            />
          </div>
          <div className="w-full max-w-xl">
            <Textarea
              label="Priority ranges (one per line)"
              rows={3}
              placeholder="Sheet1!A1:H500"
              value={draft.priorityRanges ?? ''}
              onChange={(e) => onChange({ ...draft, priorityRanges: e.target.value })}
              error={errors.priorityRanges}
              hint={`Ranges to expand into cell-level dependencies first, before the budget runs out (at most ${XRAY_PARAM_BOUNDS.priority_ranges.max}).`}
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
