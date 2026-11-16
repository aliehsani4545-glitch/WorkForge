import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { Comparison, Expr } from '@/api/types';
import { NavigationProvider } from '@/app/navigation';
import { PROJECT, projectFile } from '@/test/fileFixtures';
import { fail, installMockBridge, ok, type RouteHandler } from '@/test/mockBridge';
import { ALLOWED_VALUES_TEMPLATE, MAX_DURATION_TEMPLATE, MAX_PER_GROUP_TEMPLATE, TEMPLATES, rule, ruleRun } from '@/test/ruleFixtures';

import { ConditionBuilder } from './ConditionBuilder';
import { COMPARE_OPS, defaultGroup, normalizeBody, setCompareOp, validateExpr } from './exprModel';
import { RuleBuilderPage } from './RuleBuilderPage';
import { RuleEditor } from './RuleEditor';
import { RunView } from './RunView';
import { errorMessages } from './ruleModel';

const CONTRACT_OPS = ['eq', 'ne', 'lt', 'le', 'gt', 'ge', 'in', 'not_in', 'between', 'is_null', 'not_null', 'matches', 'contains', 'starts_with', 'ends_with'];

function Harness({ columns, initial, onValue }: { columns: string[]; initial?: Expr; onValue: (e: Expr) => void }) {
  const [value, setValue] = useState<Expr>(initial ?? defaultGroup(columns));
  return (
    <ConditionBuilder
      label="Condition"
      value={value}
      columns={columns}
      onChange={(e) => {
        setValue(e);
        onValue(e);
      }}
    />
  );
}

function change(el: HTMLElement, value: string) {
  fireEvent.change(el, { target: { value } });
}

describe('condition builder', () => {
  it("produces the exact Expr for (Shift == 'Night' AND hours_between(Start, End) <= 12)", () => {
    let out: Expr | undefined;
    render(<Harness columns={['Shift', 'Start', 'End']} onValue={(e) => (out = e)} />);
    change(screen.getAllByLabelText('Value')[0]!, 'Night');
    fireEvent.click(screen.getByRole('button', { name: 'Add condition' }));
    change(screen.getAllByLabelText('Left operand type')[1]!, 'function');
    change(screen.getByLabelText('Function'), 'hours_between');
    const cols = screen.getAllByLabelText('Column');
    change(cols[1]!, 'Start');
    change(cols[2]!, 'End');
    change(screen.getAllByLabelText('Operator')[1]!, 'le');
    change(screen.getAllByLabelText('Value type')[1]!, 'number');
    change(screen.getAllByLabelText('Value')[1]!, '12');
    expect(out).toEqual({
      type: 'logical',
      op: 'and',
      args: [
        { type: 'compare', op: 'eq', left: { type: 'column', name: 'Shift' }, right: { type: 'literal', value: 'Night', value_type: 'auto' } },
        {
          type: 'compare',
          op: 'le',
          left: { type: 'function', name: 'hours_between', args: [{ type: 'column', name: 'Start' }, { type: 'column', name: 'End' }] },
          right: { type: 'literal', value: 12, value_type: 'number' },
        },
      ],
    });
  });

  it("produces NOT(Status == 'Closed' OR Hours > 40)", () => {
    let out: Expr | undefined;
    render(<Harness columns={['Status', 'Hours']} onValue={(e) => (out = e)} />);
    change(screen.getAllByLabelText('Value')[0]!, 'Closed');
    fireEvent.click(screen.getByRole('button', { name: 'Add condition' }));
    change(screen.getAllByLabelText('Column')[1]!, 'Hours');
    change(screen.getAllByLabelText('Operator')[1]!, 'gt');
    change(screen.getAllByLabelText('Value type')[1]!, 'number');
    change(screen.getAllByLabelText('Value')[1]!, '40');
    change(screen.getByLabelText('Group operator'), 'or');
    change(screen.getAllByLabelText('Group operator')[0]!, 'not');
    const c1 = { type: 'compare', op: 'eq', left: { type: 'column', name: 'Status' }, right: { type: 'literal', value: 'Closed', value_type: 'auto' } };
    const c2 = { type: 'compare', op: 'gt', left: { type: 'column', name: 'Hours' }, right: { type: 'literal', value: 40, value_type: 'number' } };
    expect(out).toEqual({ type: 'logical', op: 'not', args: [{ type: 'logical', op: 'or', args: [c1, c2] }] });
    // The NOT group holds exactly one child, so it offers no "Add condition" at its level.
    expect(screen.getAllByRole('group', { name: /Condition group/ })).toHaveLength(2);
  });

  it('limits the operator list to the contract operators', () => {
    render(<Harness columns={['A']} onValue={() => undefined} />);
    const select = screen.getByLabelText('Operator') as HTMLSelectElement;
    expect(Array.from(select.options).map((o) => o.value)).toEqual(CONTRACT_OPS);
    expect(COMPARE_OPS.map((o) => o.value)).toEqual(CONTRACT_OPS);
  });

  it('between requires an upper bound', () => {
    let out: Expr | undefined;
    render(<Harness columns={['Hours']} onValue={(e) => (out = e)} />);
    change(screen.getByLabelText('Operator'), 'between');
    const cmp = (out as { args: Comparison[] }).args[0]!;
    expect(cmp.op).toBe('between');
    expect(cmp.upper).toEqual({ type: 'literal', value: '', value_type: 'auto' });
    expect(screen.getByLabelText('Upper bound type')).toBeTruthy();
    const withoutUpper: Comparison = { type: 'compare', op: 'between', left: { type: 'column', name: 'Hours' }, right: { type: 'literal', value: 0, value_type: 'number' } };
    expect(validateExpr(withoutUpper, 'Condition').join(' ')).toMatch(/upper bound/);
    expect(validateExpr({ ...withoutUpper, upper: { type: 'literal', value: 24, value_type: 'number' } }, 'Condition')).toEqual([]);
  });

  it('in / not_in use a list literal', () => {
    let out: Expr | undefined;
    render(<Harness columns={['Shift']} onValue={(e) => (out = e)} />);
    change(screen.getByLabelText('Value'), 'Night');
    change(screen.getByLabelText('Operator'), 'in');
    expect((out as { args: Comparison[] }).args[0]!.right).toEqual({ type: 'literal', value: ['Night'], value_type: 'auto' });
    fireEvent.click(screen.getByRole('button', { name: 'Add value' }));
    change(screen.getByLabelText('List value 2'), 'Day');
    change(screen.getByLabelText('Operator'), 'not_in');
    expect((out as { args: Comparison[] }).args[0]).toEqual({
      type: 'compare',
      op: 'not_in',
      left: { type: 'column', name: 'Shift' },
      right: { type: 'literal', value: ['Night', 'Day'], value_type: 'auto' },
    });
    const scalar = setCompareOp((out as { args: Comparison[] }).args[0]!, 'eq');
    expect(scalar.right).toEqual({ type: 'literal', value: 'Night', value_type: 'auto' });
  });

  it('normalises Pydantic dumps of every template losslessly (modulo defaults)', () => {
    expect(normalizeBody(MAX_DURATION_TEMPLATE.example.body)).toEqual({
      kind: 'row',
      condition: {
        type: 'compare',
        op: 'le',
        left: { type: 'function', name: 'hours_between', args: [{ type: 'column', name: 'Shift Start' }, { type: 'column', name: 'Shift End' }] },
        right: { type: 'literal', value: 12, value_type: 'auto' },
      },
    });
    expect(normalizeBody(ALLOWED_VALUES_TEMPLATE.example.body)).toEqual({
      kind: 'row',
      condition: {
        type: 'compare',
        op: 'in',
        left: { type: 'column', name: 'Status' },
        right: { type: 'literal', value: ['Active', 'On leave', 'Terminated'], value_type: 'auto' },
        case_sensitive: false,
      },
    });
    expect(normalizeBody(MAX_PER_GROUP_TEMPLATE.example.body)).toEqual({ kind: 'aggregate', group_by: ['Employee'], aggregate: 'sum', column: 'Hours', op: 'le', value: 40 });
  });
});

const FILE = projectFile({ id: 'pfl_0000000000000001', name: 'shifts.csv', status: 'inspected' });
const BASE = `/api/v1/projects/${PROJECT.id}`;

function editorRoutes(extra: RouteHandler = () => fail(404, 'not_found', 'x')): RouteHandler {
  return (method, path, body) => {
    if (method === 'GET' && path === `${BASE}/files/${FILE.id}/tables`) return ok(['data']);
    if (method === 'GET' && path.startsWith(`${BASE}/files/${FILE.id}/quality`)) return fail(404, 'not_analyzed', 'Not analysed');
    return extra(method, path, body);
  };
}

function renderEditor() {
  return render(
    <BackendStatusProvider>
      <RuleEditor projectId={PROJECT.id} files={[FILE]} templates={TEMPLATES} rule={null} onSaved={() => undefined} onCancel={() => undefined} />
    </BackendStatusProvider>,
  );
}

describe('rule editor', () => {
  it('prefills from a template, keeping the chosen binding', async () => {
    installMockBridge(editorRoutes());
    renderEditor();
    await waitFor(() => expect((screen.getByLabelText('Table') as HTMLSelectElement).value).toBe('data'));
    change(screen.getByLabelText('Start from template'), 'max_duration_hours');
    expect((screen.getByLabelText('Name') as HTMLInputElement).value).toBe('Shift at most 12 hours');
    const json = JSON.parse(screen.getByTestId('rule-json').textContent!);
    expect(json.binding).toEqual({ file_id: FILE.id, table_id: 'data' });
    expect(json.body).toEqual(normalizeBody(MAX_DURATION_TEMPLATE.example.body));
    // Columns are unknown (not analysed): the user types them.
    expect((await screen.findAllByTestId('columns-unknown')).length).toBeGreaterThan(0);
    expect((screen.getAllByLabelText('Column')[0] as HTMLInputElement).value).toBe('Shift Start');
  });

  it('shows rule_invalid errors from the backend as a list', async () => {
    let posted: unknown;
    installMockBridge(
      editorRoutes((method, path, body) => {
        if (method === 'POST' && path === `${BASE}/rules`) {
          posted = body;
          return {
            ok: false,
            status: 422,
            error: { code: 'rule_invalid', message: 'The rule is not valid for the bound table', details: { errors: ['Column "Shift Start" does not exist.', 'Column "Shift End" does not exist.'] } },
          };
        }
        return fail(404, 'not_found', path);
      }),
    );
    renderEditor();
    await waitFor(() => expect((screen.getByLabelText('Table') as HTMLSelectElement).value).toBe('data'));
    change(screen.getByLabelText('Start from template'), 'max_duration_hours');
    fireEvent.click(screen.getByRole('button', { name: 'Create rule' }));
    const list = await screen.findByTestId('rule-invalid-errors');
    expect(within(list).getAllByRole('listitem').map((li) => li.textContent)).toEqual(['Column "Shift Start" does not exist.', 'Column "Shift End" does not exist.']);
    expect(posted).toMatchObject({ name: 'Shift at most 12 hours', binding: { file_id: FILE.id, table_id: 'data' } });
  });

  it('blocks saving with client-side errors (no request)', async () => {
    const mock = installMockBridge(editorRoutes());
    renderEditor();
    await waitFor(() => expect((screen.getByLabelText('Table') as HTMLSelectElement).value).toBe('data'));
    fireEvent.click(screen.getByRole('button', { name: 'Create rule' }));
    expect(screen.getByTestId('client-errors').textContent).toContain('Name is required.');
    expect(mock.request.mock.calls.some(([m]) => m === 'POST')).toBe(false);
  });

  it('extracts messages from both 422 shapes', () => {
    expect(errorMessages({ code: 'rule_invalid', message: 'x', details: { errors: ['a', 'b'] } })).toEqual(['a', 'b']);
    expect(errorMessages({ code: 'validation_failed', message: 'x', details: [{ loc: ['body', 'name'], msg: 'too short', type: 't' }] })).toEqual(['body.name: too short']);
  });
});

describe('run view', () => {
  it('shows totals, status badges, errors with code and fingerprints', () => {
    render(<RunView run={ruleRun()} fileName={(id) => (id === FILE.id ? 'shifts.csv' : undefined)} />);
    expect(screen.getByTestId('total-hard').textContent).toContain('2');
    expect(screen.getByTestId('total-passed').textContent).toContain('1');
    expect(screen.getByTestId('total-violated').textContent).toContain('1');
    expect(screen.getByTestId('total-errored').textContent).toContain('1');
    expect(screen.getByTestId('status-rul_a').textContent).toBe('violated');
    expect(screen.getByTestId('status-rul_b').textContent).toBe('passed');
    expect(screen.getByTestId('status-rul_c').textContent).toBe('error');
    fireEvent.click(screen.getByRole('button', { name: 'Show details for Shift at most 12 hours' }));
    expect(screen.getByTestId('violations-rul_a').textContent).toContain('row 4');
    fireEvent.click(screen.getByRole('button', { name: 'Show details for Department exists' }));
    expect(screen.getByTestId('result-error').textContent).toContain('grant_file_missing');
    expect(screen.getByText('cd'.repeat(32))).toBeTruthy();
  });
});

describe('RuleBuilderPage', () => {
  it('enabled toggle sends PATCH {enabled}', async () => {
    let patched: unknown;
    const r = rule();
    installMockBridge((method, path, body) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/files`) return ok([FILE]);
      if (method === 'GET' && path === '/api/v1/rules/templates') return ok(TEMPLATES);
      if (method === 'GET' && path === `${BASE}/rules`) return ok([patched ? { ...r, enabled: false, version: 2 } : r]);
      if (method === 'GET' && path === `${BASE}/rules/runs`) return ok([]);
      if (method === 'PATCH' && path === `${BASE}/rules/${r.id}`) {
        patched = body;
        return ok({ ...r, enabled: false, version: 2 });
      }
      return fail(404, 'not_found', path);
    });
    render(
      <BackendStatusProvider>
        <NavigationProvider initial="rule-builder">
          <RuleBuilderPage />
        </NavigationProvider>
      </BackendStatusProvider>,
    );
    const toggle = await screen.findByRole('switch', { name: `Enable ${r.name}` });
    expect(toggle.getAttribute('aria-checked')).toBe('true');
    fireEvent.click(toggle);
    await waitFor(() => expect(patched).toEqual({ enabled: false }));
    await waitFor(() => expect(screen.getByRole('switch', { name: `Enable ${r.name}` }).getAttribute('aria-checked')).toBe('false'));
  });

  it('runs selected rules and shows the run', async () => {
    let runBody: unknown;
    const r = rule();
    let done = false;
    installMockBridge((method, path, body) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/files`) return ok([FILE]);
      if (method === 'GET' && path === '/api/v1/rules/templates') return ok(TEMPLATES);
      if (method === 'GET' && path === `${BASE}/rules`) return ok([r]);
      if (method === 'GET' && path === `${BASE}/rules/runs`) return ok(done ? [{ run_id: 'run_0000000000000001', created_at: '2026-11-15T11:00:00Z', hard_violations: 2, soft_penalty: 0, rules_passed: 1, rules_violated: 1, rules_errored: 1 }] : []);
      if (method === 'POST' && path === `${BASE}/rules/runs`) {
        runBody = body;
        return ok({ id: 'job_r', kind: 'rules.run', project_id: PROJECT.id, status: 'queued', progress: null, message: null, created_at: '', started_at: null, finished_at: null, cancel_requested: false, result: null, error: null }, 202);
      }
      if (method === 'GET' && path === '/api/v1/jobs/job_r') {
        done = true;
        return ok({ id: 'job_r', kind: 'rules.run', project_id: PROJECT.id, status: 'succeeded', progress: 1, message: null, created_at: '', started_at: null, finished_at: null, cancel_requested: false, result: { run_id: 'run_0000000000000001' }, error: null });
      }
      if (method === 'GET' && path === `${BASE}/rules/runs/run_0000000000000001`) return ok(ruleRun());
      return fail(404, 'not_found', path);
    });
    render(
      <BackendStatusProvider>
        <NavigationProvider initial="rule-builder">
          <RuleBuilderPage />
        </NavigationProvider>
      </BackendStatusProvider>,
    );
    const selectBox = await screen.findByLabelText(`Select ${r.name}`);
    expect(screen.getByRole('button', { name: 'Run selected (0)' }).hasAttribute('disabled')).toBe(true);
    fireEvent.click(selectBox);
    fireEvent.click(screen.getByRole('button', { name: 'Run selected (1)' }));
    expect(await screen.findByTestId('run-view')).toBeTruthy();
    expect(runBody).toEqual({ rule_ids: [r.id] });
  });
});
