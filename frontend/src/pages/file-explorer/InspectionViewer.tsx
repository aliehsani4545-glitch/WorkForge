import { FileSearch, Play } from 'lucide-react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { InspectionRecord, ProjectFile } from '@/api/types';
import { Badge, Button, EmptyState, ErrorState, KeyValueList, LoadingState, Panel } from '@/components/ui';
import { formatBytes, formatDateTime } from '@/lib/format';

import { DiagnosticsPanel } from './DiagnosticsPanel';
import { HonestyBanners } from './HonestyBanners';
import { SchedulingLinks } from './SchedulingLinks';
import { describeDelimiter, formatElapsedMs } from './inspectionModel';
import { TablesPanel } from './TablesPanel';
import { DocumentPanel } from './DocumentPanel';
import { WorkbookPanel } from './WorkbookPanel';

export interface InspectionViewerProps {
  projectId: string;
  file: ProjectFile;
  inspecting: boolean;
  onInspect: () => void;
}

function InspectionHeader({ record }: { record: InspectionRecord }) {
  const ins = record.inspection;
  return (
    <Panel
      title={<span className="normal-case">{ins.file_name}</span>}
      subtitle="Latest inspection"
      actions={record.changed_since_previous === true ? <Badge tone="warning">changed since previous inspection</Badge> : undefined}
    >
      <KeyValueList
        items={[
          { label: 'Format', value: <span className="uppercase">{ins.format}</span> },
          { label: 'Size', value: `${formatBytes(ins.size_bytes)} (${ins.size_bytes.toLocaleString()} bytes)` },
          { label: 'SHA-256', value: <span className="break-all select-all">{ins.sha256}</span>, mono: true },
          ...(ins.encoding ? [{ label: 'Encoding', value: ins.encoding, mono: true }] : []),
          ...(ins.delimiter !== null && ins.delimiter !== undefined ? [{ label: 'Delimiter', value: describeDelimiter(ins.delimiter), mono: true }] : []),
          { label: 'Elapsed', value: formatElapsedMs(ins.elapsed_ms) },
          { label: 'Engine version', value: ins.engine_version, mono: true },
          { label: 'Inspected at', value: formatDateTime(record.created_at) },
        ]}
      />
    </Panel>
  );
}

export function InspectionViewer({ projectId, file, inspecting, onInspect }: InspectionViewerProps) {
  const state = useBackendApi(() => endpoints.getInspection(projectId, file.id), [projectId, file.id]);

  if (state.error?.code === 'not_inspected') {
    return (
      <Panel>
        <EmptyState
          icon={FileSearch}
          title="Not inspected yet"
          description={`Inspect ${file.name} to see its tables, column profiles, workbook structure and diagnostics.`}
          action={
            <Button size="sm" variant="primary" icon={<Play size={14} aria-hidden="true" />} onClick={onInspect} loading={inspecting}>
              Inspect
            </Button>
          }
        />
      </Panel>
    );
  }
  if (state.error) {
    return (
      <ErrorState title="Could not load the inspection" code={state.error.code} message={state.error.message} status={state.errorStatus} onRetry={state.refetch} />
    );
  }
  if (!state.data) return <LoadingState label="Loading inspection…" />;

  const record = state.data;
  const ins = record.inspection;
  return (
    <div className="flex flex-col gap-3" data-testid="inspection-viewer">
      <InspectionHeader record={record} />
      <HonestyBanners inspection={ins} />
      {ins.document ? <DocumentPanel document={ins.document} /> : <TablesPanel key={record.inspection_id} tables={ins.tables} />}
      {ins.workbook && <WorkbookPanel workbook={ins.workbook} />}
      {ins.workbook && <SchedulingLinks projectId={projectId} fileId={file.id} inspectionId={record.inspection_id} />}
      <DiagnosticsPanel diagnostics={ins.diagnostics} />
    </div>
  );
}
