import { createContext, useCallback, useContext, useMemo, useRef, useState } from 'react';

import { endpoints } from '@/api/endpoints';
import type { Job, Project, ReviewExportRecord, ReviewExportRequest, ReviewImportDetail, VerificationResponseRequest, VerifyAllResult, VerifyRequest } from '@/api/types';
import { Tabs } from '@/components/ui';
import { useKeyedJobs, type JobTitles, type KeyedJobs } from '@/hooks/useKeyedJobs';
import { ExportBar } from '@/components/export/ExportButton';

import { CompareTab } from './CompareTab';
import { ExportTab } from './ExportTab';
import { FindingsTab } from './FindingsTab';
import { HistoryTab } from './HistoryTab';
import { ImportTab } from './ImportTab';
import { MarkdownReportsTab } from './MarkdownReportsTab';
import { exportRecordFromJob, verifyAllResultFromJob } from './reviewModel';
import { VerificationResponseTab } from './VerificationResponseTab';

export type ReviewTab = 'export' | 'import' | 'findings' | 'compare' | 'response' | 'history' | 'markdown';

const TABS: ReadonlyArray<{ value: ReviewTab; label: string }> = [
  { value: 'export', label: 'Export for review' },
  { value: 'import', label: 'Import review' },
  { value: 'findings', label: 'Findings & verification' },
  { value: 'compare', label: 'Compare reviews' },
  { value: 'response', label: 'Verification response' },
  { value: 'history', label: 'History' },
  { value: 'markdown', label: 'Reviewer reports' },
];

const titles = (what: string): JobTitles => ({
  lost: `Lost track of the ${what}`,
  failed: `${what[0]!.toUpperCase()}${what.slice(1)} failed`,
  startFailed: `Could not start the ${what}`,
  cancelFailed: 'Cancel request failed',
});
const EXPORT_TITLES = titles('export');
const VERIFY_TITLES = titles('verification');
const VERIFY_ALL_TITLES = titles('verification run');
const RESPONSE_TITLES = titles('verification response export');

export const EXPORT_KEY = 'export';

/**
 * Page-level state shared by the tabs. Jobs and last results live here because
 * Tabs renders only the active panel; switching tabs must not drop them.
 */
export interface ReviewCenterState {
  project: Project;
  /** Bumped whenever findings, exports or imports may have changed. */
  revision: number;
  bump: () => void;
  exportJobs: KeyedJobs;
  startExport: (body: ReviewExportRequest) => void;
  lastExport: ReviewExportRecord | null;
  clearLastExport: () => void;
  verifyJobs: KeyedJobs;
  startVerify: (findingKey: string, body: VerifyRequest) => void;
  verifyAllJobs: KeyedJobs;
  startVerifyAll: (importId: string) => void;
  verifyAllResults: Record<string, VerifyAllResult | null>;
  responseJobs: KeyedJobs;
  startResponse: (importId: string, body: VerificationResponseRequest) => void;
  lastResponse: ReviewExportRecord | null;
  lastImport: ReviewImportDetail | null;
  setLastImport: (imp: ReviewImportDetail | null) => void;
  selectedImportId: string;
  setSelectedImportId: (id: string) => void;
  goTo: (tab: ReviewTab) => void;
}

const Ctx = createContext<ReviewCenterState | null>(null);

export function useReviewCenter(): ReviewCenterState {
  const v = useContext(Ctx);
  if (!v) throw new Error('useReviewCenter outside ReviewCenterProjectView');
  return v;
}

/** Review Center for one project. Keyed by project id. */
export function ReviewCenterProjectView({ project }: { project: Project }) {
  const [tab, setTab] = useState<ReviewTab>('export');
  const [revision, setRevision] = useState(0);
  const bump = useCallback(() => setRevision((r) => r + 1), []);
  const pid = project.id;

  // Request bodies per job key, read when the keyed job starts.
  const exportBody = useRef<ReviewExportRequest | null>(null);
  const verifyBodies = useRef<Record<string, VerifyRequest>>({});
  const responseBodies = useRef<Record<string, VerificationResponseRequest>>({});

  const [lastExport, setLastExport] = useState<ReviewExportRecord | null>(null);
  const [lastResponse, setLastResponse] = useState<ReviewExportRecord | null>(null);
  const [verifyAllResults, setVerifyAllResults] = useState<Record<string, VerifyAllResult | null>>({});
  const [lastImport, setLastImport] = useState<ReviewImportDetail | null>(null);
  const [selectedImportId, setSelectedImportId] = useState('');

  const exportJobs = useKeyedJobs(
    useCallback(() => endpoints.startReviewExport(pid, exportBody.current!), [pid]),
    useCallback(
      (_k: string, job: Job) => {
        if (job.status === 'succeeded') setLastExport(exportRecordFromJob(job));
        bump();
      },
      [bump],
    ),
    EXPORT_TITLES,
  );
  const verifyJobs = useKeyedJobs(
    useCallback((key: string) => endpoints.verifyFinding(pid, key, verifyBodies.current[key] ?? {}), [pid]),
    useCallback(() => bump(), [bump]),
    VERIFY_TITLES,
  );
  const verifyAllJobs = useKeyedJobs(
    useCallback((importId: string) => endpoints.verifyAllFindings(pid, importId, true), [pid]),
    useCallback(
      (importId: string, job: Job) => {
        if (job.status === 'succeeded') setVerifyAllResults((m) => ({ ...m, [importId]: verifyAllResultFromJob(job) }));
        bump();
      },
      [bump],
    ),
    VERIFY_ALL_TITLES,
  );
  const responseJobs = useKeyedJobs(
    useCallback((importId: string) => endpoints.startVerificationResponse(pid, importId, responseBodies.current[importId]!), [pid]),
    useCallback(
      (_k: string, job: Job) => {
        if (job.status === 'succeeded') setLastResponse(exportRecordFromJob(job));
        bump();
      },
      [bump],
    ),
    RESPONSE_TITLES,
  );

  const { start: startExportJob } = exportJobs;
  const { start: startVerifyJob } = verifyJobs;
  const { start: startVerifyAllJob } = verifyAllJobs;
  const { start: startResponseJob } = responseJobs;

  const state: ReviewCenterState = {
    project,
    revision,
    bump,
    exportJobs,
    startExport: useCallback(
      (body: ReviewExportRequest) => {
        exportBody.current = body;
        setLastExport(null);
        void startExportJob(EXPORT_KEY);
      },
      [startExportJob],
    ),
    lastExport,
    clearLastExport: useCallback(() => setLastExport(null), []),
    verifyJobs,
    startVerify: useCallback(
      (key: string, body: VerifyRequest) => {
        verifyBodies.current[key] = body;
        void startVerifyJob(key);
      },
      [startVerifyJob],
    ),
    verifyAllJobs,
    startVerifyAll: useCallback(
      (importId: string) => {
        setVerifyAllResults((m) => ({ ...m, [importId]: null }));
        void startVerifyAllJob(importId);
      },
      [startVerifyAllJob],
    ),
    verifyAllResults,
    responseJobs,
    startResponse: useCallback(
      (importId: string, body: VerificationResponseRequest) => {
        responseBodies.current[importId] = body;
        setLastResponse(null);
        void startResponseJob(importId);
      },
      [startResponseJob],
    ),
    lastResponse,
    lastImport,
    setLastImport,
    selectedImportId,
    setSelectedImportId,
    goTo: setTab,
  };

  const items = useMemo(() => TABS, []);

  return (
    <Ctx.Provider value={state}>
      <div data-testid="review-center-project">
        <Tabs items={items} value={tab} onChange={setTab} label="Review Center sections">
          {tab === 'export' && <ExportTab />}
          {tab === 'import' && <ImportTab />}
          {tab === 'findings' && (
            <div className="flex flex-col gap-2">
              <ExportBar projectId={pid} module="review_center" source={{ kind: 'review_findings' }} />
              <FindingsTab />
            </div>
          )}
          {tab === 'compare' && <CompareTab />}
          {tab === 'response' && <VerificationResponseTab />}
          {tab === 'history' && <HistoryTab />}
          {tab === 'markdown' && <MarkdownReportsTab />}
        </Tabs>
      </div>
    </Ctx.Provider>
  );
}
