import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { OperationInfo, TemplateInfo, Workflow, WorkflowBody, WorkflowRun, WorkflowRunRequest } from '@/api/modelStudioTypes';
import { NavigationProvider } from '@/app/navigation';
import { PROJECT } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';
// Operation catalogue and template exported from the backend (real Pydantic JSON Schemas).
import fixtures from '@/test/modelStudioFixtures.json';

import { ModelStudioPage } from './ModelStudioPage';
import { getPath, moveStep, orderProblems, setPath, unionInfo, unwrapNullable, type Schema } from './workflowModel';

const BASE = `/api/v1/projects/${PROJECT.id}`;
const WF = `${BASE}/workflows`;
const OPS = fixtures.operations as unknown as OperationInfo[];
const TEMPLATES = fixtures.templates as unknown as TemplateInfo[];
const FILE = { id: 'pfl_0123456789abcdef', name: 'hours.csv' };
const STATS_RES = 'RES-20261202-0123456789ab';

function workflow(body: WorkflowBody, version = 1): Workflow {
  return { ...body, id: 'wfl_0123456789abcdef', project_id: PROJECT.id, version, template_id: 'quality_then_descriptive', created_at: '2026-12-02T10:00:00Z', updated_at: '2026-12-02T10:00:00Z' };
}

const TEMPLATE_WF = workflow(TEMPLATES[0].workflow);

const RUN: WorkflowRun = {
  id: 'wrn_0123456789abcdef',
  project_id: PROJECT.id,
  workflow_id: TEMPLATE_WF.id,
  workflow_version: 1,
  workflow_name: TEMPLATE_WF.name,
  job_id: 'job_1',
  status: 'completed',
  status_explanation: null,
  parameters: { file: FILE.id, table: 'data' },
  definition: TEMPLATES[0].workflow,
  result_id: 'RES-20261202-aaaaaaaaaaaa',
  created_at: '2026-12-02T10:01:00Z',
  finished_at: '2026-12-02T10:01:05Z',
  steps: [
    {
      step_id: 'quality', title: 'Profile data quality', operation: 'data_quality.profile', module: 'data_intelligence', status: 'succeeded', depends_on: [],
      started_at: null, finished_at: null, record: { kind: 'quality_record', ref: 'dqr_0123456789abcdef' }, result_status: 'completed',
      summary: '20 rows, 5 columns, 2 findings; 2 of 4 numeric columns not flagged', figures: { rows: 20, clean_numeric_columns: 2 },
      outputs: { clean_numeric_columns: ['Id', 'Hours'] }, resolved_params: null, error: null,
    },
    {
      step_id: 'describe', title: 'Describe the clean numeric columns', operation: 'statistics.analyze', module: 'statistics', status: 'succeeded', depends_on: ['quality'],
      started_at: null, finished_at: null, record: { kind: 'result', ref: STATS_RES }, result_status: 'completed', summary: 'Descriptive statistics of 2 variables',
      figures: {}, outputs: { result_id: STATS_RES }, resolved_params: null, error: null,
    },
  ],
};

const STATS_RESULT = {
  result: {
    id: STATS_RES, project_id: PROJECT.id, created_at: 'x', module: 'statistics', kind: 'descriptive', title: 'Descriptive statistics — hours.csv', status: 'completed',
    summary: 'Two variables described', quality: 'deterministic',
    provenance: { inputs: [], parameters: {}, seed: null, engine: 'statistics', engine_version: '1.0', deterministic: true, input_fingerprint: 'a'.repeat(64) },
    metrics: [{ key: 'Hours.mean', label: 'Mean of Hours', value: 29, unit: null, basis: 'calculated', direction: 'neutral' }, { key: 'Hours.skewness', label: 'Skewness of Hours', value: null, unit: null, basis: 'calculated', direction: 'neutral' }],
    findings: [{ id: 'STAT-1', finding_class: 'limitation', severity: 'low', statement: 'Correlation is not causation.', evidence: [] }],
  },
  payload: {},
};

const job = (status: string, result: unknown = null) => ({
  id: 'job_1', kind: 'model_studio.run', status, progress: status === 'succeeded' ? 1 : 0.4, message: 'Step 1 of 2: Profile data quality',
  project_id: PROJECT.id, created_at: 'x', started_at: 'x', finished_at: null, result, error: null, cancel_requested: false,
});

function renderPage() {
  return render(
    <BackendStatusProvider>
      <NavigationProvider initial="model-studio">
        <ModelStudioPage />
      </NavigationProvider>
    </BackendStatusProvider>,
  );
}

function common(method: string, path: string) {
  if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
  if (method === 'GET' && path === `${WF}/operations`) return ok(OPS);
  if (method === 'GET' && path === `${WF}/templates`) return ok(TEMPLATES);
  if (method === 'GET' && path === `${BASE}/files`) return ok([{ ...FILE, project_id: PROJECT.id, grant_id: 'grt_x', extension: 'csv', size_bytes: 10, attached_at: 'x' }]);
  return null;
}

describe('Model Studio page', () => {
  it('creates a workflow from a template, runs it and shows per-step results', async () => {
    let created = false;
    let finished = false;
    const posted: { run?: WorkflowRunRequest } = {};
    installMockBridge((method, path, body) => {
      const c = common(method, path);
      if (c) return c;
      if (method === 'GET' && path === WF)
        return ok(created ? [{ id: TEMPLATE_WF.id, name: TEMPLATE_WF.name, description: '', version: 1, step_count: 2, template_id: 'quality_then_descriptive', updated_at: 'x', last_run_status: finished ? 'completed' : null, last_run_at: null }] : []);
      if (method === 'POST' && path === `${WF}/from-template`) {
        created = true;
        expect(body).toEqual({ template_id: 'quality_then_descriptive', name: null });
        return ok(TEMPLATE_WF, 201);
      }
      if (method === 'GET' && path === `${WF}/${TEMPLATE_WF.id}`) return ok(TEMPLATE_WF);
      if (method === 'GET' && path === `${BASE}/files/${FILE.id}/tables`) return ok(['data']);
      if (method === 'GET' && path === `${WF}/${TEMPLATE_WF.id}/runs`)
        return ok(posted.run ? [{ id: RUN.id, workflow_id: RUN.workflow_id, workflow_version: 1, status: finished ? 'completed' : 'running', result_id: null, step_count: 2, steps_succeeded: finished ? 2 : 0, created_at: RUN.created_at, finished_at: null }] : []);
      if (method === 'POST' && path === `${WF}/${TEMPLATE_WF.id}/runs`) {
        posted.run = body as WorkflowRunRequest;
        return ok(job('queued'), 202);
      }
      if (method === 'GET' && path === '/api/v1/jobs/job_1') {
        finished = true;
        return ok(job('succeeded', { run_id: RUN.id, result_id: RUN.result_id, status: 'completed' }));
      }
      if (method === 'GET' && path === `${WF}/${TEMPLATE_WF.id}/runs/${RUN.id}`) return ok(finished ? RUN : { ...RUN, status: 'running', steps: RUN.steps.map((s) => ({ ...s, status: 'pending', record: null })) });
      if (method === 'GET' && path === `${BASE}/results/${STATS_RES}`) return ok(STATS_RESULT);
      return fail(404, 'not_found', path);
    });
    renderPage();
    expect(await screen.findByText(/No workflows yet/)).toBeTruthy();
    expect(screen.getByText('No workflow selected')).toBeTruthy();
    fireEvent.click(await screen.findByRole('button', { name: `Use template ${TEMPLATES[0].name}` }));

    // The editor shows the template's steps; bound fields show their source instead of an input.
    const editor = await screen.findByTestId('workflow-editor');
    const cards = within(editor).getAllByTestId('step-card');
    expect(cards).toHaveLength(2);
    expect(within(cards[1]).getAllByTestId('bound-field').map((b) => b.textContent)).toEqual(
      expect.arrayContaining(['← parameter file', '← parameter table', '← clean_numeric_columns of step quality']),
    );
    // The form is generated from the statistics request schema (analysis is a select).
    expect((within(cards[1]).getByLabelText('Analysis') as HTMLSelectElement).value).toBe('descriptive');

    // Run with the file parameter (table has the default 'data').
    fireEvent.change(await screen.findByLabelText(/Data file/), { target: { value: FILE.id } });
    fireEvent.click(screen.getByRole('button', { name: /Run workflow/ }));
    await waitFor(() => expect(posted.run).toEqual({ parameters: { file: FILE.id, table: 'data' }, expected_version: 1 }));
    const detail = await screen.findByTestId('run-detail', {}, { timeout: 8000 });
    await waitFor(() => expect(within(detail).getAllByTestId('run-step')[1].textContent).toContain('succeeded'), { timeout: 8000 });
    const steps = within(detail).getAllByTestId('run-step');
    expect(steps[0].textContent).toContain('2 of 4 numeric columns not flagged');
    expect(steps[1].textContent).toContain('needs quality');

    // A results-index step shows its metrics (null = not computable) and findings.
    fireEvent.click(within(steps[1]).getByRole('button', { name: `Show result ${STATS_RES}` }));
    const res = await within(steps[1]).findByTestId('step-result');
    const metrics = within(res).getByRole('table', { name: `Metrics of ${STATS_RES}` });
    expect(metrics.textContent).toContain('Mean of Hours');
    expect(metrics.textContent).toContain('29');
    expect(metrics.textContent).toContain('not computable');
    expect(within(res).getByText('Correlation is not causation.')).toBeTruthy();
    // A step stored in the engine's own records shows its figures and a link to that module.
    fireEvent.click(within(steps[0]).getByRole('button', { name: 'Show result dqr_0123456789abcdef' }));
    const rec = within(steps[0]).getByTestId('step-record');
    expect(rec.textContent).toContain('quality record');
    expect(within(rec).getByRole('button', { name: /Open Data Studio/ })).toBeTruthy();
  }, 20_000);

  it('shows per-step validation issues', async () => {
    installMockBridge((method, path) => {
      const c = common(method, path);
      if (c) return c;
      if (method === 'GET' && path === WF) return ok([{ id: TEMPLATE_WF.id, name: TEMPLATE_WF.name, description: '', version: 1, step_count: 2, template_id: null, updated_at: 'x', last_run_status: null, last_run_at: null }]);
      if (method === 'GET' && path === `${WF}/${TEMPLATE_WF.id}`) return ok(TEMPLATE_WF);
      if (method === 'GET' && path === `${WF}/${TEMPLATE_WF.id}/runs`) return ok([]);
      if (method === 'POST' && path === `${WF}/validate`)
        return ok({ valid: false, issues: [{ step_id: 'describe', field: 'options.alpha', code: 'invalid_params', message: 'Input should be less than 0.5' }], notes: [] });
      return fail(404, 'not_found', path);
    });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: new RegExp(TEMPLATE_WF.name) }));
    fireEvent.click(await screen.findByRole('button', { name: 'Validate' }));
    const list = await screen.findByRole('list', { name: 'Issues of step describe' });
    expect(list.textContent).toContain('options.alpha');
    expect(list.textContent).toContain('less than 0.5');
    expect(screen.getByTestId('validation-failed').textContent).toContain('1 issue');
    expect(screen.getByText('No runs of this workflow yet.')).toBeTruthy();
  });

  it('builds a new workflow with a bound step and saves it', async () => {
    let saved: WorkflowBody | null = null;
    installMockBridge((method, path, body) => {
      const c = common(method, path);
      if (c) return c;
      if (method === 'GET' && path === WF) return ok([]);
      if (method === 'POST' && path === WF) {
        saved = body as WorkflowBody;
        return ok(workflow(saved), 201);
      }
      if (method === 'GET' && path === `${WF}/${TEMPLATE_WF.id}`) return ok(workflow(saved!));
      if (method === 'GET' && path === `${WF}/${TEMPLATE_WF.id}/runs`) return ok([]);
      return fail(404, 'not_found', path);
    });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'New' }));
    const editor = await screen.findByTestId('workflow-editor');
    fireEvent.change(within(editor).getByLabelText('Name'), { target: { value: 'My flow' } });
    fireEvent.click(within(editor).getByRole('button', { name: 'Add parameter' }));
    fireEvent.change(within(editor).getByLabelText('Name of parameter 1'), { target: { value: 'file' } });
    fireEvent.change(within(editor).getByLabelText('Type of parameter 1'), { target: { value: 'file' } });
    fireEvent.change(within(editor).getByLabelText('New step operation'), { target: { value: 'statistics.analyze' } });
    fireEvent.click(within(editor).getByRole('button', { name: 'Add step' }));
    const card = within(editor).getByTestId('step-card');
    fireEvent.click(within(card).getByRole('button', { name: 'Bind File Id' }));
    expect(within(card).getByTestId('bound-field').textContent).toBe('← parameter file');
    fireEvent.change(within(card).getByLabelText('Table Id'), { target: { value: 'data' } });
    fireEvent.change(within(card).getByLabelText('Variables'), { target: { value: 'Hours, Cost' } });
    fireEvent.blur(within(card).getByLabelText('Variables'));
    fireEvent.click(within(editor).getByRole('button', { name: 'Save workflow' }));
    await waitFor(() => expect(saved).not.toBeNull());
    expect(saved!.parameters).toEqual([{ name: 'file', label: '', type: 'file', default: null, description: '' }]);
    expect(saved!.steps[0]).toMatchObject({
      id: 'step1',
      operation: 'statistics.analyze',
      params: { analysis: 'descriptive', table_id: 'data', variables: ['Hours', 'Cost'] },
      bindings: [{ source: 'parameter', target: 'file_id', parameter: 'file' }],
    });
    expect(await screen.findByText('Edit workflow · version 1')).toBeTruthy();
  });

  it('shows an error state when the workflows cannot be loaded', async () => {
    installMockBridge((method, path) => {
      const c = common(method, path);
      if (c) return c;
      if (method === 'GET' && path === WF) return fail(500, 'internal_error', 'database locked');
      return fail(404, 'not_found', path);
    });
    renderPage();
    expect(await screen.findByText('Could not load workflows')).toBeTruthy();
    expect(screen.getByText('database locked')).toBeTruthy();
  });

  it('shows an empty state without projects', async () => {
    installMockBridge((method, path) => (method === 'GET' && path === '/api/v1/projects?include_archived=false' ? ok([]) : fail(404, 'not_found', path)));
    renderPage();
    expect(await screen.findByText('No active projects')).toBeTruthy();
  });
});

describe('workflow model helpers', () => {
  it('edits dotted paths immutably', () => {
    const doc = { a: { b: [1, 2] } };
    const next = setPath(doc, 'a.b.1', 5);
    expect(next).toEqual({ a: { b: [1, 5] } });
    expect(doc.a.b[1]).toBe(2);
    expect(setPath({}, 'x.0.y', 'v')).toEqual({ x: [{ y: 'v' }] });
    expect(setPath({ a: 1, b: 2 }, 'a', undefined)).toEqual({ b: 2 });
    expect(getPath(next, 'a.b.1')).toBe(5);
  });

  it('reads discriminated unions and optional fields from Pydantic schemas', () => {
    const graph = OPS.find((o) => o.id === 'graph.build')!.params_schema as Schema;
    const spec = (graph.properties as Record<string, Schema>).spec;
    const u = unionInfo(spec, graph);
    expect(u?.property).toBe('source');
    expect(u?.variants.map((v) => v.value)).toEqual(['workbook', 'table', 'schedule']);
    const stats = OPS.find((o) => o.id === 'statistics.analyze')!.params_schema as Schema;
    const x = unwrapNullable((stats.properties as Record<string, Schema>).x_column, stats);
    expect(x.nullable).toBe(true);
    expect(x.schema.type).toBe('string');
  });

  it('flags steps that use later steps and moves steps', () => {
    const steps = [
      { id: 'a', operation: 'x.y', bindings: [{ source: 'step_output' as const, target: 't', step: 'b', output: 'o' }] },
      { id: 'b', operation: 'x.y' },
    ];
    expect(orderProblems(steps)).toEqual({ a: ['b'] });
    expect(orderProblems(moveStep(steps, 0, 1))).toEqual({});
  });
});
