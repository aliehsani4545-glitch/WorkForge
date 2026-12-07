/** Input pickers for each comparison kind. Each form reports a complete request, or null while incomplete. */
import { useEffect, useLayoutEffect, useState } from 'react';

// Each form reports its request with useLayoutEffect, not useEffect: a passive effect runs after paint, so for a
// moment after a selection changes the page still holds the PREVIOUS request and "Run comparison" is enabled for
// it. A quick click then compared the wrong pair (found by the e2e run against the installed build: a file was
// compared with itself). A layout effect updates the request before the browser handles the next event.

import { useBackendApi } from '@/api/backendStatus';
import type { ComparisonRequest, ModelFamily, ScheduleSideRef } from '@/api/comparisonTypes';
import { endpoints } from '@/api/endpoints';
import { optimizationApi } from '@/api/optimizationApi';
import { simulationApi } from '@/api/simulationApi';
import { resultsApi } from '@/api/resultsApi';
import type { TableRef } from '@/api/types';
import { QueryView } from '@/components/QueryView';
import { Badge, Checkbox, Select } from '@/components/ui';
import { FileTablePicker } from '@/pages/data-studio/FileTablePicker';

export interface FormProps {
  projectId: string;
  onRequest: (r: ComparisonRequest | null) => void;
}

const MAX_SIDES = 10;

export function ResultsForm({ projectId, onRequest }: FormProps) {
  const list = useBackendApi(() => resultsApi.list(projectId, { limit: 300 }), [projectId]);
  const [chosen, setChosen] = useState<string[]>([]);
  useLayoutEffect(() => onRequest(chosen.length >= 2 ? { kind: 'results', result_ids: chosen } : null), [chosen, onRequest]);
  return (
    <QueryView
      state={list}
      resource="stored results"
      compact
      isEmpty={(d) => d.length === 0}
      empty={<p className="text-xs text-fg-subtle">No stored analysis results in this project yet. Run an analysis in Statistics Lab, Graph Studio or another module first.</p>}
    >
      {(items) => (
        <div className="flex flex-col gap-1">
          <p className="text-xs text-fg-muted">Choose two to {MAX_SIDES} results. The first one you choose is the baseline.</p>
          <ul className="flex max-h-72 flex-col gap-0.5 overflow-auto" aria-label="Stored results">
            {items.map((r) => {
              const pos = chosen.indexOf(r.id);
              return (
                <li key={r.id} className="flex items-center gap-2 text-xs">
                  <Checkbox
                    checked={pos >= 0}
                    disabled={pos < 0 && chosen.length >= MAX_SIDES}
                    onChange={(on) => setChosen((c) => (on ? [...c, r.id] : c.filter((x) => x !== r.id)))}
                    label={`${r.title} · ${r.module}/${r.kind} · ${new Date(r.created_at).toLocaleString()}`}
                  />
                  {pos === 0 && <Badge tone="accent">baseline</Badge>}
                  {pos > 0 && <Badge tone="neutral">side {pos}</Badge>}
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </QueryView>
  );
}

function useFiles(projectId: string) {
  return useBackendApi(() => endpoints.listProjectFiles(projectId), [projectId]);
}

export function DatasetsForm({ projectId, onRequest }: FormProps) {
  const files = useFiles(projectId);
  const [base, setBase] = useState<TableRef>({ file_id: '', table_id: '' });
  const [cur, setCur] = useState<TableRef>({ file_id: '', table_id: '' });
  useEffect(() => {
    if (!files.data || files.data.length === 0) return;
    setBase((b) => (b.file_id ? b : { file_id: files.data![0]!.id, table_id: '' }));
    setCur((c) => (c.file_id ? c : { file_id: files.data![Math.min(1, files.data!.length - 1)]!.id, table_id: '' }));
  }, [files.data]);
  useLayoutEffect(() => {
    onRequest(base.file_id && base.table_id && cur.file_id && cur.table_id ? { kind: 'datasets', baseline: base, current: cur } : null);
  }, [base, cur, onRequest]);
  return (
    <QueryView state={files} resource="files" compact isEmpty={(d) => d.length === 0} empty={<p className="text-xs text-fg-subtle">Attach data files to this project in File Explorer first.</p>}>
      {(list) => (
        <div className="flex flex-col gap-2">
          <FileTablePicker projectId={projectId} files={list} value={base} onChange={setBase} label="Baseline" />
          <FileTablePicker projectId={projectId} files={list} value={cur} onChange={setCur} label="Current" />
        </div>
      )}
    </QueryView>
  );
}

export function WorkbooksForm({ projectId, onRequest }: FormProps) {
  const files = useFiles(projectId);
  const [left, setLeft] = useState('');
  const [right, setRight] = useState('');
  useLayoutEffect(() => onRequest(left && right && left !== right ? { kind: 'workbooks', left_file_id: left, right_file_id: right } : null), [left, right, onRequest]);
  return (
    <QueryView state={files} resource="files" compact isEmpty={(d) => d.length === 0} empty={<p className="text-xs text-fg-subtle">Attach .xlsx or .xlsm workbooks to this project first.</p>}>
      {(list) => {
        const books = list.filter((f) => /\.(xlsx|xlsm)$/i.test(f.name));
        if (books.length < 2) return <p className="text-xs text-fg-subtle">At least two .xlsx or .xlsm workbooks must be attached to compare cells and formulas.</p>;
        const options = [{ value: '', label: 'Choose a workbook…' }, ...books.map((f) => ({ value: f.id, label: f.name }))];
        return (
          <div className="flex flex-wrap gap-3">
            <div className="w-60">
              <Select label="Baseline workbook" value={left} onChange={setLeft} options={options} />
            </div>
            <div className="w-60">
              <Select label="Current workbook" value={right} onChange={setRight} options={options} />
            </div>
            {left && left === right && <p className="w-full text-xs text-warning">Choose two different workbooks.</p>}
          </div>
        );
      }}
    </QueryView>
  );
}

function ScenarioOptions({ projectId, runId, value, onChange, label }: { projectId: string; runId: string; value: string; onChange: (v: string) => void; label: string }) {
  const run = useBackendApi(() => endpoints.getScheduleRun(projectId, runId), [projectId, runId], { enabled: runId !== '' });
  const scenarios = run.data && run.data.id === runId ? run.data.scenarios : [];
  return (
    <div className="w-56">
      <Select
        label={label}
        value={value}
        onChange={onChange}
        disabled={!runId || run.loading}
        options={[{ value: '', label: 'Baseline schedule' }, ...scenarios.map((s) => ({ value: s.scenario_id, label: `Scenario: ${s.name}` }))]}
      />
    </div>
  );
}

export function SchedulesForm({ projectId, onRequest }: FormProps) {
  const runs = useBackendApi(() => endpoints.listScheduleRuns(projectId), [projectId]);
  const [sides, setSides] = useState<{ run: string; scenario: string }[]>([
    { run: '', scenario: '' },
    { run: '', scenario: '' },
  ]);
  useLayoutEffect(() => {
    const refs: ScheduleSideRef[] = sides.map((s) => ({ run_id: s.run, scenario_id: s.scenario || null }));
    const keys = new Set(refs.map((r) => `${r.run_id}:${r.scenario_id ?? ''}`));
    onRequest(refs.every((r) => r.run_id) && keys.size === refs.length ? { kind: 'schedules', sides: refs } : null);
  }, [sides, onRequest]);
  const set = (i: number, patch: Partial<{ run: string; scenario: string }>) => setSides((all) => all.map((s, j) => (j === i ? { ...s, ...patch } : s)));
  return (
    <QueryView state={runs} resource="scheduling runs" compact isEmpty={(d) => d.length === 0} empty={<p className="text-xs text-fg-subtle">No scheduling runs in this project yet. Solve a schedule in Scheduling Lab first.</p>}>
      {(list) => (
        <div className="flex flex-col gap-2">
          {sides.map((s, i) => (
            <div key={i} className="flex flex-wrap items-end gap-3">
              <div className="w-72">
                <Select
                  label={i === 0 ? 'Baseline run' : `Run ${i}`}
                  value={s.run}
                  onChange={(v) => set(i, { run: v, scenario: '' })}
                  options={[{ value: '', label: 'Choose a run…' }, ...list.map((r) => ({ value: r.id, label: `${r.problem_name} · ${r.status} · ${new Date(r.created_at).toLocaleString()}` }))]}
                />
              </div>
              <ScenarioOptions projectId={projectId} runId={s.run} value={s.scenario} onChange={(v) => set(i, { scenario: v })} label={i === 0 ? 'Baseline schedule or scenario' : `Schedule ${i}`} />
            </div>
          ))}
          <div className="flex gap-2 text-xs">
            <button type="button" className="text-accent underline disabled:opacity-50" disabled={sides.length >= MAX_SIDES} onClick={() => setSides((a) => [...a, { run: '', scenario: '' }])}>
              Add a side
            </button>
            <button type="button" className="text-accent underline disabled:opacity-50" disabled={sides.length <= 2} onClick={() => setSides((a) => a.slice(0, -1))}>
              Remove last side
            </button>
          </div>
        </div>
      )}
    </QueryView>
  );
}

export function ReviewsForm({ projectId, onRequest }: FormProps) {
  const imports = useBackendApi(() => endpoints.listReviewImports(projectId), [projectId]);
  const [a, setA] = useState('');
  const [b, setB] = useState('');
  useLayoutEffect(() => onRequest(a && b && a !== b ? { kind: 'reviews', import_a: a, import_b: b } : null), [a, b, onRequest]);
  return (
    <QueryView state={imports} resource="imported reviews" compact isEmpty={(d) => d.length < 2} empty={<p className="text-xs text-fg-subtle">Import at least two external reviews in Review Center to compare them.</p>}>
      {(list) => {
        const options = [{ value: '', label: 'Choose a review…' }, ...list.map((r) => ({ value: r.import_id, label: `${r.import_id} · ${r.reviewer_provider} · ${r.finding_count} findings` }))];
        return (
          <div className="flex flex-wrap gap-3">
            <div className="w-72">
              <Select label="Review A" value={a} onChange={setA} options={options} />
            </div>
            <div className="w-72">
              <Select label="Review B" value={b} onChange={setB} options={options} />
            </div>
          </div>
        );
      }}
    </QueryView>
  );
}

export function GraphsForm({ projectId, onRequest }: FormProps) {
  const list = useBackendApi(() => resultsApi.list(projectId, { module: 'graph_intelligence', kind: 'graph_build', limit: 300 }), [projectId]);
  const [a, setA] = useState('');
  const [b, setB] = useState('');
  useLayoutEffect(() => onRequest(a && b && a !== b ? { kind: 'graphs', baseline_result_id: a, current_result_id: b } : null), [a, b, onRequest]);
  return (
    <QueryView state={list} resource="graphs" compact isEmpty={(d) => d.length < 2} empty={<p className="text-xs text-fg-subtle">Build at least two graphs in Graph Studio to compare them.</p>}>
      {(items) => {
        const options = [{ value: '', label: 'Choose a graph…' }, ...items.map((r) => ({ value: r.id, label: `${r.title} · ${new Date(r.created_at).toLocaleString()}` }))];
        return (
          <div className="flex flex-wrap gap-3">
            <div className="w-80"><Select label="Baseline graph" value={a} onChange={setA} options={options} /></div>
            <div className="w-80"><Select label="Current graph" value={b} onChange={setB} options={options} /></div>
          </div>
        );
      }}
    </QueryView>
  );
}

export function ModelsForm({ projectId, onRequest }: FormProps) {
  const opt = useBackendApi(() => optimizationApi.listModels(projectId), [projectId]);
  const sim = useBackendApi(() => simulationApi.listModels(projectId), [projectId]);
  const sched = useBackendApi(() => endpoints.listScheduleModels(projectId), [projectId]);
  const options = [
    { value: '', label: 'Choose a model…' },
    ...(opt.data ?? []).map((m) => ({ value: `optimization|${m.id}`, label: `Optimization · ${m.name} (v${m.version})` })),
    ...(sched.data ?? []).map((m) => ({ value: `scheduling|${m.id}`, label: `Scheduling · ${m.name}` })),
    ...(sim.data ?? []).map((m) => ({ value: `simulation|${m.id}`, label: `Simulation · ${m.name}` })),
  ];
  const [a, setA] = useState('');
  const [b, setB] = useState('');
  const ref = (v: string) => {
    const [family, model_id] = v.split('|');
    return { family: family as ModelFamily, model_id: model_id ?? '' };
  };
  useLayoutEffect(() => onRequest(a && b && a !== b ? { kind: 'models', baseline: ref(a), current: ref(b) } : null), [a, b, onRequest]);
  if (options.length < 3) return <p className="text-xs text-fg-subtle">Save at least two models in Optimization Lab, Scheduling Lab or Simulation Lab to compare them.</p>;
  return (
    <div className="flex flex-wrap gap-3">
      <div className="w-80"><Select label="Baseline model" value={a} onChange={setA} options={options} /></div>
      <div className="w-80"><Select label="Current model" value={b} onChange={setB} options={options} /></div>
    </div>
  );
}
