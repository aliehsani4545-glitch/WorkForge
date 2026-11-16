import { GitCompare } from 'lucide-react';
import { useCallback, useRef, useState } from 'react';

import { useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { ProjectFile } from '@/api/types';
import { Button, EmptyState, ErrorState, Panel, Select } from '@/components/ui';
import { isKeyedJobActive, useKeyedJobs, type JobTitles } from '@/hooks/useKeyedJobs';

import { DiffView } from './DiffView';
import { AnalyzeProgress } from './WorkbookFileList';
import { diffFromJob, isAnalyzable } from './xrayModel';

const DIFF_KEY = 'diff';

const DIFF_TITLES: JobTitles = {
  lost: 'Lost track of the comparison job',
  failed: 'Comparison failed',
  startFailed: 'Could not start the comparison',
  cancelFailed: 'Cancel request failed',
};

const noop = () => undefined;

/** Pick two workbooks and compare their formulas (diff job). */
export function CompareWorkbooks({ projectId, files }: { projectId: string; files: readonly ProjectFile[] }) {
  const ready = useBackendStatus().state === 'ready';
  const workbooks = files.filter(isAnalyzable);
  const [left, setLeft] = useState(workbooks[0]?.id ?? '');
  const [right, setRight] = useState(workbooks[1]?.id ?? workbooks[0]?.id ?? '');
  const pair = useRef({ left, right });
  pair.current = { left, right };

  const startJob = useCallback(
    () => endpoints.diffWorkbooks(projectId, { left_file_id: pair.current.left, right_file_id: pair.current.right }),
    [projectId],
  );
  const jobs = useKeyedJobs(startJob, noop, DIFF_TITLES);
  const s = jobs.get(DIFF_KEY);
  const active = isKeyedJobActive(s);
  const diff = s?.job?.status === 'succeeded' ? diffFromJob(s.job) : null;
  const badShape = s?.job?.status === 'succeeded' && diff === null;

  if (workbooks.length < 2) {
    return (
      <Panel title="Compare workbooks">
        <EmptyState
          compact
          icon={GitCompare}
          title="Two workbooks needed"
          description="Attach at least two .xlsx or .xlsm files to this project (in File Explorer) to compare their formulas."
        />
      </Panel>
    );
  }

  const options = workbooks.map((f) => ({ value: f.id, label: f.name }));
  const same = left === right;
  const leftExists = workbooks.some((f) => f.id === left);
  const rightExists = workbooks.some((f) => f.id === right);

  return (
    <Panel title="Compare workbooks" subtitle="Formula-level differences between two workbooks">
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-start gap-3">
          <div className="w-64">
            <Select label="Left (older)" value={leftExists ? left : ''} onChange={setLeft} options={leftExists ? options : [{ value: '', label: 'Choose…' }, ...options]} />
          </div>
          <div className="w-64">
            <Select label="Right (newer)" value={rightExists ? right : ''} onChange={setRight} options={rightExists ? options : [{ value: '', label: 'Choose…' }, ...options]} />
          </div>
          <div className="pt-5">
            {active ? (
              <AnalyzeProgress name="comparison" state={s!} onCancel={() => void jobs.cancel(DIFF_KEY)} testId="diff-progress" />
            ) : (
              <Button
                variant="primary"
                icon={<GitCompare size={14} aria-hidden="true" />}
                onClick={() => void jobs.start(DIFF_KEY)}
                disabled={!ready || same || !leftExists || !rightExists}
              >
                Compare
              </Button>
            )}
          </div>
        </div>
        {same && <p className="text-xs text-fg-muted">Choose two different workbooks.</p>}
        {s?.error && !active && <ErrorState compact title={s.error.title} code={s.error.code} message={s.error.message} status={s.error.status} />}
        {s?.job?.status === 'cancelled' && !s.error && <p className="text-xs text-warning">Comparison cancelled.</p>}
        {badShape && (
          <ErrorState compact title="Unexpected comparison result" code="unexpected_result" message="The job succeeded but its result is not a workbook formula diff." />
        )}
        {diff && <DiffView diff={diff} />}
      </div>
    </Panel>
  );
}
