import type { FormulaChange, WorkbookFormulaDiff } from '@/api/types';
import { Badge, EmptyState, KeyValueList, type Column } from '@/components/ui';
import { DiagnosticsPanel } from '@/pages/file-explorer/DiagnosticsPanel';

import { CappedTable } from './CappedTable';
import { HonestyBanner } from './XRayBanners';

function FormulaText({ v, missing }: { v: string | null; missing: string }) {
  if (v === null) return <span className="text-xs text-fg-subtle italic">{missing}</span>;
  return <code className="font-mono text-xs break-all text-fg">{v}</code>;
}

const CHANGE_COLUMNS: ReadonlyArray<Column<FormulaChange>> = [
  { key: 'sheet', header: 'Sheet', render: (c) => <span className="break-all">{c.sheet}</span> },
  { key: 'cell', header: 'Cell', render: (c) => <code className="font-mono text-xs">{c.cell}</code> },
  { key: 'left', header: 'Left formula', render: (c) => <FormulaText v={c.left} missing="(added)" /> },
  { key: 'right', header: 'Right formula', render: (c) => <FormulaText v={c.right} missing="(removed)" /> },
  {
    key: 'pattern',
    header: 'Pattern changed',
    render: (c) => (c.pattern_changed ? <Badge tone="warning">yes</Badge> : <Badge>no (references shifted)</Badge>),
  },
];

function SheetList({ names, empty }: { names: readonly string[]; empty: string }) {
  if (names.length === 0) return <span className="text-fg-muted">{empty}</span>;
  return <span className="break-all">{names.join(', ')}</span>;
}

export function DiffView({ diff }: { diff: WorkbookFormulaDiff }) {
  return (
    <div className="flex flex-col gap-3" data-testid="diff-view">
      <HonestyBanner />
      <KeyValueList
        items={[
          { label: 'Left (older)', value: <span className="break-all">{diff.left_file}</span> },
          { label: 'Right (newer)', value: <span className="break-all">{diff.right_file}</span> },
          { label: 'Sheets added', value: <SheetList names={diff.sheets_added} empty="none" /> },
          { label: 'Sheets removed', value: <SheetList names={diff.sheets_removed} empty="none" /> },
        ]}
      />
      <ul className="grid grid-cols-3 gap-2" aria-label="Formula change counts">
        {[
          { k: 'added', label: 'Formulas added', v: diff.formulas_added },
          { k: 'removed', label: 'Formulas removed', v: diff.formulas_removed },
          { k: 'changed', label: 'Formulas changed', v: diff.formulas_changed },
        ].map((c) => (
          <li key={c.k} className="rounded-lg border border-line px-3 py-2" data-testid={`diff-count-${c.k}`}>
            <p className="text-[11px] font-medium tracking-wide text-fg-subtle uppercase">{c.label}</p>
            <p className="mt-0.5 text-xl font-semibold text-fg tabular">{c.v.toLocaleString()}</p>
          </li>
        ))}
      </ul>
      {diff.changes_truncated && (
        <p className="text-xs text-warning" data-testid="diff-truncated">
          The change list is truncated: only the first {diff.changes.length.toLocaleString()} changes were returned.
        </p>
      )}
      {diff.changes.length === 0 ? (
        <EmptyState compact title="No formula changes" description="Both workbooks have the same formulas in the same cells." />
      ) : (
        <CappedTable caption="Formula changes" columns={CHANGE_COLUMNS} rows={diff.changes} rowKey={(c, i) => `${c.sheet}!${c.cell}:${i}`} testId="diff-changes" />
      )}
      {diff.diagnostics.length > 0 && <DiagnosticsPanel diagnostics={diff.diagnostics} emptyDescription="The comparison reported no diagnostics." />}
    </div>
  );
}
