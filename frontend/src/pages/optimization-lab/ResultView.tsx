/**
 * One stored optimization result: what is proven (status, objective, bound, gap), the solution, binding
 * constraints, sensitivity, alternatives, baseline comparison and the infeasibility explanation.
 */
import { useState } from 'react';

import type { OptimizationResultPayload } from '@/api/optimizationTypes';
import type { AnalysisResult } from '@/api/resultsTypes';
import { Badge, Checkbox, KeyValueList, Tabs } from '@/components/ui';

import { QUALITY_TEXT, QUALITY_TONE, fmt, fmtGap, senseSymbol } from './optimizationModel';

type Tab = 'solution' | 'constraints' | 'sensitivity' | 'alternatives' | 'tradeoff' | 'baseline' | 'conflict' | 'explanation';
const MAX_ROWS = 500;

function SolutionTab({ p }: { p: OptimizationResultPayload }) {
  const [nonzero, setNonzero] = useState(p.variables.length > 30);
  const rows = p.variables.filter((v) => !nonzero || (v.value !== null && v.value !== 0));
  return (
    <div className="flex flex-col gap-2">
      <Checkbox label="Only non-zero values" checked={nonzero} onChange={setNonzero} />
      <table className="w-full text-xs" aria-label="Solution values">
        <thead><tr className="text-left text-fg-subtle"><th className="py-1">Variable</th><th>Kind</th><th className="text-right">Value</th><th className="text-right">Bounds</th><th className="text-right">Reduced cost</th></tr></thead>
        <tbody>
          {rows.slice(0, MAX_ROWS).map((v) => (
            <tr key={v.name} className="border-t border-line">
              <td className="py-1"><span className="font-mono">{v.name}</span>{v.label && v.label !== v.name && <span className="ml-1 text-fg-muted">{v.label}</span>}</td>
              <td>{v.kind}</td>
              <td className="text-right tabular">{fmt(v.value)}</td>
              <td className="text-right text-fg-muted">[{v.lower ?? '-∞'}, {v.upper ?? '∞'}]{v.at_bound ? ` at ${v.at_bound}` : ''}</td>
              <td className="text-right tabular">{v.reduced_cost === null || v.reduced_cost === undefined ? '—' : fmt(v.reduced_cost)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length > MAX_ROWS && <p className="text-[11px] text-fg-subtle">{rows.length - MAX_ROWS} more rows in the stored result.</p>}
      {p.objectives.length > 0 && (
        <p className="text-xs text-fg-muted">Objectives: {p.objectives.map((o) => `${o.label ?? o.name} (${o.sense}, weight ${o.weight}, priority ${o.priority}) = ${fmt(o.value)}`).join('; ')}</p>
      )}
    </div>
  );
}

function ConstraintsTab({ p }: { p: OptimizationResultPayload }) {
  const sorted = [...p.constraints].sort((a, b) => Number(b.binding) - Number(a.binding) || b.violation - a.violation);
  return (
    <table className="w-full text-xs" aria-label="Constraints at the solution">
      <thead><tr className="text-left text-fg-subtle"><th className="py-1">Constraint</th><th>Type</th><th className="text-right">Activity</th><th className="text-right">Limit</th><th className="text-right">Slack</th><th>State</th></tr></thead>
      <tbody>
        {sorted.slice(0, MAX_ROWS).map((c) => (
          <tr key={c.name} className="border-t border-line">
            <td className="py-1"><span className="font-mono">{c.name}</span>{c.label && <span className="ml-1 text-fg-muted">{c.label}</span>}</td>
            <td>{c.kind}</td>
            <td className="text-right tabular">{fmt(c.activity)}</td>
            <td className="text-right tabular">{senseSymbol(c.sense)} {fmt(c.rhs)}</td>
            <td className="text-right tabular">{fmt(c.slack)}</td>
            <td>
              {c.violation > 0 ? <Badge tone="warning">violated by {fmt(c.violation)} (penalty {fmt(c.penalty)})</Badge>
                : c.binding ? <Badge tone="accent">binding</Badge> : <span className="text-fg-subtle">slack</span>}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function SensitivityTab({ p }: { p: OptimizationResultPayload }) {
  return (
    <div className="flex flex-col gap-3 text-xs">
      <p className={p.sensitivity.available ? 'text-fg' : 'text-fg-muted'}>{p.sensitivity.reason}</p>
      {p.sensitivity.convention && <p className="text-fg-subtle">{p.sensitivity.convention}</p>}
      {p.sensitivity.available && (
        <table className="w-full" aria-label="Shadow prices">
          <thead><tr className="text-left text-fg-subtle"><th className="py-1">Constraint</th><th className="text-right">Shadow price</th></tr></thead>
          <tbody>{p.constraints.slice(0, MAX_ROWS).map((c) => <tr key={c.name} className="border-t border-line"><td className="py-1 font-mono">{c.name}</td><td className="text-right tabular">{fmt(c.dual)}</td></tr>)}</tbody>
        </table>
      )}
      {p.parametric.map((s, k) => (
        <div key={k}>
          <p className="font-medium text-fg">Parametric: {s.study.target} of {s.study.constraint ?? s.study.var}{s.study.objective ? ` in ${s.study.objective}` : ''} (current {fmt(s.base_value)})</p>
          <table className="w-full" aria-label={`Parametric study ${k + 1}`}>
            <thead><tr className="text-left text-fg-subtle"><th className="py-1">Value</th><th>Result</th><th className="text-right">Objective</th><th className="text-right">Bound</th></tr></thead>
            <tbody>{s.points.map((pt) => <tr key={pt.value} className="border-t border-line"><td className="py-1 tabular">{fmt(pt.value)}</td><td>{pt.label}</td><td className="text-right tabular">{fmt(pt.objective)}</td><td className="text-right tabular">{fmt(pt.best_bound)}</td></tr>)}</tbody>
          </table>
        </div>
      ))}
    </div>
  );
}

function AlternativesTab({ p }: { p: OptimizationResultPayload }) {
  return (
    <div className="flex flex-col gap-2 text-xs">
      {p.alternatives_note && <p className="text-fg-muted">{p.alternatives_note}</p>}
      {p.alternatives.map((a) => (
        <div key={a.rank} className="rounded-md border border-line p-2">
          <p className="font-medium text-fg">#{a.rank}: objective {fmt(a.objective)} <span className="font-normal text-fg-muted">({a.label})</span></p>
          <p className="text-fg-muted">Changed: {a.changed.slice(0, 20).map((c) => `${c.var} ${fmt(c.main)} → ${fmt(c.alternative)}`).join(', ')}{a.changed.length > 20 ? ' …' : ''}</p>
        </div>
      ))}
    </div>
  );
}

function TradeoffTab({ p }: { p: OptimizationResultPayload }) {
  const t = p.tradeoff!;
  return (
    <div className="flex flex-col gap-2 text-xs" data-testid="tradeoff-view">
      <p className="text-fg-muted">Optimise <span className="font-mono">{t.primary}</span> ({t.primary_sense}) while <span className="font-mono">{t.secondary}</span> ({t.secondary_sense}) is held to each limit.</p>
      <table className="w-full" aria-label="Trade-off points">
        <thead><tr className="text-left text-fg-subtle"><th className="py-1">#</th><th className="text-right">Limit</th><th className="text-right">{t.primary}</th><th className="text-right">{t.secondary}</th><th>Status</th><th>Check</th></tr></thead>
        <tbody>{t.points.map((pt) => (
          <tr key={pt.index} className="border-t border-line">
            <td className="py-1">{pt.index}</td><td className="text-right tabular">{pt.secondary_limit === null ? 'anchor' : fmt(pt.secondary_limit)}</td>
            <td className="text-right tabular">{fmt(pt.primary)}</td><td className="text-right tabular">{fmt(pt.secondary)}</td>
            <td>{pt.status}{pt.proven_optimal ? '' : ' (unproven)'}{pt.dominated ? ' · dominated' : ''}</td><td>{pt.verified ? 'verified' : 'not verified'}</td>
          </tr>))}</tbody>
      </table>
      {t.notes.length > 0 && <ul className="list-disc pl-5 text-fg-muted">{t.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}
    </div>
  );
}

function BaselineTab({ p }: { p: OptimizationResultPayload }) {
  const b = p.baseline!;
  const violated = b.constraints.filter((c) => (c.violation ?? 0) > 0);
  return (
    <div className="flex flex-col gap-2 text-xs" data-testid="baseline-view">
      <KeyValueList items={[
        { label: 'Baseline feasible', value: b.feasible === null ? 'unknown (values missing)' : b.feasible ? 'yes' : `no (${b.hard_violation_count} hard violation(s))` },
        { label: 'Baseline objective', value: fmt(b.combined_objective) },
        { label: 'Optimised objective', value: fmt(b.optimized_combined_objective) },
        { label: 'Improvement', value: fmt(b.improvement) },
        { label: 'Soft penalty (baseline)', value: fmt(b.soft_penalty) },
        { label: 'Values changed', value: b.changed_vars === null ? 'unknown' : String(b.changed_vars) },
      ]} />
      {b.missing_vars.length > 0 && <p className="text-warning">Missing values: {b.missing_vars.slice(0, 20).join(', ')}</p>}
      {b.unknown_vars.length > 0 && <p className="text-warning">Not in the model: {b.unknown_vars.slice(0, 20).join(', ')}</p>}
      {b.bound_violations.length > 0 && <p className="text-danger">Outside bounds: {b.bound_violations.slice(0, 20).join(', ')}</p>}
      {b.integrality_violations.length > 0 && <p className="text-danger">Not integer: {b.integrality_violations.slice(0, 20).join(', ')}</p>}
      {violated.length > 0 && <p className="text-danger">Violated: {violated.slice(0, 20).map((c) => `${c.name} (${c.kind}, by ${fmt(c.violation)})`).join(', ')}</p>}
    </div>
  );
}

function ConflictTab({ p }: { p: OptimizationResultPayload }) {
  const c = p.conflict!;
  return (
    <div className="flex flex-col gap-2 text-xs" data-testid="conflict-view">
      <p className="text-fg">{c.minimal ? 'Irreducible conflict' : 'Conflicting constraints (not proven minimal)'}: <span className="font-mono">{c.constraints.join(', ') || 'none identified'}</span></p>
      <p className="text-fg-muted">Method: {c.method}</p>
      {c.elastic.length > 0 && (
        <p className="text-fg-muted">Smallest relaxation found ({c.elastic_status}, total {fmt(c.elastic_total)}): {c.elastic.map((e) => `${e.name} by ${fmt(e.relaxation)}`).join(', ')}</p>
      )}
      <ul className="list-disc pl-5 text-fg-subtle">{c.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
    </div>
  );
}

function ExplanationTab({ p, result }: { p: OptimizationResultPayload; result: AnalysisResult }) {
  return (
    <div className="flex flex-col gap-2 text-xs">
      <p><span className="font-medium">Optimised:</span> {p.explanation.optimized}</p>
      <p><span className="font-medium">Under:</span> {p.explanation.constraints}</p>
      <p><span className="font-medium">Solver:</span> {p.explanation.solver}</p>
      {p.stages.length > 1 && (
        <table className="w-full" aria-label="Lexicographic levels">
          <thead><tr className="text-left text-fg-subtle"><th className="py-1">Level</th><th>Objectives</th><th>Status</th><th className="text-right">Objective</th><th className="text-right">Bound</th></tr></thead>
          <tbody>{p.stages.map((s) => <tr key={s.priority} className="border-t border-line"><td className="py-1">{s.priority}</td><td>{[...s.objectives, ...(s.includes_penalty ? ['soft penalty'] : [])].join(', ')}</td><td>{s.status}{s.time_limited ? ' (time limit)' : ''}</td><td className="text-right tabular">{fmt(s.objective)}</td><td className="text-right tabular">{fmt(s.best_bound)}</td></tr>)}</tbody>
        </table>
      )}
      <p className="font-medium">Limitations</p>
      <ul className="list-disc pl-5 text-fg-muted">{p.explanation.limitations.map((l, i) => <li key={i}>{l}</li>)}</ul>
      {p.notes.length > 0 && <ul className="list-disc pl-5 text-warning">{p.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}
      <p className="text-fg-subtle">Result {result.id} · model fingerprint {p.model_fingerprint.slice(0, 12)}… · seed {result.provenance.seed ?? '—'} · engine {p.engine_version}</p>
    </div>
  );
}

export function ResultView({ result, payload: p }: { result: AnalysisResult; payload: OptimizationResultPayload }) {
  const solved = p.status === 'optimal' || p.status === 'feasible';
  const [tab, setTab] = useState<Tab>(p.conflict ? 'conflict' : solved ? 'solution' : 'explanation');
  const items: { value: Tab; label: string }[] = [];
  if (solved) items.push({ value: 'solution', label: 'Solution' }, { value: 'constraints', label: 'Constraints' }, { value: 'sensitivity', label: 'Sensitivity' });
  if (p.alternatives.length || p.alternatives_note) items.push({ value: 'alternatives', label: `Alternatives (${p.alternatives.length})` });
  if (p.tradeoff) items.push({ value: 'tradeoff', label: `Trade-off (${p.tradeoff.points.length})` });
  if (p.baseline) items.push({ value: 'baseline', label: 'Baseline' });
  if (p.conflict) items.push({ value: 'conflict', label: 'Infeasibility' });
  items.push({ value: 'explanation', label: 'Explanation' });
  const flags = [p.quality.time_limited && 'time-limited', p.quality.heuristic && 'heuristic', p.quality.approximate && 'approximate',
    solved && !p.quality.proven_optimal && p.summary.problem_class !== 'CSP' && 'optimality unproven', !p.deterministic && 'not reproducible'].filter(Boolean) as string[];
  return (
    <div className="flex flex-col gap-3" data-testid="optimization-result">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={QUALITY_TONE[p.quality.label]}>{p.quality.label}</Badge>
        <span className="text-sm font-medium text-fg">{QUALITY_TEXT[p.quality.label]}</span>
        {flags.map((f) => <Badge key={f} tone="warning">{f}</Badge>)}
      </div>
      <p className="text-xs text-fg" data-testid="proof-text">{p.status_explanation}</p>
      <KeyValueList items={[
        { label: `Objective${p.stages.length > 1 ? ' (first level)' : ''}`, value: <span data-testid="objective-value">{fmt(p.objective)}</span> },
        { label: 'Best bound', value: fmt(p.best_bound) },
        { label: 'Gap', value: fmtGap(p.gap) },
        { label: 'Soft penalty', value: fmt(p.soft_penalty) },
        { label: 'Solver', value: `${p.backend} · ${p.solve_seconds.toFixed(2)} s` },
        { label: 'Problem', value: `${p.summary.problem_class}: ${p.summary.variables} variables, ${p.summary.hard_constraints} hard / ${p.summary.soft_constraints} soft constraints` },
        { label: 'Independent check', value: p.verification ? (p.verification.feasible ? 'every hard constraint holds' : 'failed') : 'no solution to check' },
      ]} />
      <Tabs label="Result views" value={items.some((i) => i.value === tab) ? tab : items[0]!.value} onChange={setTab} items={items}>
        {tab === 'solution' && solved && <SolutionTab p={p} />}
        {tab === 'constraints' && solved && <ConstraintsTab p={p} />}
        {tab === 'sensitivity' && solved && <SensitivityTab p={p} />}
        {tab === 'alternatives' && <AlternativesTab p={p} />}
        {tab === 'tradeoff' && p.tradeoff && <TradeoffTab p={p} />}
        {tab === 'baseline' && p.baseline && <BaselineTab p={p} />}
        {tab === 'conflict' && p.conflict && <ConflictTab p={p} />}
        {tab === 'explanation' && <ExplanationTab p={p} result={result} />}
      </Tabs>
    </div>
  );
}
