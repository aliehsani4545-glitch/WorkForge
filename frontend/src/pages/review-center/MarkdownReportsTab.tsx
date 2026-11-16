import { FileText } from 'lucide-react';
import { useState } from 'react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { QueryView } from '@/components/QueryView';
import { EmptyState, ErrorState, LoadingState, Panel, Select } from '@/components/ui';

import { useReviewCenter } from './ReviewCenterProjectView';
import { TextBlock } from './shared';

function ReportText({ importId }: { importId: string }) {
  const { project } = useReviewCenter();
  const detail = useBackendApi(() => endpoints.getReviewImport(project.id, importId), [project.id, importId]);
  if (detail.error) return <ErrorState compact title="Could not load the report" code={detail.error.code} message={detail.error.message} status={detail.errorStatus} onRetry={detail.refetch} />;
  if (!detail.data || detail.data.import_id !== importId) return <LoadingState label="Loading report…" />;
  const text = detail.data.markdown_text;
  if (!text) return <EmptyState compact icon={FileText} title="No report text" description="This import has no Markdown report." />;
  return <TextBlock label="Unstructured supporting material - not verified" text={text} testId="markdown-report" className="max-h-[640px]" />;
}

export function MarkdownReportsTab() {
  const { project, revision } = useReviewCenter();
  const imports = useBackendApi(() => endpoints.listReviewImports(project.id), [project.id, revision]);
  const [chosen, setChosen] = useState('');
  return (
    <Panel title="Reviewer reports" subtitle="Markdown reports are shown as plain text. WorkForge does not verify or render them.">
      <QueryView state={imports} resource="imports" compact>
        {(all) => {
          const list = all.filter((i) => i.has_markdown_report);
          if (list.length === 0) return <EmptyState compact icon={FileText} title="No reviewer reports" description="Imported reviews with a Markdown report appear here." />;
          const current = list.some((i) => i.import_id === chosen) ? chosen : list[0]!.import_id;
          return (
            <div className="flex flex-col gap-3">
              <div className="w-96 max-w-full">
                <Select label="Report" value={current} onChange={setChosen} options={list.map((i) => ({ value: i.import_id, label: `${i.review_id} · ${i.reviewer_provider} · round ${i.round}` }))} />
              </div>
              <ReportText key={current} importId={current} />
            </div>
          );
        }}
      </QueryView>
    </Panel>
  );
}
