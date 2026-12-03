/**
 * Builds an optimization model from project data: a cost table, demand and capacity tables, a task list,
 * a saved scheduling model, or a table of candidates plus Rule Builder rules. The backend reads the files
 * (read-only) and returns a model that opens in the editor; nothing is solved here.
 */
import { Wand2, X } from 'lucide-react';
import { useState } from 'react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { optimizationApi } from '@/api/optimizationApi';
import type { TableRef, TemplateRequest, TemplateResult } from '@/api/optimizationTypes';
import type { ErrorBody } from '@/api/types';
import { Badge, Button, Checkbox, ErrorState, Input, Panel, Select, Textarea } from '@/components/ui';

type Kind = TemplateRequest['template'];
type ApiError = ErrorBody & { status: number };

const KINDS: { value: Kind; label: string }[] = [
  { value: 'assignment', label: 'Assignment (cost table)' },
  { value: 'allocation', label: 'Resource allocation / capacity' },
  { value: 'workload', label: 'Workload balancing' },
  { value: 'schedule_capacity', label: 'Capacity from a scheduling model' },
  { value: 'selection', label: 'Selection with Rule Builder rules' },
];

const HELP: Record<Kind, string> = {
  assignment: 'Rows are agents, numeric columns are tasks, cells are costs. A blank cell forbids that pair.',
  allocation: 'One table lists demands, another lists resources with capacity. Unmet demand is penalised (soft) or forbidden (hard).',
  workload: 'Each row is a task with an effort. Tasks are split across the workers: first the peak load/capacity ratio, then the deviation from a fair share.',
  schedule_capacity: 'Uses the demand of a saved scheduling model to find the fewest staff on weekly patterns that cover it.',
  selection: 'Pick rows that maximise a value column under budgets. Rule Builder rules on the table become constraints where the mapping is exact.',
};

function TablePicker({ projectId, label, value, onChange }: { projectId: string; label: string; value: TableRef | null; onChange: (t: TableRef | null) => void }) {
  const files = useBackendApi(() => endpoints.listProjectFiles(projectId), [projectId]);
  const fileId = value?.file_id ?? '';
  const tables = useBackendApi(() => endpoints.listFileTables(projectId, fileId), [projectId, fileId], { enabled: fileId !== '' });
  const fileOptions = [{ value: '', label: files.data?.length ? 'Choose a file' : 'No project files' }, ...(files.data ?? []).map((f) => ({ value: f.id, label: f.name }))];
  const tableOptions = [{ value: '', label: 'Choose a table' }, ...(fileId ? tables.data ?? [] : []).map((t) => ({ value: t, label: t }))];
  return (
    <div className="grid gap-2 sm:grid-cols-2">
      <Select label={`${label}: file`} value={fileId} options={fileOptions} onChange={(f) => onChange(f ? { file_id: f, table_id: '' } : null)} />
      <Select label={`${label}: table`} value={value?.table_id ?? ''} options={tableOptions} disabled={!fileId}
        onChange={(t) => onChange(fileId ? { file_id: fileId, table_id: t } : null)} />
    </div>
  );
}

const opt = (s: string) => (s.trim() === '' ? null : s.trim());
const list = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean);

function parseWorkers(text: string): { id: string; capacity: number }[] | string {
  const out: { id: string; capacity: number }[] = [];
  for (const line of text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean)) {
    const m = /^([^=\s]+)\s*=\s*(\S+)$/.exec(line);
    const cap = m ? Number(m[2]) : NaN;
    if (!m || !Number.isFinite(cap) || cap <= 0) return `Expected "worker = capacity": ${line}`;
    out.push({ id: m[1]!, capacity: cap });
  }
  return out.length >= 2 ? out : 'List at least two workers';
}

function parseBudgets(text: string): [string, number][] | string {
  const out: [string, number][] = [];
  for (const line of text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean)) {
    const m = /^(.+?)\s*<=\s*(\S+)$/.exec(line);
    const n = m ? Number(m[2]) : NaN;
    if (!m || !Number.isFinite(n)) return `Expected "column <= limit": ${line}`;
    out.push([m[1]!, n]);
  }
  return out;
}

export function TemplatePanel({ projectId, onBuilt, onClose }: { projectId: string; onBuilt: (r: TemplateResult) => void; onClose: () => void }) {
  const [kind, setKind] = useState<Kind>('assignment');
  const [table, setTable] = useState<TableRef | null>(null);
  const [table2, setTable2] = useState<TableRef | null>(null);
  const [f, setF] = useState<Record<string, string>>({});
  const [flags, setFlags] = useState({ maximize: false, rowExactly: false, hard: false, integer: false, enforce: true, rules: true, hours: false });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);
  const [built, setBuilt] = useState<TemplateResult | null>(null);
  const schedules = useBackendApi(() => endpoints.listScheduleModels(projectId), [projectId], { enabled: kind === 'schedule_capacity' });

  const v = (k: string) => f[k] ?? '';
  const field = (k: string, label: string, hint?: string) => (
    <Input label={label} hint={hint} value={v(k)} onChange={(e) => setF({ ...f, [k]: e.target.value })} />
  );
  const tableOk = (t: TableRef | null): t is TableRef => !!t && !!t.table_id;

  const request = (): TemplateRequest | string => {
    switch (kind) {
      case 'assignment':
        if (!tableOk(table)) return 'Choose the cost table';
        return { template: 'assignment', table, row_label_column: opt(v('label')), cost_columns: list(v('costs')), sense: flags.maximize ? 'maximize' : 'minimize',
          tasks_per_row: Math.max(1, Number(v('perRow') || 1)), row_coverage: flags.rowExactly ? 'exactly' : 'at_most', column_coverage: 'exactly' };
      case 'allocation':
        if (!tableOk(table) || !tableOk(table2)) return 'Choose the demand and capacity tables';
        if (!v('demId') || !v('demAmt') || !v('resId') || !v('cap')) return 'Fill in the demand and capacity columns';
        return { template: 'allocation', demand_table: table, demand_id_column: v('demId'), demand_amount_column: v('demAmt'), demand_penalty_column: opt(v('demPen')),
          capacity_table: table2, resource_id_column: v('resId'), capacity_column: v('cap'), unit_cost_column: opt(v('unitCost')), expansion_cost_column: opt(v('expCost')),
          fixed_cost_column: opt(v('fixedCost')), max_open_resources: v('maxOpen') ? Math.max(1, Math.trunc(Number(v('maxOpen')))) : null,
          unmet_demand: flags.hard ? 'hard' : 'soft', integer_allocation: flags.integer };
      case 'workload': {
        if (!tableOk(table)) return 'Choose the task table';
        if (!v('effort')) return 'Name the effort column';
        const workers = parseWorkers(v('workers'));
        if (typeof workers === 'string') return workers;
        return { template: 'workload', table, task_id_column: opt(v('taskId')), effort_column: v('effort'), workers, enforce_capacity: flags.enforce };
      }
      case 'schedule_capacity':
        if (!v('schedule')) return 'Choose a scheduling model';
        return { template: 'schedule_capacity', schedule_model_id: v('schedule'), work_days_per_week: v('days') ? Number(v('days')) : null, cost: flags.hours ? 'weighted_hours' : 'headcount' };
      case 'selection': {
        if (!tableOk(table)) return 'Choose the candidate table';
        if (!v('value')) return 'Name the value column';
        const budgets = parseBudgets(v('budgets'));
        if (typeof budgets === 'string') return budgets;
        return { template: 'selection', table, row_label_column: opt(v('label')), value_column: v('value'), budgets,
          min_selected: v('min') ? Number(v('min')) : null, max_selected: v('max') ? Number(v('max')) : null, use_rules: flags.rules };
      }
    }
  };

  const build = async () => {
    setError(null);
    setBuilt(null);
    const body = request();
    if (typeof body === 'string') return setLocalError(body);
    setLocalError(null);
    setBusy(true);
    const r = await optimizationApi.buildTemplate(projectId, body);
    setBusy(false);
    if (!r.ok) return setError({ ...r.error, status: r.status });
    setBuilt(r.data);
  };

  const check = (key: keyof typeof flags, label: string) => (
    <Checkbox label={label} checked={flags[key]} onChange={(c) => setFlags({ ...flags, [key]: c })} />
  );

  return (
    <Panel title="Build from a template" data-testid="template-panel"
      actions={<Button size="icon" variant="ghost" aria-label="Close templates" onClick={onClose}><X size={14} aria-hidden="true" /></Button>}>
      <div className="flex flex-col gap-3">
        <div className="max-w-sm"><Select label="Template" value={kind} options={KINDS} onChange={(k) => { setKind(k); setBuilt(null); setLocalError(null); setError(null); }} /></div>
        <p className="text-xs text-fg-muted">{HELP[kind]}</p>
        {kind === 'schedule_capacity' ? (
          <div className="grid gap-2 sm:grid-cols-2">
            <Select label="Scheduling model" value={v('schedule')} onChange={(s) => setF({ ...f, schedule: s })}
              options={[{ value: '', label: schedules.data?.length ? 'Choose a model' : 'No saved scheduling models' }, ...(schedules.data ?? []).map((m) => ({ value: m.id, label: m.name }))]} />
            {field('days', 'Work days per week', 'Blank = from the model')}
            <div className="pb-1">{check('hours', 'Minimise weighted hours instead of headcount')}</div>
          </div>
        ) : (
          <TablePicker projectId={projectId} label={kind === 'allocation' ? 'Demand' : kind === 'workload' ? 'Tasks' : kind === 'selection' ? 'Candidates' : 'Costs'} value={table} onChange={setTable} />
        )}
        {kind === 'assignment' && (
          <div className="grid gap-2 sm:grid-cols-3">
            {field('label', 'Agent label column', 'Blank = row number')}
            {field('costs', 'Task columns', 'Comma-separated; blank = every numeric column')}
            {field('perRow', 'Max tasks per agent')}
            {check('maximize', 'Maximise (values are scores, not costs)')}
            {check('rowExactly', 'Every agent gets exactly that many tasks')}
          </div>
        )}
        {kind === 'allocation' && (
          <>
            <div className="grid gap-2 sm:grid-cols-3">
              {field('demId', 'Demand id column')}
              {field('demAmt', 'Demand amount column')}
              {field('demPen', 'Unmet penalty column', 'Optional')}
            </div>
            <TablePicker projectId={projectId} label="Capacity" value={table2} onChange={setTable2} />
            <div className="grid gap-2 sm:grid-cols-4">
              {field('resId', 'Resource id column')}
              {field('cap', 'Capacity column')}
              {field('unitCost', 'Unit cost column', 'Optional')}
              {field('expCost', 'Expansion cost column', 'Optional')}
              {field('fixedCost', 'Fixed cost column', 'Optional: cost of using a resource at all (capacity planning). Blank = already available')}
              {field('maxOpen', 'Most resources to use', 'Optional; needs the fixed cost column')}
            </div>
            <div className="flex flex-wrap gap-4">{check('hard', 'All demand must be met (hard)')}{check('integer', 'Whole units only')}</div>
          </>
        )}
        {kind === 'workload' && (
          <div className="grid gap-2 sm:grid-cols-2">
            {field('taskId', 'Task id column', 'Blank = row number')}
            {field('effort', 'Effort column')}
            <Textarea label="Workers" rows={4} hint='One per line: "worker = capacity"' value={v('workers')} onChange={(e) => setF({ ...f, workers: e.target.value })} />
            <div className="pt-5">{check('enforce', 'Never exceed a worker’s capacity')}</div>
          </div>
        )}
        {kind === 'selection' && (
          <div className="grid gap-2 sm:grid-cols-2">
            {field('label', 'Row label column', 'Optional')}
            {field('value', 'Value column (maximised)')}
            <Textarea label="Budgets" rows={3} hint='One per line: "column <= limit"' value={v('budgets')} onChange={(e) => setF({ ...f, budgets: e.target.value })} />
            <div className="flex flex-col gap-2">
              <div className="grid grid-cols-2 gap-2">{field('min', 'Min selected')}{field('max', 'Max selected')}</div>
              {check('rules', 'Add Rule Builder rules on this table')}
            </div>
          </div>
        )}
        <div className="flex items-center gap-2">
          <Button variant="primary" icon={<Wand2 size={14} aria-hidden="true" />} onClick={() => void build()} loading={busy}>Build model</Button>
          {localError && <p role="alert" className="text-xs text-danger">{localError}</p>}
        </div>
        {error && <ErrorState compact title="Could not build the model" code={error.code} message={error.message} status={error.status} />}
        {built && (
          <div className="flex flex-col gap-2 rounded-md border border-line p-2 text-xs" data-testid="template-result">
            <p className="text-fg">Built “{built.model.name}”: {built.model.variables.length} variable families, {built.model.constraints.length} constraints. Source: {built.source}</p>
            {built.notes.length > 0 && <ul className="list-disc pl-5 text-fg-muted">{built.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}
            {built.rule_mappings.length > 0 && (
              <ul className="flex flex-col gap-1" aria-label="Rule mappings">
                {built.rule_mappings.map((m) => (
                  <li key={m.rule_id}><Badge tone={m.mapped ? 'success' : 'warning'}>{m.mapped ? 'mapped' : 'not mapped'}</Badge> <span className="font-medium">{m.rule_name}</span>: {m.reason}</li>
                ))}
              </ul>
            )}
            <div><Button size="sm" variant="primary" onClick={() => onBuilt(built)}>Open in editor</Button></div>
          </div>
        )}
      </div>
    </Panel>
  );
}
