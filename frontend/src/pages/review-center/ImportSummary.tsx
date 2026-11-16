import type { RejectedFinding, ReviewImport, ReviewImportDetail } from '@/api/types';
import { Badge, Button, KeyValueList, Panel, Table, type Column } from '@/components/ui';
import { formatDateTime } from '@/lib/format';

import { useReviewCenter } from './ReviewCenterProjectView';
import { SectionHeading, StringList } from './shared';

const REJECTED_COLUMNS: ReadonlyArray<Column<RejectedFinding>> = [
  { key: 'index', header: 'Index', render: (r) => r.index, align: 'right' },
  { key: 'finding_id', header: 'Finding id', render: (r) => <span className="font-mono text-xs">{r.finding_id ?? '—'}</span> },
  { key: 'errors', header: 'Errors', render: (r) => <StringList items={r.errors} /> },
];

export function ImportSummary({ imp }: { imp: ReviewImport | ReviewImportDetail }) {
  const ignored = 'ignored_members' in imp ? imp.ignored_members : [];
  const ctx = useReviewCenter();
  return (
    <Panel
      title="Import summary"
      subtitle={imp.raw_file_name}
      data-testid="import-summary"
      actions={
        <Button
          size="sm"
          variant="primary"
          onClick={() => {
            ctx.setSelectedImportId(imp.import_id);
            ctx.goTo('findings');
          }}
        >
          Review findings
        </Button>
      }
    >
      <div className="flex flex-col gap-3">
        <KeyValueList
          items={[
            { label: 'Reviewer / provider', value: imp.reviewer_provider },
            { label: 'Review id', value: imp.review_id, mono: true },
            { label: 'Linked to an export of this project', value: imp.linked_export ? ('linked_export_id' in imp && imp.linked_export_id ? `Yes (${imp.linked_export_id})` : 'Yes') : 'No' },
            ...('kind' in imp ? [{ label: 'Document kind', value: imp.kind === 'markdown_only' ? 'Markdown report only' : 'Structured WRP review' }] : []),
            { label: 'Round', value: String(imp.round) },
            { label: 'Findings imported', value: String(imp.finding_count) },
            { label: 'Rejected findings', value: String(imp.rejected_findings.length) },
            { label: 'Protocol version', value: imp.protocol_version },
            { label: 'Imported', value: formatDateTime(imp.imported_at) },
            { label: 'Raw file SHA-256', value: imp.raw_sha256, mono: true },
            { label: 'Import id', value: imp.import_id, mono: true },
          ]}
        />
        {imp.project_mismatch_accepted && <Badge tone="warning">Imported although the document names another project</Badge>}
        {imp.has_markdown_report && <p className="text-xs text-fg-muted">This review includes a Markdown report (see “Reviewer reports”). It is unstructured and not verified.</p>}
        <div className="flex flex-col gap-1">
          <SectionHeading>Rejected findings</SectionHeading>
          {imp.rejected_findings.length === 0 ? (
            <p className="text-xs text-fg-subtle">None - every finding passed schema validation.</p>
          ) : (
            <div data-testid="rejected-findings">
              <Table caption="Rejected findings" columns={REJECTED_COLUMNS} rows={imp.rejected_findings} rowKey={(r) => String(r.index)} />
            </div>
          )}
        </div>
        <div className="flex flex-col gap-1">
          <SectionHeading>Warnings</SectionHeading>
          <StringList items={imp.warnings} />
        </div>
        <div className="flex flex-col gap-1">
          <SectionHeading>Ignored archive members</SectionHeading>
          <StringList items={ignored.map((m) => `${m.member} - ${m.reason}`)} />
        </div>
      </div>
    </Panel>
  );
}
