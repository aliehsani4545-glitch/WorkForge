/** Analysis type, variables in their roles, and options. Purely controlled by a StatsDraft. */
import type { Aggregation, StatColumn } from '@/api/statisticsTypes';
import { Checkbox, Input, Select, Switch } from '@/components/ui';

import { ANALYSES, columnFits, getAnalysis, variableRole, type DraftErrors, type RoleSpec, type StatsDraft } from './statsModel';

const TYPE_SHORT: Record<string, string> = {
  integer: 'int',
  float: 'num',
  string: 'text',
  mixed: 'mixed',
  boolean: 'bool',
  date: 'date',
  datetime: 'datetime',
  time: 'time',
  duration: 'duration',
  empty: 'empty',
};

function ColumnChecklist({
  role,
  columns,
  selected,
  onChange,
  error,
}: {
  role: RoleSpec;
  columns: readonly StatColumn[];
  selected: string[];
  onChange: (cols: string[]) => void;
  error?: string;
}) {
  const fitting = columns.filter((c) => columnFits(c, role.kind));
  return (
    <fieldset className="flex min-w-48 flex-col gap-1">
      <legend className="text-xs font-medium text-fg-muted">
        {role.label}
        {role.kind === 'numeric' && <span className="text-fg-subtle"> (numeric)</span>}
      </legend>
      {fitting.length === 0 ? (
        <p className="text-xs text-fg-subtle">No suitable column in this table.</p>
      ) : (
        <div className="flex max-h-44 flex-col gap-0.5 overflow-auto rounded border border-line p-1.5">
          {fitting.map((c) => (
            <Checkbox
              key={c.name}
              checked={selected.includes(c.name)}
              onChange={(on) => onChange(on ? [...selected, c.name] : selected.filter((s) => s !== c.name))}
              label={
                <span>
                  {c.name} <span className="text-[10px] text-fg-subtle">{TYPE_SHORT[c.inferred_type] ?? c.inferred_type}{c.null_count ? ` · ${c.null_count} missing` : ''}</span>
                </span>
              }
            />
          ))}
        </div>
      )}
      {role.hint && <p className="text-[11px] text-fg-subtle">{role.hint}</p>}
      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}
    </fieldset>
  );
}

function ColumnSelect({ role, columns, value, onChange, error }: { role: RoleSpec; columns: readonly StatColumn[]; value: string; onChange: (v: string) => void; error?: string }) {
  const fitting = columns.filter((c) => columnFits(c, role.kind));
  const opts = fitting.map((c) => ({ value: c.name, label: `${c.name} (${TYPE_SHORT[c.inferred_type] ?? c.inferred_type})` }));
  return (
    <div className="w-56">
      <Select
        label={role.label}
        value={fitting.some((c) => c.name === value) ? value : ''}
        onChange={onChange}
        options={[{ value: '', label: role.min === 0 ? '(none)' : 'Choose a column…' }, ...opts]}
        error={error}
        hint={role.hint}
      />
    </div>
  );
}

function RoleInput(props: { role: RoleSpec; columns: readonly StatColumn[]; selected: string[]; onChange: (cols: string[]) => void; error?: string }) {
  if (props.role.max === 1)
    return (
      <ColumnSelect
        role={props.role}
        columns={props.columns}
        value={props.selected[0] ?? ''}
        onChange={(v) => props.onChange(v ? [v] : [])}
        error={props.error}
      />
    );
  return <ColumnChecklist {...props} />;
}

const AGGS: Aggregation[] = ['count', 'mean', 'median', 'sum', 'min', 'max', 'std'];

export function AnalysisForm({
  columns,
  draft,
  onChange,
  errors,
}: {
  columns: readonly StatColumn[];
  draft: StatsDraft;
  onChange: (d: StatsDraft) => void;
  errors: DraftErrors;
}) {
  const spec = getAnalysis(draft.analysis);
  const set = <K extends keyof StatsDraft>(k: K, v: StatsDraft[K]) => onChange({ ...draft, [k]: v });
  const vr = variableRole(spec, draft.test);
  const has = (k: string) => spec.options.includes(k as never);
  return (
    <div className="flex flex-col gap-3" data-testid="analysis-form">
      <div className="flex flex-wrap items-start gap-3">
        <div className="w-64">
          <Select
            label="Analysis"
            value={draft.analysis}
            onChange={(a) => onChange({ ...draft, analysis: a, variables: [], groupBy: [], xColumn: '', predictors: [] })}
            options={ANALYSES.map((a) => ({ value: a.id, label: a.label }))}
          />
        </div>
        {has('test') && (
          <div className="w-56">
            <Select
              label="Test"
              value={draft.test}
              onChange={(t) => onChange({ ...draft, test: t, variables: [] })}
              options={[
                { value: 'one_sample', label: 'One-sample (mean vs value)' },
                { value: 'paired', label: 'Paired (two columns)' },
                { value: 'chi_square', label: 'Chi-square independence' },
                { value: 'normality', label: 'Normality' },
              ]}
            />
          </div>
        )}
        <p className="max-w-xl pt-5 text-xs text-fg-muted" data-testid="analysis-description">
          {spec.description}
        </p>
      </div>

      <div className="flex flex-wrap items-start gap-4">
        <RoleInput role={vr} columns={columns} selected={draft.variables} onChange={(v) => set('variables', v)} error={errors.variables} />
        {spec.groupBy && <RoleInput role={spec.groupBy} columns={columns} selected={draft.groupBy} onChange={(v) => set('groupBy', v)} error={errors.groupBy} />}
        {spec.x && (
          <ColumnSelect role={spec.x} columns={columns} value={draft.xColumn} onChange={(v) => set('xColumn', v)} error={errors.xColumn} />
        )}
        {spec.predictors && (
          <RoleInput role={spec.predictors} columns={columns} selected={draft.predictors} onChange={(v) => set('predictors', v)} error={errors.predictors} />
        )}
      </div>
      {errors.roles && (
        <p role="alert" className="text-xs text-danger">
          {errors.roles}
        </p>
      )}

      <div className="flex flex-wrap items-start gap-3" aria-label="Options">
        {has('test') && draft.test === 'one_sample' && (
          <div className="w-32">
            <Input label="Hypothesised mean" value={draft.mu0} onChange={(e) => set('mu0', e.target.value)} error={errors.mu0} inputMode="decimal" />
          </div>
        )}
        {has('outlier') && (
          <>
            <div className="w-48">
              <Select
                label="Outlier method"
                value={draft.outlierMethod}
                onChange={(v) => set('outlierMethod', v)}
                options={[
                  { value: 'iqr', label: 'IQR fences (default k 1.5)' },
                  { value: 'mad', label: 'MAD / modified z (3.5)' },
                  { value: 'zscore', label: 'z-score (3)' },
                ]}
              />
            </div>
            <div className="w-32">
              <Input label="Threshold" placeholder="default" value={draft.outlierThreshold} onChange={(e) => set('outlierThreshold', e.target.value)} error={errors.outlierThreshold} inputMode="decimal" />
            </div>
          </>
        )}
        {has('correlation') && (
          <div className="w-40">
            <Select
              label="Correlation"
              value={draft.correlationMethod}
              onChange={(v) => set('correlationMethod', v)}
              options={[
                { value: 'pearson', label: 'Pearson' },
                { value: 'spearman', label: 'Spearman' },
                { value: 'kendall', label: 'Kendall' },
              ]}
            />
          </div>
        )}
        {has('multiple') && (
          <div className="w-48">
            <Select
              label="Multiple comparisons"
              value={draft.multipleComparison}
              onChange={(v) => set('multipleComparison', v)}
              options={[
                { value: 'holm', label: 'Holm' },
                { value: 'fdr_bh', label: 'Benjamini-Hochberg (FDR)' },
                { value: 'bonferroni', label: 'Bonferroni' },
                { value: 'none', label: 'None (not advised)' },
              ]}
            />
          </div>
        )}
        {has('period') && (
          <>
            <div className="w-32">
              <Select
                label="Period"
                value={draft.period}
                onChange={(v) => set('period', v)}
                options={(['day', 'week', 'month', 'quarter', 'year'] as const).map((p) => ({ value: p, label: p }))}
              />
            </div>
            <div className="w-32">
              <Select
                label="Aggregate by"
                value={draft.periodAggregation}
                onChange={(v) => set('periodAggregation', v)}
                options={(['mean', 'sum', 'count', 'median', 'min', 'max'] as const).map((p) => ({ value: p, label: p }))}
              />
            </div>
          </>
        )}
        {has('aggregations') && (
          <fieldset className="flex flex-col gap-1">
            <legend className="text-xs font-medium text-fg-muted">Statistics</legend>
            <div className="flex flex-wrap gap-3">
              {AGGS.map((a) => (
                <Checkbox
                  key={a}
                  checked={draft.aggregations.includes(a)}
                  onChange={(on) => set('aggregations', on ? AGGS.filter((x) => x === a || draft.aggregations.includes(x)) : draft.aggregations.filter((x) => x !== a))}
                  label={a}
                />
              ))}
            </div>
            {errors.aggregations && <p role="alert" className="text-xs text-danger">{errors.aggregations}</p>}
          </fieldset>
        )}
        {has('robust') && (
          <div className="pt-5">
            <Switch checked={draft.robustSe} onChange={(v) => set('robustSe', v)} label="Robust (HC3) standard errors" />
          </div>
        )}
        {has('bins') && (
          <div className="w-32">
            <Input label="Histogram bins" placeholder="automatic" value={draft.bins} onChange={(e) => set('bins', e.target.value)} error={errors.bins} inputMode="numeric" />
          </div>
        )}
        {has('alpha') && (
          <div className="w-28">
            <Input label="Alpha" value={draft.alpha} onChange={(e) => set('alpha', e.target.value)} error={errors.alpha} inputMode="decimal" />
          </div>
        )}
        {has('confidence') && (
          <div className="w-28">
            <Input label="Confidence" value={draft.confidence} onChange={(e) => set('confidence', e.target.value)} error={errors.confidence} inputMode="decimal" />
          </div>
        )}
      </div>
    </div>
  );
}
