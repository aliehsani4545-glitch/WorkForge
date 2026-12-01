import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { ApiResult, HttpMethod } from '@shared/contracts/bridge';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { VerificationStatus } from '@/api/types';
import { NavigationProvider } from '@/app/navigation';
import { PROJECT, projectFile } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';
import {
  METHOD_WITH_SCHEMA,
  PLANNED_METHOD,
  PRIVACY_NOTICE,
  exportRecord,
  finding,
  findingDetail,
  history,
  job,
  preview,
  reviewImport,
  reviewImportDetail,
  verification,
} from '@/test/reviewFixtures';

import { ReviewCenterPage } from './ReviewCenterPage';
import { STATUS_LABELS, STATUS_TONES, buildParameters, groupByRound, schemaFields, schemaErrors } from './reviewModel';
import { StatusBadge } from './shared';

const BASE = `/api/v1/projects/${PROJECT.id}`;
const FILE = projectFile({ status: 'inspected', latest_inspection_id: 'ins_1' });
const XSS = 'Totals are wrong <img src=x onerror=alert(1)> see G24';

type Override = (method: HttpMethod, path: string, body?: unknown) => ApiResult | undefined;

function defaults(method: HttpMethod, path: string): ApiResult | undefined {
  if (method !== 'GET') return undefined;
  if (path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
  if (path === `${BASE}/files`) return ok([FILE]);
  if (path === `${BASE}/reviews/exports`) return ok([]);
  if (path === `${BASE}/reviews/imports`) return ok([]);
  if (path.startsWith(`${BASE}/reviews/findings`) && !path.slice(`${BASE}/reviews/findings`.length).startsWith('/')) return ok([]);
  if (path === `${BASE}/reviews/internal-findings`) return ok([]);
  if (path === `${BASE}/reviews/history`) return ok([]);
  if (path === '/api/v1/review/methods') return ok([METHOD_WITH_SCHEMA, PLANNED_METHOD]);
  return undefined;
}

function setup(override: Override = () => undefined, pick?: Parameters<typeof installMockBridge>[2]) {
  const mock = installMockBridge(
    (method, path, body) => override(method, path, body) ?? defaults(method, path) ?? fail(404, 'not_found', `${method} ${path}`),
    undefined,
    pick,
  );
  render(
    <BackendStatusProvider>
      <NavigationProvider initial="review-center">
        <ReviewCenterPage />
      </NavigationProvider>
    </BackendStatusProvider>,
  );
  return mock;
}

async function openTab(name: string) {
  fireEvent.click(await screen.findByRole('tab', { name }));
}

function change(el: HTMLElement, value: string) {
  fireEvent.change(el, { target: { value } });
}

function bodiesOf(mock: ReturnType<typeof installMockBridge>, method: HttpMethod, path: string): unknown[] {
  return mock.request.mock.calls.filter((c) => c[0] === method && c[1] === path).map((c) => c[2]);
}

const exportButton = () => screen.getByRole('button', { name: 'Export' });
const confirmBox = () => screen.getByLabelText('I have reviewed what will be included') as HTMLInputElement;

describe('Review Center - export', () => {
  it('enables Export only after a preview and the confirmation checkbox; edits clear both; Save calls saveExport(projectId, exportId)', async () => {
    const record = exportRecord();
    const mock = setup((method, path) => {
      if (method === 'POST' && path === `${BASE}/reviews/exports/preview`) return ok(preview());
      if (method === 'POST' && path === `${BASE}/reviews/exports`) return ok(job({ result: record }), 202);
      return undefined;
    });
    const fileBox = await screen.findByLabelText('data.csv');
    expect((fileBox as HTMLInputElement).checked).toBe(false); // nothing selected by default
    expect(exportButton().hasAttribute('disabled')).toBe(true);
    expect(confirmBox().disabled).toBe(true);

    fireEvent.click(fileBox);
    fireEvent.click(screen.getByRole('button', { name: 'Preview contents' }));
    const notice = await screen.findByTestId('privacy-notice');
    expect(notice.textContent).toBe(PRIVACY_NOTICE); // verbatim, including the anonymisation caveat
    expect(screen.getByText('Data extracts (row-level data)')).toBeTruthy();
    expect(exportButton().hasAttribute('disabled')).toBe(true);

    fireEvent.click(confirmBox());
    expect(exportButton().hasAttribute('disabled')).toBe(false);

    // Any edit invalidates the preview and the confirmation.
    change(screen.getByLabelText('Format'), 'json');
    expect(screen.queryByTestId('privacy-notice')).toBeNull();
    expect(confirmBox().checked).toBe(false);
    expect(exportButton().hasAttribute('disabled')).toBe(true);

    fireEvent.click(screen.getByRole('button', { name: 'Preview contents' }));
    await screen.findByTestId('privacy-notice');
    fireEvent.click(confirmBox());
    fireEvent.click(exportButton());

    expect(await screen.findByTestId('export-success')).toBeTruthy();
    const previewBodies = bodiesOf(mock, 'POST', `${BASE}/reviews/exports/preview`) as Array<Record<string, unknown>>;
    expect(previewBodies.at(-1)).toMatchObject({ user_confirmed_contents: false, project_file_ids: [FILE.id], format: 'json', mode: 'metadata_only' });
    const exportBodies = bodiesOf(mock, 'POST', `${BASE}/reviews/exports`);
    expect(exportBodies).toEqual([{ ...previewBodies.at(-1)!, user_confirmed_contents: true }]);
    expect(screen.getByText(record.sha256)).toBeTruthy();
    expect(screen.getByTestId('send-steps').textContent).toMatch(/claude\.ai/);

    fireEvent.click(screen.getByRole('button', { name: `Save to disk… ${record.review_id}` }));
    await waitFor(() => expect(mock.bridge.files.saveExport).toHaveBeenCalledWith(PROJECT.id, record.review_id));
  });

  it('enables the anonymise input only in anonymised mode', async () => {
    setup();
    const input = (await screen.findByLabelText('Columns to anonymise')) as HTMLInputElement;
    expect(input.disabled).toBe(true);
    change(screen.getByLabelText('Mode'), 'full_file');
    expect(input.disabled).toBe(true);
    change(screen.getByLabelText('Mode'), 'anonymized');
    expect((screen.getByLabelText('Columns to anonymise') as HTMLInputElement).disabled).toBe(false);
  });

  it('saves a past export from the history table', async () => {
    const record = exportRecord({ review_id: 'REV-20261110-00000001' });
    const mock = setup((method, path) => (method === 'GET' && path === `${BASE}/reviews/exports` ? ok([record]) : undefined));
    fireEvent.click(await screen.findByRole('button', { name: `Save… ${record.review_id}` }));
    await waitFor(() => expect(mock.bridge.files.saveExport).toHaveBeenCalledWith(PROJECT.id, record.review_id));
  });
});

const GRANT = { grant_id: 'grt_review', name: 'review.json', extension: '.json', size_bytes: 100, created_at: '2026-11-16T10:00:00Z' };

describe('Review Center - import', () => {
  it('shows the project mismatch dialog and retries with accept_project_mismatch', async () => {
    const mock = setup(
      (method, path, body) => {
        if (method === 'POST' && path === `${BASE}/reviews/imports`) {
          const b = body as { accept_project_mismatch: boolean };
          return b.accept_project_mismatch ? ok(reviewImportDetail({ project_mismatch_accepted: true })) : fail(409, 'project_mismatch', 'Different project', { document_project_id: 'prj_other', review_id: 'REV-x' });
        }
        return undefined;
      },
      () => ok([GRANT]),
    );
    await openTab('Import review');
    fireEvent.click(screen.getByRole('button', { name: 'Choose file…' }));
    const dialog = await screen.findByRole('alertdialog');
    expect(within(dialog).getByText('prj_other')).toBeTruthy();
    expect(within(dialog).getByText(PROJECT.id)).toBeTruthy();
    expect(mock.pick).toHaveBeenCalledWith({ kind: 'review', multiple: false });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Import anyway' }));
    expect(await screen.findByTestId('import-summary')).toBeTruthy();
    expect(bodiesOf(mock, 'POST', `${BASE}/reviews/imports`)).toEqual([
      { grant_id: 'grt_review', accept_project_mismatch: false, attach_to_review_id: null },
      { grant_id: 'grt_review', accept_project_mismatch: true, attach_to_review_id: null },
    ]);
    expect(screen.queryByRole('alertdialog')).toBeNull();
  });

  it('reports already_imported', async () => {
    setup((method, path) => (method === 'POST' && path === `${BASE}/reviews/imports` ? fail(409, 'already_imported', 'Imported before as imp_0001') : undefined), () => ok([GRANT]));
    await openTab('Import review');
    fireEvent.click(screen.getByRole('button', { name: 'Choose file…' }));
    expect(await screen.findByText('Already imported')).toBeTruthy();
    expect(screen.getByText(/This exact file was imported into this project before/)).toBeTruthy();
  });

  it('lists schema_invalid errors', async () => {
    setup(
      (method, path) =>
        method === 'POST' && path === `${BASE}/reviews/imports` ? fail(422, 'schema_invalid', 'Invalid', [{ path: 'findings/0/severity', message: "'urgent' is not one of" }]) : undefined,
      () => ok([GRANT]),
    );
    await openTab('Import review');
    fireEvent.click(screen.getByRole('button', { name: 'Choose file…' }));
    const list = await screen.findByTestId('schema-errors');
    expect(list.textContent).toContain('findings/0/severity');
    expect(list.textContent).toContain("'urgent' is not one of");
  });

  it('shows the import summary with rejected findings, warnings and ignored members', async () => {
    const imp = reviewImportDetail({
      linked_export: false,
      linked_export_id: null,
      rejected_findings: [{ index: 2, finding_id: 'F003', errors: ['severity: must be one of critical, high'] }],
      warnings: ['Unknown top-level field: extra'],
      ignored_members: [{ member: 'notes.txt', reason: 'not an allowlisted member' }],
    });
    setup((method, path) => (method === 'POST' && path === `${BASE}/reviews/imports` ? ok(imp) : undefined), () => ok([GRANT]));
    await openTab('Import review');
    fireEvent.click(screen.getByRole('button', { name: 'Choose file…' }));
    const summary = await screen.findByTestId('import-summary');
    expect(within(summary).getByText('anthropic')).toBeTruthy();
    expect(within(summary).getByText('No')).toBeTruthy(); // linked export
    const rejected = within(summary).getByTestId('rejected-findings');
    expect(within(rejected).getByText('F003')).toBeTruthy();
    expect(within(rejected).getByText('severity: must be one of critical, high')).toBeTruthy();
    expect(within(summary).getByText('Unknown top-level field: extra')).toBeTruthy();
    expect(within(summary).getByText(/notes\.txt/)).toBeTruthy();
  });

  it('asks which review a markdown-only report belongs to and retries with attach_to_review_id', async () => {
    const mock = setup(
      (method, path, body) => {
        if (method === 'GET' && path === `${BASE}/reviews/exports`) return ok([exportRecord()]);
        if (method === 'POST' && path === `${BASE}/reviews/imports`) {
          return (body as { attach_to_review_id: string | null }).attach_to_review_id ? ok(reviewImportDetail({ kind: 'markdown_only', has_markdown_report: true, finding_count: 0 })) : fail(422, 'review_link_required', 'Markdown only');
        }
        return undefined;
      },
      () => ok([{ ...GRANT, name: 'report.md', extension: '.md' }]),
    );
    await openTab('Import review');
    fireEvent.click(screen.getByRole('button', { name: 'Choose file…' }));
    const picker = await screen.findByTestId('review-link-picker');
    await waitFor(() => expect((within(picker).getByLabelText('Attach to review') as HTMLSelectElement).options.length).toBe(2));
    change(within(picker).getByLabelText('Attach to review'), 'REV-20261116-abcdef01');
    fireEvent.click(within(picker).getByRole('button', { name: 'Attach and import' }));
    expect(await screen.findByTestId('import-summary')).toBeTruthy();
    expect(bodiesOf(mock, 'POST', `${BASE}/reviews/imports`).at(-1)).toEqual({ grant_id: 'grt_review', accept_project_mismatch: false, attach_to_review_id: 'REV-20261116-abcdef01' });
  });
});

describe('Review Center - status badges', () => {
  it('uses exactly the six labels with distinct tones', () => {
    const statuses: VerificationStatus[] = ['CONFIRMED', 'CONTRADICTED', 'PARTIALLY_CONFIRMED', 'NOT_VERIFIABLE', 'REQUIRES_HUMAN_REVIEW', 'PENDING'];
    render(
      <div>
        {statuses.map((s) => (
          <StatusBadge key={s} status={s} />
        ))}
      </div>,
    );
    for (const label of ['Confirmed', 'Contradicted', 'Partially confirmed', 'Not verifiable', 'Requires human review', 'Pending']) expect(screen.getByText(label)).toBeTruthy();
    expect(Object.values(STATUS_LABELS)).toHaveLength(6);
    expect(new Set(Object.values(STATUS_TONES)).size).toBe(6);
  });
});

describe('Review Center - findings', () => {
  const imp = reviewImport();

  function findingsRoutes(f = finding(), extra: Override = () => undefined): Override {
    return (method, path, body) => {
      const r = extra(method, path, body);
      if (r) return r;
      if (method === 'GET' && path === `${BASE}/reviews/imports`) return ok([imp]);
      if (method === 'GET' && path.startsWith(`${BASE}/reviews/findings?`)) return ok([f]);
      if (method === 'GET' && path === `${BASE}/reviews/findings`) return ok([f]);
      if (method === 'GET' && path === `${BASE}/reviews/findings/${f.id}`) return ok(findingDetail(f));
      return undefined;
    };
  }

  async function openDetail(claimId = 'F001') {
    await openTab('Findings & verification');
    fireEvent.click(await screen.findByText(claimId));
    return screen.findByTestId('finding-detail');
  }

  it('sends the selected filters and queues as query parameters', async () => {
    const mock = setup(findingsRoutes());
    await openTab('Findings & verification');
    await screen.findByText('F001');
    change(screen.getByLabelText('Status'), 'CONFIRMED');
    await waitFor(() => expect(screen.getByRole('option', { name: 'high' })).toBeTruthy());
    change(screen.getByLabelText('Severity'), 'high');
    change(screen.getByLabelText('Category'), 'data_quality');
    change(screen.getByLabelText('Reviewer / provider'), 'anthropic');
    change(screen.getByLabelText('Round'), '2');
    change(screen.getByLabelText('Import'), imp.import_id);
    const paths = () => mock.request.mock.calls.map((c) => c[1] as string);
    await waitFor(() =>
      expect(paths()).toContain(`${BASE}/reviews/findings?status=CONFIRMED&severity=high&category=data_quality&provider=anthropic&round=2&import_id=imp_0001`),
    );
    fireEvent.click(screen.getByRole('button', { name: /Human review queue/ }));
    await waitFor(() => expect(paths().some((p) => p.startsWith(`${BASE}/reviews/findings?status=REQUIRES_HUMAN_REVIEW&`))).toBe(true));
  });

  it("renders the reviewer's claim as literal text, never as HTML", async () => {
    setup(findingsRoutes(finding({ claim: XSS, reasoning: '<script>alert(1)</script>' })));
    const detail = await openDetail();
    const claim = within(detail).getByTestId('original-claim');
    expect(claim.textContent).toBe(XSS);
    expect(within(detail).getByText("Reviewer's original wording (untrusted)")).toBeTruthy();
    expect(screen.getAllByText(/<img src=x onerror=alert\(1\)>/).length).toBeGreaterThan(0);
    expect(document.querySelector('img')).toBeNull();
    expect(document.querySelector('script')).toBeNull();
  });

  it('shows the current verification, why-this-status and history', async () => {
    const v1 = verification({ verification_id: 'ver_a', status: 'REQUIRES_HUMAN_REVIEW', status_reason: 'No criterion given', created_at: '2026-11-16T11:30:00Z' });
    const v2 = verification({ verification_id: 'ver_b', status: 'NOT_VERIFIABLE', status_reason: 'Table missing', additional_requirements: ['Attach the 2025 roster'], decided_by: 'system' });
    const f = finding({ current_status: 'NOT_VERIFIABLE', latest_verification_id: 'ver_b' });
    setup(findingsRoutes(f, (m, p) => (m === 'GET' && p === `${BASE}/reviews/findings/${f.id}` ? ok(findingDetail(f, [v2, v1])) : undefined)));
    const detail = await openDetail();
    const current = await within(detail).findByTestId('current-verification');
    expect(within(current).getByText('Table missing')).toBeTruthy();
    expect(within(current).getByText('What is needed to verify it')).toBeTruthy();
    expect(within(current).getByText('Attach the 2025 roster')).toBeTruthy();
    const timeline = within(detail).getByRole('list', { name: 'Verification history' });
    const items = within(timeline).getAllByRole('listitem');
    expect(items[0]!.textContent).toContain('No criterion given'); // oldest first
    expect(items[1]!.textContent).toContain('Table missing');
    expect(within(detail).getByText('Decisions never modify your files, rules or models.', { exact: false })).toBeTruthy();
  });

  it('requires a status and a note before an override is submitted', async () => {
    const posted: unknown[] = [];
    const f = finding();
    setup(
      findingsRoutes(f, (m, p, b) => {
        if (m === 'POST' && p === `${BASE}/reviews/findings/${f.id}/decisions`) {
          posted.push(b);
          return ok({ decision_id: 'dec_1', finding_key: f.id, decision: 'override_status', payload: { status: 'CONFIRMED' }, note: 'checked', created_at: '2026-11-16T12:00:00Z' });
        }
        return undefined;
      }),
    );
    const detail = await openDetail();
    const overrideBtn = () => within(detail).getByRole('button', { name: 'Override status' });
    expect(overrideBtn().hasAttribute('disabled')).toBe(true);
    change(within(detail).getByLabelText('Override status to'), 'CONFIRMED');
    expect(overrideBtn().hasAttribute('disabled')).toBe(true); // note still missing
    fireEvent.click(overrideBtn());
    expect(posted).toHaveLength(0);
    change(within(detail).getByLabelText('Note'), 'Checked by hand against the roster');
    expect(overrideBtn().hasAttribute('disabled')).toBe(false);
    fireEvent.click(overrideBtn());
    await waitFor(() => expect(posted).toEqual([{ decision: 'override_status', payload: { status: 'CONFIRMED' }, note: 'Checked by hand against the roster' }]));
  });

  it('generates the assign-method form from parameters_schema, enforces required fields and sends a VerifyRequest', async () => {
    const verifyBodies: unknown[] = [];
    const f = finding();
    setup(
      findingsRoutes(f, (m, p, b) => {
        if (m === 'POST' && p === `${BASE}/reviews/findings/${f.id}/verify`) {
          verifyBodies.push(b);
          return ok(job({ kind: 'review.verify', result: {} }), 202);
        }
        return undefined;
      }),
    );
    const detail = await openDetail();
    const methodSelect = (await within(detail).findByLabelText('Verification method')) as HTMLSelectElement;
    await waitFor(() => expect(Array.from(methodSelect.options).map((o) => o.value)).toEqual(['', 'workload_distribution'])); // planned methods are not offered
    change(methodSelect, 'workload_distribution');
    const form = within(detail).getByRole('form', { name: 'Parameters for Workload distribution' });
    for (const label of ['file_id (required)', 'table_id (required)', 'aggregate', 'cv_threshold', 'min_neighbors', 'allow_touching', 'id_columns']) {
      expect(within(form).getByLabelText(label)).toBeTruthy();
    }
    expect((within(form).getByLabelText('aggregate') as HTMLSelectElement).tagName).toBe('SELECT');
    fireEvent.click(within(form).getByRole('button', { name: 'Verify with this method' }));
    expect(within(form).getAllByText('Required')).toHaveLength(2);
    expect(verifyBodies).toHaveLength(0);

    change(within(form).getByLabelText('file_id (required)'), 'pfl_0000000000000001');
    change(within(form).getByLabelText('table_id (required)'), 'data');
    change(within(form).getByLabelText('aggregate'), 'mean');
    change(within(form).getByLabelText('cv_threshold'), '0.5');
    change(within(form).getByLabelText('id_columns'), 'Employee, Date');
    change(within(form).getByLabelText('allow_touching'), 'false');
    fireEvent.click(within(form).getByRole('button', { name: 'Verify with this method' }));
    await waitFor(() =>
      expect(verifyBodies).toEqual([
        {
          method_id: 'workload_distribution',
          parameters: { file_id: 'pfl_0000000000000001', table_id: 'data', aggregate: 'mean', cv_threshold: 0.5, allow_touching: false, id_columns: ['Employee', 'Date'] },
        },
      ]),
    );
  });

  it('shows verify-all job progress and the result', async () => {
    let polls = 0;
    const mock = setup(
      findingsRoutes(finding(), (m, p) => {
        if (m === 'POST' && p === `${BASE}/reviews/imports/${imp.import_id}/verify-all`) return ok(job({ id: 'job_va', kind: 'review.verify_all', status: 'running', progress: 0.33, message: 'Verifying 1 of 3', result: null, finished_at: null }), 202);
        if (m === 'GET' && p === '/api/v1/jobs/job_va') {
          polls++;
          return polls < 2
            ? ok(job({ id: 'job_va', status: 'running', progress: 0.66, message: 'Verifying 2 of 3', result: null, finished_at: null }))
            : ok(job({ id: 'job_va', status: 'succeeded', progress: 1, result: { verified: 3, by_status: { CONFIRMED: 2, NOT_VERIFIABLE: 1 } } }));
        }
        return undefined;
      }),
    );
    await openTab('Findings & verification');
    await screen.findByText('F001');
    change(screen.getByLabelText('Import'), imp.import_id);
    fireEvent.click(await screen.findByRole('button', { name: 'Verify all pending' }));
    const progress = await screen.findByTestId('verify-all-progress');
    expect(within(progress).getByRole('progressbar')).toBeTruthy();
    expect(progress.textContent).toContain('Verifying 1 of 3');
    expect(bodiesOf(mock, 'POST', `${BASE}/reviews/imports/${imp.import_id}/verify-all`)).toEqual([{ only_pending: true }]);
    const result = await screen.findByTestId('verify-all-result', {}, { timeout: 4000 });
    expect(result.textContent).toContain('Verified 3 finding(s)');
    expect(within(result).getByText('Confirmed')).toBeTruthy();
    expect(screen.queryByTestId('verify-all-progress')).toBeNull();
  });
});

describe('Review Center - verification response', () => {
  it('exports a response for the verified findings by default and offers Save', async () => {
    const imp = reviewImport();
    const verified = finding({ id: 'fnd_v', finding_id: 'F010', current_status: 'CONFIRMED' });
    const pending = finding({ id: 'fnd_p', finding_id: 'F011', current_status: 'PENDING' });
    const rec = exportRecord({ review_id: 'VRS-20261116-00000002', document_type: 'verification_response', related_import_id: imp.import_id, round: 3 });
    const mock = setup((m, p) => {
      if (m === 'GET' && p === `${BASE}/reviews/imports`) return ok([imp]);
      if (m === 'GET' && p === `${BASE}/reviews/findings?import_id=${imp.import_id}`) return ok([verified, pending]);
      if (m === 'POST' && p === `${BASE}/reviews/imports/${imp.import_id}/verification-response`) return ok(job({ result: rec }), 202);
      return undefined;
    });
    await openTab('Verification response');
    change(await screen.findByLabelText('Import'), imp.import_id);
    expect(((await screen.findByLabelText('F010')) as HTMLInputElement).checked).toBe(true);
    expect((screen.getByLabelText('F011') as HTMLInputElement).checked).toBe(false);
    expect((screen.getByLabelText('F011') as HTMLInputElement).disabled).toBe(true); // unverified findings cannot be exported
    fireEvent.click(screen.getByRole('button', { name: 'Export verification response (1)' }));
    expect(await screen.findByTestId('response-success')).toBeTruthy();
    expect(bodiesOf(mock, 'POST', `${BASE}/reviews/imports/${imp.import_id}/verification-response`)).toEqual([{ format: 'zip', finding_keys: ['fnd_v'] }]);
    fireEvent.click(within(screen.getByTestId('response-success')).getByRole('button', { name: `Save to disk… ${rec.review_id}` }));
    await waitFor(() => expect(mock.bridge.files.saveExport).toHaveBeenCalledWith(PROJECT.id, rec.review_id));
  });
});

describe('Review Center - history and reports', () => {
  it('groups history events by round in ascending order', async () => {
    setup((m, p) => (m === 'GET' && p === `${BASE}/reviews/history` ? ok(history()) : undefined));
    await openTab('History');
    const rounds = await screen.findAllByTestId(/^round-/);
    expect(rounds.map((r) => r.getAttribute('data-testid'))).toEqual(['round-1', 'round-2', 'round-3']);
    expect(rounds[0]!.textContent).toContain('Round 1 - WorkForge export');
    expect(rounds[1]!.textContent).toContain('Round 2 - Reviewer import, WorkForge verification');
    expect(rounds[1]!.textContent).toContain('from anthropic · review REV-1 · 3 finding(s)');
    expect(rounds[1]!.textContent).toContain('Finding F001 · Confirmed · method duplicate_records · by system');
    expect(rounds[2]!.textContent).toContain('Round 3 - WorkForge verification response');
    change(screen.getByLabelText('Event type'), 'import');
    expect(screen.getAllByTestId(/^round-/).map((r) => r.getAttribute('data-testid'))).toEqual(['round-2']);
  });

  it('shows a markdown report as plain text in a <pre>', async () => {
    const md = '# Title\n<b>bold</b> <img src=x onerror=alert(1)> [link](javascript:alert(1))';
    const imp = reviewImport({ has_markdown_report: true });
    setup((m, p) => {
      if (m === 'GET' && p === `${BASE}/reviews/imports`) return ok([imp]);
      if (m === 'GET' && p === `${BASE}/reviews/imports/${imp.import_id}`) return ok(reviewImportDetail({ ...imp, markdown_text: md }));
      return undefined;
    });
    await openTab('Reviewer reports');
    const pre = await screen.findByTestId('markdown-report');
    expect(pre.tagName).toBe('PRE');
    expect(pre.textContent).toBe(md);
    expect(pre.children).toHaveLength(0);
    expect(screen.getByText('Unstructured supporting material - not verified')).toBeTruthy();
    expect(document.querySelector('img, a[href^="javascript"], h1')).toBeNull();
  });
});

describe('Review Center - compare reviews', () => {
  it('pairs two reviews, shows verdict badges and keeps reviewer text literal', async () => {
    const a = reviewImport({ import_id: 'imp_aaaaaaaaaaaaaaaa', review_id: 'REV-A' });
    const b = reviewImport({ import_id: 'imp_bbbbbbbbbbbbbbbb', review_id: 'REV-B' });
    const ref = (key: string, claim: string, status: VerificationStatus) => ({ key, finding_id: key, claim, category: 'risk', severity: 'high', status });
    setup((m, p) => {
      if (m === 'GET' && p === `${BASE}/reviews/imports`) return ok([a, b]);
      if (m === 'GET' && p.startsWith(`${BASE}/reviews/compare?`)) {
        return ok({
          import_a: a.import_id, import_b: b.import_id, provider_a: 'Claude', provider_b: 'Claude',
          pairs: [{ a: ref('F1', XSS, 'CONFIRMED'), b: ref('G1', 'Same issue', 'CONTRADICTED'), basis: 'same_location', similarity: null, status: 'conflict', explanation: 'They disagree.' }],
          only_in_a: [], only_in_b: [ref('G2', 'Only B', 'PENDING')],
          counts: { pairs: 1, agreement: 0, conflict: 1, severity_differs: 0, unresolved: 0, only_in_a: 0, only_in_b: 1 },
          limitations: ['Pairing is rule-based.'],
        });
      }
      return undefined;
    });
    await openTab('Compare reviews');
    const result = await screen.findByTestId('review-comparison');
    expect(within(result).getByText('conflict')).toBeTruthy();
    expect(within(result).getByText(/matched by same location/)).toBeTruthy();
    expect(within(result).getByText(XSS)).toBeTruthy();
    expect(within(result).getByText('Only B')).toBeTruthy();
    expect(document.querySelector('img')).toBeNull();
  });

  it('asks for two reviews when fewer exist', async () => {
    setup((m, p) => (m === 'GET' && p === `${BASE}/reviews/imports` ? ok([reviewImport()]) : undefined));
    await openTab('Compare reviews');
    expect(await screen.findByText('Import two reviews to compare them')).toBeTruthy();
  });
});

describe('reviewModel', () => {
  it('derives field kinds from a JSON schema', () => {
    const fields = schemaFields(METHOD_WITH_SCHEMA.parameters_schema);
    expect(fields.map((f) => [f.name, f.kind, f.required])).toEqual([
      ['file_id', 'string', true],
      ['table_id', 'string', true],
      ['aggregate', 'enum', false],
      ['cv_threshold', 'number', false],
      ['min_neighbors', 'integer', false],
      ['allow_touching', 'boolean', false],
      ['id_columns', 'string_list', false],
    ]);
    expect(schemaFields({ properties: { expected: { type: ['number', 'string'] } } })[0]!.kind).toBe('json');
  });

  it('builds parameters, omitting empty optional fields and validating numbers', () => {
    const fields = schemaFields(METHOD_WITH_SCHEMA.parameters_schema);
    expect(buildParameters(fields, { file_id: 'a', table_id: 'b', min_neighbors: '2.5' }).errors).toEqual({ min_neighbors: 'Enter a whole number' });
    expect(buildParameters(fields, { file_id: 'a', table_id: 'b', cv_threshold: '', min_neighbors: '3' })).toEqual({ parameters: { file_id: 'a', table_id: 'b', min_neighbors: 3 }, errors: {} });
  });

  it('groups by round and narrows schema errors', () => {
    expect(groupByRound(history()).map((g) => g.round)).toEqual([1, 2, 3]);
    expect(groupByRound([{ ...history()[0]!, round: null }, history()[1]!]).map((g) => g.round)).toEqual([1, null]);
    expect(schemaErrors([{ path: 'a', message: 'b' }])).toEqual([{ path: 'a', message: 'b' }]);
    expect(schemaErrors({ errors: [{ path: 'x', message: 'y' }] })).toEqual([{ path: 'x', message: 'y' }]);
    expect(schemaErrors(null)).toEqual([]);
  });
});
