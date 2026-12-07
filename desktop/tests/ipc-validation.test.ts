import { describe, expect, it } from 'vitest';

import { extensionForMediaType, isTrustedSenderUrl, MAX_BODY_BYTES, safeDefaultFileName, validateApiRequest, validatePickOptions, validateSaveAnalysisExportArgs, validateSaveExportArgs, validateSaveScheduleExportArgs } from '../electron/ipc-validation';

describe('validateApiRequest', () => {
  it('accepts normal API calls', () => {
    expect(validateApiRequest('GET', '/api/v1/system/health', undefined).ok).toBe(true);
    expect(validateApiRequest('GET', '/api/v1/projects?include_archived=true', undefined).ok).toBe(true);
    expect(validateApiRequest('POST', '/api/v1/projects', { name: 'x' }).ok).toBe(true);
    expect(validateApiRequest('GET', '/api/v1/files/grants/grt_abc', undefined).ok).toBe(true);
  });

  it.each([
    ['TRACE', '/api/v1/system/health'],
    ['get', '/api/v1/system/health'],
    [42, '/api/v1/system/health'],
  ])('rejects invalid method %s', (m, p) => {
    expect(validateApiRequest(m, p, undefined).ok).toBe(false);
  });

  it.each([
    '/etc/passwd',
    '/api/v2/x',
    '/api/v1/../secret',
    '/api/v1/./system/health',
    '/api/v1//system/health',
    'http://evil.example/api/v1/system/health',
    '/api/v1/system/health#frag',
    '/api/v1/sys tem',
    '/api/v1/\\..\\x',
    '/api/v1/%2e%2e/x',
  ])('rejects bad path %s', (p) => {
    expect(validateApiRequest('GET', p, undefined).ok).toBe(false);
  });

  it('still allows export metadata routes', () => {
    expect(validateApiRequest('GET', '/api/v1/projects/p/reviews/exports', undefined).ok).toBe(true);
    expect(validateApiRequest('GET', '/api/v1/projects/p/reviews/exports/REV-1', undefined).ok).toBe(true);
    expect(validateApiRequest('GET', '/api/v1/projects/p/reviews/exports/REV-1/contents', undefined).ok).toBe(true);
  });

  it('rejects a disallowed query', () => {
    expect(validateApiRequest('GET', '/api/v1/projects?a=<script>', undefined).ok).toBe(false);
  });

  it.each([
    ['POST', '/api/v1/system/shutdown'],
    ['GET', '/api/v1/system/shutdown'],
    ['POST', '/api/v1/system/shutdown/'],
    ['POST', '/api/v1/files/grants'],
    ['POST', '/api/v1/files/grants/'],
    ['GET', '/api/v1/projects/prj_0123456789abcdef/reviews/exports/REV-20261116-abcd1234/content'],
    ['GET', '/api/v1/projects/prj_0123456789abcdef/reviews/exports/REV-20261116-abcd1234/content/'],
    ['GET', '/api/v1/projects/x/reviews/exports/y/content?download=1'],
    ['GET', '/api/v1/projects/prj_0123456789abcdef/scheduling/exports/SCX-20261130-abcd1234/content'],
    ['GET', '/api/v1/projects/prj_0123456789abcdef/scheduling/exports/SCX-20261130-abcd1234/content/'],
  ])('blocks main-only route %s %s', (m, p) => {
    const r = validateApiRequest(m, p, m === 'POST' ? {} : undefined);
    expect(r.ok).toBe(false);
  });

  it('rejects bodies on GET/DELETE and oversize bodies', () => {
    expect(validateApiRequest('GET', '/api/v1/projects', { a: 1 }).ok).toBe(false);
    expect(validateApiRequest('DELETE', '/api/v1/projects/x', { a: 1 }).ok).toBe(false);
    const big = 'x'.repeat(MAX_BODY_BYTES + 1);
    expect(validateApiRequest('POST', '/api/v1/projects', { big }).ok).toBe(false);
  });

  it('rejects non-serializable bodies', () => {
    const cyclic: Record<string, unknown> = {};
    cyclic.self = cyclic;
    expect(validateApiRequest('POST', '/api/v1/projects', cyclic).ok).toBe(false);
  });
});

describe('validatePickOptions', () => {
  it('accepts valid options', () => {
    expect(validatePickOptions({ kind: 'data' }).ok).toBe(true);
    expect(validatePickOptions({ kind: 'review', multiple: true }).ok).toBe(true);
  });
  it.each([null, 'data', { kind: 'exe' }, { kind: 'data', multiple: 'yes' }])('rejects %j', (o) => {
    expect(validatePickOptions(o).ok).toBe(false);
  });
});

describe('isTrustedSenderUrl', () => {
  const fileApp = 'file:///C:/app/frontend/dist/index.html';
  it('trusts the exact app file', () => {
    expect(isTrustedSenderUrl(fileApp, fileApp)).toBe(true);
  });
  it('rejects other files and origins', () => {
    expect(isTrustedSenderUrl('file:///C:/evil/index.html', fileApp)).toBe(false);
    expect(isTrustedSenderUrl('https://evil.example/', fileApp)).toBe(false);
    expect(isTrustedSenderUrl(undefined, fileApp)).toBe(false);
  });
  it('matches protocol + host for the app:// protocol', () => {
    const appUrl = 'app://workforge/index.html';
    expect(isTrustedSenderUrl('app://workforge/index.html', appUrl)).toBe(true);
    expect(isTrustedSenderUrl('app://workforge/other.html', appUrl)).toBe(true);
    expect(isTrustedSenderUrl('app://evil/index.html', appUrl)).toBe(false);
    expect(isTrustedSenderUrl('file:///C:/x/index.html', appUrl)).toBe(false);
  });
  it('matches by origin for the dev server', () => {
    expect(isTrustedSenderUrl('http://localhost:5173/x', 'http://localhost:5173/')).toBe(true);
    expect(isTrustedSenderUrl('http://localhost:5174/', 'http://localhost:5173/')).toBe(false);
  });
});

describe('validateSaveScheduleExportArgs', () => {
  it('accepts only schedule export ids and still allows reading export records', () => {
    expect(validateSaveScheduleExportArgs('prj_0123456789abcdef', 'SCX-20261130-abcd1234').ok).toBe(true);
    for (const [p, e] of [['prj_0123456789abcdef', 'REV-20261116-abcd1234'], ['prj_0123456789abcdef', '../x'], ['x', 'SCX-20261130-abcd1234'], ['prj_0123456789abcdef', 7]] as const) {
      expect(validateSaveScheduleExportArgs(p, e).ok).toBe(false);
    }
    expect(validateApiRequest('GET', '/api/v1/projects/p/scheduling/exports/SCX-20261130-abcd1234', undefined).ok).toBe(true);
    expect(safeDefaultFileName('SCX-20261130-abcd1234.xlsm', 'x.xlsx')).toBe('SCX-20261130-abcd1234.xlsm');
  });
});

describe('validateSaveAnalysisExportArgs', () => {
  it('accepts only analysis export ids; the content route is main-only, records stay readable', () => {
    expect(validateSaveAnalysisExportArgs('prj_0123456789abcdef', 'EXP-20261207-abcd1234').ok).toBe(true);
    for (const [p, e] of [['prj_0123456789abcdef', 'SCX-20261130-abcd1234'], ['prj_0123456789abcdef', 'EXP-20261207-ABCD1234'],
      ['prj_0123456789abcdef', 'EXP-20261207-abcd1234/../x'], ['prj_x', 'EXP-20261207-abcd1234'], ['prj_0123456789abcdef', null]] as const) {
      expect(validateSaveAnalysisExportArgs(p, e).ok).toBe(false);
    }
    for (const path of ['/api/v1/projects/prj_0123456789abcdef/exports/EXP-20261207-abcd1234/content',
      '/api/v1/projects/prj_0123456789abcdef/exports/EXP-20261207-abcd1234/content/']) {
      const v = validateApiRequest('GET', path, undefined);
      expect(v.ok).toBe(false);
      if (!v.ok) expect(v.reason).toBe('route reserved for main process');
    }
    expect(validateApiRequest('GET', '/api/v1/projects/prj_0123456789abcdef/exports/EXP-20261207-abcd1234', undefined).ok).toBe(true);
    expect(validateApiRequest('GET', '/api/v1/projects/prj_0123456789abcdef/exports?module=workbook_xray', undefined).ok).toBe(true);
    expect(validateApiRequest('POST', '/api/v1/projects/prj_0123456789abcdef/exports', { module: 'workbook_xray' }).ok).toBe(true);
    expect(safeDefaultFileName('WorkForge-Workbook-X-Ray-Schema-Asa-20261207-1030.pdf', 'x.pdf')).toBe('WorkForge-Workbook-X-Ray-Schema-Asa-20261207-1030.pdf');
    expect(safeDefaultFileName('chart.png', 'x.pdf')).toBe('chart.png');
    expect(safeDefaultFileName('chart.svg', 'x.pdf')).toBe('chart.svg');
  });

  it('falls back to the extension of the content type, not always .pdf', () => {
    expect(extensionForMediaType('application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')).toBe('xlsx');
    expect(extensionForMediaType('text/csv; charset=utf-8')).toBe('csv');
    expect(extensionForMediaType('application/zip')).toBe('zip');
    expect(extensionForMediaType('Application/PDF')).toBe('pdf');
    expect(extensionForMediaType('image/svg+xml')).toBe('svg');
    expect(extensionForMediaType(null)).toBe('bin');
    expect(extensionForMediaType('application/x-unknown')).toBe('bin');
    const fallback = `EXP-20261207-abcd1234.${extensionForMediaType('application/zip')}`;
    expect(safeDefaultFileName('../bad name.zip', fallback)).toBe('EXP-20261207-abcd1234.zip');
  });
});

describe('validateSaveExportArgs / safeDefaultFileName', () => {
  it('accepts well-formed ids only', () => {
    expect(validateSaveExportArgs('prj_0123456789abcdef', 'REV-20261116-abcd1234').ok).toBe(true);
    expect(validateSaveExportArgs('prj_0123456789abcdef', 'VRS-20261116-abcd1234').ok).toBe(true);
    for (const [p, e] of [['../x', 'REV-20261116-abcd1234'], ['prj_0123456789abcdef', '../../etc'], ['prj_0123456789abcdef', 'REV-1/content'], [1, 2]]) {
      expect(validateSaveExportArgs(p, e).ok).toBe(false);
    }
  });
  it('sanitises the default file name', () => {
    expect(safeDefaultFileName('REV-1.zip', 'x.zip')).toBe('REV-1.zip');
    expect(safeDefaultFileName('..\\..\\REV-2.json', 'x.zip')).toBe('REV-2.json');
    expect(safeDefaultFileName('../../REV-3.md', 'x.zip')).toBe('REV-3.md');
    expect(safeDefaultFileName('evil.exe', 'x.zip')).toBe('x.zip');
    expect(safeDefaultFileName('a b<>.zip', 'x.zip')).toBe('x.zip');
    expect(safeDefaultFileName(null, 'x.zip')).toBe('x.zip');
    expect(safeDefaultFileName('.hidden', 'x.zip')).toBe('x.zip');
  });
});

describe('validateSaveReportArgs', () => {
  it('accepts a report id and a known format only', async () => {
    const { validateSaveReportArgs } = await import('../electron/ipc-validation');
    expect(validateSaveReportArgs('prj_0123456789abcdef', 'rpt_0123456789abcdef', 'pdf').ok).toBe(true);
    expect(validateSaveReportArgs('prj_0123456789abcdef', 'rpt_0123456789abcdef', 'exe').ok).toBe(false);
    expect(validateSaveReportArgs('prj_0123456789abcdef', '../x', 'pdf').ok).toBe(false);
    expect(validateSaveReportArgs('nope', 'rpt_0123456789abcdef', 'docx').ok).toBe(false);
  });
});
