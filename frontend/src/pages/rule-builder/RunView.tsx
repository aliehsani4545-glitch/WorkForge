import { ChevronDown, ChevronRight } from 'lucide-react';
import { Fragment, useState } from 'react';

import type { RuleResult, RuleRun, Violation } from '@/api/types';
import { Badge, KeyValueList, cn } from '@/components/ui';
import { SeverityBadge } from '@/pages/data-studio/FindingsTable';
import { fmtNum, fmtValue } from '@/pages/data-studio/qualityModel';
import { formatElapsedMs } from '@/pages/file-explorer/inspectionModel';
import { formatDateTime } from '@/lib/format';

import { STATUS_TONE } from './ruleModel';

function ViolationsSample({ result }: { result: RuleResult }) {
  const shown = result.violations.slice(0, 50);
  const rest = result.violations.length - shown.length;
  return (
    <div className="flex flex-col gap-1" data-testid={`violations-${result.rule_id}`}>
      <table className="w-full text-xs">
        <caption className="sr-only">Violations of {result.rule_name}</caption>
        <thead>
          <tr className="text-[11px] text-fg-subtle uppercase">
            <th scope="col" className="py-0.5 text-left font-semibold">Row / group</th>
            <th scope="col" className="py-0.5 text-left font-semibold">Values</th>
          </tr>
        </thead>
        <tbody>
          {shown.map((v: Violation, i) => (
            <tr key={i} className="border-t border-line">
              <td className="py-0.5 pr-3 font-mono">
                {v.row_index !== null
                  ? `row ${v.row_index}`
                  : v.group
                    ? Object.entries(v.group)
                        .map(([k, x]) => `${k}=${fmtValue(x)}`)
                        .join(', ')
                    : 'table'}
              </td>
              <td className="py-0.5 font-mono">
                {Object.entries(v.values)
                  .map(([k, x]) => `${k}=${fmtValue(x)}`)
                  .join(' · ')}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {(rest > 0 || result.violations_truncated) && (
        <p className="text-[11px] text-fg-muted">
          Showing {shown.length.toLocaleString()} of {result.violation_count.toLocaleString()} violations
          {result.violations_truncated && ' (the stored sample is capped at 1000)'}.
        </p>
      )}
      <p className="text-[11px] text-fg-subtle">Row indices are 0-based data rows of the bound table.</p>
    </div>
  );
}

function ErrorDetail({ error }: { error: Record<string, unknown> }) {
  return (
    <p className="text-xs text-fg" data-testid="result-error">
      <span className="font-mono text-danger">{String(error.code ?? 'error')}</span>: {String(error.message ?? JSON.stringify(error))}
    </p>
  );
}

export function RunView({ run, fileName }: { run: RuleRun; fileName: (id: string) => string | undefined }) {
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set());
  const toggle = (id: string) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const totals = [
    { key: 'hard', label: 'Hard violations', value: run.hard_violations.toLocaleString(), flagged: run.hard_violations > 0 },
    { key: 'penalty', label: 'Soft penalty', value: fmtNum(run.soft_penalty), flagged: run.soft_penalty > 0 },
    { key: 'passed', label: 'Rules passed', value: run.rules_passed.toLocaleString(), flagged: false },
    { key: 'violated', label: 'Rules violated', value: run.rules_violated.toLocaleString(), flagged: run.rules_violated > 0 },
    { key: 'errored', label: 'Rules errored', value: run.rules_errored.toLocaleString(), flagged: run.rules_errored > 0 },
  ];
  return (
    <div className="flex flex-col gap-3" data-testid="run-view">
      <p className="text-xs text-fg-muted">
        Run <span className="font-mono">{run.run_id}</span> · {formatDateTime(run.created_at)}
      </p>
      <ul className="grid grid-cols-2 gap-2 sm:grid-cols-5" aria-label="Run totals">
        {totals.map((t) => (
          <li key={t.key} data-testid={`total-${t.key}`} className={cn('rounded-lg border bg-surface px-3 py-2', t.flagged ? 'border-warning/60' : 'border-line')}>
            <p className="text-[11px] font-medium tracking-wide text-fg-subtle uppercase">{t.label}</p>
            <p className={cn('mt-0.5 text-xl font-semibold tabular', t.flagged ? 'text-warning' : 'text-fg')}>{t.value}</p>
          </li>
        ))}
      </ul>
      <div className="overflow-auto">
        <table className="w-full border-collapse text-[13px]" aria-label="Rule results">
          <thead className="bg-surface-2">
            <tr className="text-[11px] font-semibold tracking-wide text-fg-subtle uppercase">
              <th scope="col" className="w-8 border-b border-line px-2 py-1.5">
                <span className="sr-only">Expand</span>
              </th>
              <th scope="col" className="border-b border-line px-2 py-1.5 text-left">Rule</th>
              <th scope="col" className="border-b border-line px-2 py-1.5 text-left">Status</th>
              <th scope="col" className="border-b border-line px-2 py-1.5 text-left">Constraint</th>
              <th scope="col" className="border-b border-line px-2 py-1.5 text-left">Severity</th>
              <th scope="col" className="border-b border-line px-2 py-1.5 text-right">Evaluated</th>
              <th scope="col" className="border-b border-line px-2 py-1.5 text-right">Violations</th>
              <th scope="col" className="border-b border-line px-2 py-1.5 text-right">Penalty</th>
              <th scope="col" className="border-b border-line px-2 py-1.5 text-right">Time</th>
            </tr>
          </thead>
          <tbody>
            {run.results.map((r) => {
              const expandable = r.violations.length > 0 || !!r.error;
              const isOpen = open.has(r.rule_id);
              return (
                <Fragment key={r.rule_id}>
                  <tr className="border-b border-line align-top">
                    <td className="px-2 py-1.5">
                      {expandable && (
                        <button
                          type="button"
                          aria-expanded={isOpen}
                          aria-label={`${isOpen ? 'Hide' : 'Show'} details for ${r.rule_name}`}
                          onClick={() => toggle(r.rule_id)}
                          className="rounded p-0.5 text-fg-muted hover:bg-surface-3 hover:text-fg"
                        >
                          {isOpen ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronRight size={14} aria-hidden="true" />}
                        </button>
                      )}
                    </td>
                    <td className="max-w-md px-2 py-1.5">
                      <p className="font-medium text-fg">
                        {r.rule_name} <span className="text-xs font-normal text-fg-subtle">v{r.rule_version}</span>
                      </p>
                      <p className="text-xs text-fg-muted">{r.explanation}</p>
                    </td>
                    <td className="px-2 py-1.5" data-testid={`status-${r.rule_id}`}>
                      <Badge tone={STATUS_TONE[r.status]} dot>
                        {r.status}
                      </Badge>
                    </td>
                    <td className="px-2 py-1.5">{r.constraint}</td>
                    <td className="px-2 py-1.5">
                      <SeverityBadge severity={r.severity} />
                    </td>
                    <td className="px-2 py-1.5 text-right tabular">{r.evaluated_count.toLocaleString()}</td>
                    <td className="px-2 py-1.5 text-right tabular">{r.violation_count.toLocaleString()}</td>
                    <td className="px-2 py-1.5 text-right tabular">{r.constraint === 'soft' ? fmtNum(r.penalty) : '—'}</td>
                    <td className="px-2 py-1.5 text-right text-xs text-fg-muted tabular">{formatElapsedMs(r.elapsed_ms)}</td>
                  </tr>
                  {isOpen && (
                    <tr className="border-b border-line bg-surface-2">
                      <td />
                      <td colSpan={8} className="px-2 py-2">
                        {r.error && <ErrorDetail error={r.error} />}
                        {r.violations.length > 0 && <ViolationsSample result={r} />}
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
      <section aria-label="Data fingerprints" className="flex flex-col gap-1">
        <h3 className="text-xs font-semibold tracking-wide text-fg uppercase">Data fingerprints</h3>
        {Object.keys(run.data_fingerprints).length === 0 ? (
          <p className="text-xs text-fg-muted">No data was read.</p>
        ) : (
          <KeyValueList
            items={Object.entries(run.data_fingerprints).map(([fid, sha]) => ({
              label: fileName(fid) ? `${fileName(fid)} (${fid})` : fid,
              value: <span className="break-all select-all">{sha}</span>,
              mono: true,
            }))}
          />
        )}
      </section>
    </div>
  );
}
