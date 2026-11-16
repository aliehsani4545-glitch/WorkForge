import { Search, TriangleAlert } from 'lucide-react';
import { useRef, useState, type FormEvent } from 'react';

import { useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { ErrorBody, FormulaPatternComparison, SheetSummary } from '@/api/types';
import { Badge, Button, EmptyState, ErrorState, Input, KeyValueList, Panel, Select, type Column } from '@/components/ui';

import { CappedTable, Mono } from './CappedTable';
import { POTENTIAL_PROBLEM_LABEL, triState, validateA1 } from './xrayModel';

export interface PatternCheckToolProps {
  projectId: string;
  fileId: string;
  sheets: readonly SheetSummary[];
}

type Comparable = Record<string, string>;

const COMPARABLE_COLUMNS: ReadonlyArray<Column<Comparable>> = [
  { key: 'cell', header: 'Cell', render: (c) => <Mono>{c.cell ?? ''}</Mono> },
  { key: 'formula', header: 'Formula', render: (c) => <Mono>{c.formula ?? ''}</Mono> },
  { key: 'normalized', header: 'Normalized', render: (c) => <Mono>{c.normalized ?? ''}</Mono> },
];

function DiffersBadge({ v }: { v: boolean | null | undefined }) {
  const t = triState(v);
  return <Badge tone={t === 'Yes' ? 'warning' : t === 'No' ? 'success' : 'neutral'}>{t}</Badge>;
}

export function PatternResult({ result }: { result: FormulaPatternComparison }) {
  if (!result.exists) {
    return (
      <EmptyState
        compact
        title={`No formula in ${result.sheet}!${result.cell}`}
        description="The cell is empty or holds a constant, so there is no formula pattern to compare."
      />
    );
  }
  const flagged = result.flagged_inconsistency;
  return (
    <div className="flex flex-col gap-3" data-testid="pattern-result">
      <KeyValueList
        items={[
          { label: 'Cell', value: `${result.sheet}!${result.cell}`, mono: true },
          { label: 'Formula', value: result.formula ?? '—', mono: true },
          { label: 'Normalized', value: result.normalized ?? '—', mono: true },
          {
            label: 'Column majority',
            value: result.column_majority_normalized
              ? `${result.column_majority_normalized} (${result.column_majority_count} of ${result.column_run.length} in run)`
              : 'none',
            mono: true,
          },
          { label: 'Differs from column', value: <DiffersBadge v={result.differs_from_column_majority} /> },
          {
            label: 'Row majority',
            value: result.row_majority_normalized ? `${result.row_majority_normalized} (${result.row_majority_count} of ${result.row_run.length} in run)` : 'none',
            mono: true,
          },
          { label: 'Differs from row', value: <DiffersBadge v={result.differs_from_row_majority} /> },
        ]}
      />
      {flagged ? (
        <div className="rounded-md border border-warning/50 bg-warning-soft px-3 py-2 text-[13px]" data-testid="pattern-flagged">
          <p className="flex items-center gap-1.5 font-medium text-fg">
            <TriangleAlert size={14} aria-hidden="true" className="text-warning" />
            {POTENTIAL_PROBLEM_LABEL}: flagged as an inconsistent formula ({flagged.direction})
          </p>
          <p className="mt-0.5 text-xs text-fg-muted">{flagged.explanation}</p>
        </div>
      ) : (
        <p className="text-xs text-fg-muted">This cell is not flagged as an inconsistency under the analysis parameters.</p>
      )}
      <div>
        <h3 className="mb-1.5 text-[11px] font-semibold tracking-wide text-fg-subtle uppercase">Comparable cells (evidence)</h3>
        {result.comparable_cells.length === 0 ? (
          <p className="text-xs text-fg-muted">No neighbouring formula cells to compare with.</p>
        ) : (
          <CappedTable
            caption="Comparable cells"
            columns={COMPARABLE_COLUMNS}
            rows={result.comparable_cells}
            rowKey={(c, i) => `${c.cell ?? ''}:${i}`}
            testId="pattern-comparable"
          />
        )}
      </div>
    </div>
  );
}

/** Deterministic check: does the formula at a cell differ from comparable cells? */
export function PatternCheckTool({ projectId, fileId, sheets }: PatternCheckToolProps) {
  const ready = useBackendStatus().state === 'ready';
  const [sheet, setSheet] = useState(sheets[0]?.name ?? '');
  const [cell, setCell] = useState('');
  const [validation, setValidation] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<(ErrorBody & { status: number }) | null>(null);
  const [result, setResult] = useState<FormulaPatternComparison | null>(null);
  const reqId = useRef(0);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const v = validateA1(cell);
    if (!v.ok) {
      setValidation(v.error);
      return;
    }
    if (!sheet) {
      setValidation('Choose a sheet.');
      return;
    }
    setValidation(null);
    setError(null);
    setLoading(true);
    const id = ++reqId.current;
    const r = await endpoints.getFormulaPattern(projectId, fileId, sheet, v.cell);
    if (id !== reqId.current) return;
    setLoading(false);
    if (r.ok) setResult(r.data);
    else {
      setResult(null);
      setError({ ...r.error, status: r.status });
    }
  };

  return (
    <Panel title="Pattern check" subtitle="Compare one cell's formula with its row and column neighbours">
      {sheets.length === 0 ? (
        <EmptyState compact title="No sheets" description="The analysis reported no worksheets." />
      ) : (
        <div className="flex flex-col gap-3">
          <form className="flex flex-wrap items-start gap-3" onSubmit={(e) => void submit(e)} noValidate>
            <div className="w-56">
              <Select label="Sheet" value={sheet} onChange={setSheet} options={sheets.map((s) => ({ value: s.name, label: s.name }))} />
            </div>
            <div className="w-36">
              <Input
                label="Cell"
                placeholder="G24"
                value={cell}
                onChange={(e) => {
                  setCell(e.target.value);
                  if (validation) setValidation(null);
                }}
                error={validation}
                autoComplete="off"
                spellCheck={false}
              />
            </div>
            <div className="pt-5">
              <Button type="submit" size="md" variant="secondary" icon={<Search size={14} aria-hidden="true" />} loading={loading} disabled={!ready}>
                Check pattern
              </Button>
            </div>
          </form>
          {error && <ErrorState compact title="Pattern check failed" code={error.code} message={error.message} status={error.status} />}
          {result && !error && <PatternResult result={result} />}
        </div>
      )}
    </Panel>
  );
}
