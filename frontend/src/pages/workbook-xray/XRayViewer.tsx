import { Play, RotateCw, ScanSearch } from 'lucide-react';
import { useEffect, useState } from 'react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { ExportView } from '@/api/exportTypes';
import type { ProjectFile, XRayRecord } from '@/api/types';
import { ExportButton } from '@/components/export/ExportButton';
import { Badge, Button, EmptyState, ErrorState, KeyValueList, LoadingState, Panel } from '@/components/ui';
import { DiagnosticsPanel } from '@/pages/file-explorer/DiagnosticsPanel';
import { formatElapsedMs } from '@/pages/file-explorer/inspectionModel';
import { formatDateTime } from '@/lib/format';

import { anomalyView, DEFAULT_ANOMALY_VIEW, type AnomalyViewState } from './anomalyModel';
import { OverviewCards } from './OverviewCards';
import { PatternCheckTool } from './PatternCheckTool';
import { SheetGraph } from './SheetGraph';
import { XRayBanners } from './XRayBanners';
import { XRayTabs } from './XRayTabs';

export interface XRayViewerProps {
  projectId: string;
  file: ProjectFile;
  analyzing: boolean;
  analyzeDisabled: boolean;
  onAnalyze: () => void;
  /**
   * Changes when an analysis of this file finishes: the record is fetched again in place. The viewer is not
   * remounted, so an open tab or dialog survives a job that is reported finished after its record was shown.
   */
  reloadToken?: number;
  /** Called with whether the file has an X-Ray record (true) or is confirmed not analysed (false). */
  onRecordKnown: (fileId: string, exists: boolean) => void;
}

function XRayHeader({ projectId, record, analyzing, analyzeDisabled, onAnalyze, getView }: {
  projectId: string; record: XRayRecord; analyzing: boolean; analyzeDisabled: boolean; onAnalyze: () => void; getView: () => ExportView | null;
}) {
  const x = record.xray;
  const g = x.dependency_graph;
  return (
    <Panel
      title={<span className="normal-case">{x.file_name}</span>}
      subtitle="Latest X-Ray analysis"
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <ExportButton projectId={projectId} module="workbook_xray" source={{ kind: 'xray', file_id: record.file_id }} getView={getView} />
          <Button
            size="sm"
            variant="secondary"
            icon={<RotateCw size={13} aria-hidden="true" />}
            onClick={onAnalyze}
            loading={analyzing}
            disabled={analyzeDisabled}
          >
            Re-analyze
          </Button>
        </div>
      }
    >
      <KeyValueList
        items={[
          { label: 'Analysed at', value: formatDateTime(record.created_at) },
          { label: 'SHA-256', value: <span className="break-all select-all">{record.sha256}</span>, mono: true },
          {
            label: 'Parameters',
            value: `min_neighbors ${record.parameters.min_neighbors} · max_formulas ${record.parameters.max_formulas.toLocaleString()}`
              + (x.analysis ? ` · mode ${x.analysis.mode}` : '')
              + (record.parameters.priority_ranges?.length ? ` · ${record.parameters.priority_ranges.length} priority range(s)` : ''),
            mono: true,
          },
          {
            label: 'Dependency graph',
            value: (
              <span className="inline-flex flex-wrap items-center gap-2">
                {g.node_count.toLocaleString()} nodes · {g.edge_count.toLocaleString()} edges · {g.formula_nodes.toLocaleString()} formula nodes ·{' '}
                {g.range_nodes.toLocaleString()} range nodes
                {g.complete ? <Badge tone="success">complete</Badge> : <Badge tone="warning">incomplete</Badge>}
              </span>
            ),
          },
          { label: 'Elapsed', value: formatElapsedMs(x.elapsed_ms) },
          { label: 'Engine version', value: x.engine_version, mono: true },
        ]}
      />
    </Panel>
  );
}

function DynamicCells({ cells }: { cells: readonly string[] }) {
  if (cells.length === 0) return null;
  const shown = cells.slice(0, 100);
  return (
    <Panel title="Dynamic-reference cells" subtitle="INDIRECT / OFFSET targets cannot be resolved statically">
      <ul className="flex flex-wrap gap-1.5" data-testid="dynamic-cells">
        {shown.map((c) => (
          <li key={c}>
            <code className="rounded border border-line bg-surface-2 px-1.5 py-0.5 font-mono text-[11px] text-fg">{c}</code>
          </li>
        ))}
      </ul>
      {cells.length > shown.length && <p className="mt-2 text-xs text-fg-muted">and {(cells.length - shown.length).toLocaleString()} more</p>}
    </Panel>
  );
}

export function XRayViewer({ projectId, file, reloadToken = 0, analyzing, analyzeDisabled, onAnalyze, onRecordKnown }: XRayViewerProps) {
  const state = useBackendApi(() => endpoints.getXRay(projectId, file.id), [projectId, file.id, reloadToken]);
  const notAnalyzed = state.error?.code === 'not_analyzed';
  const [view, setView] = useState<AnomalyViewState>(DEFAULT_ANOMALY_VIEW);
  const getView = () => anomalyView(view);
  const xrayId = state.data?.xray_id;
  useEffect(() => setView(DEFAULT_ANOMALY_VIEW), [xrayId]);
  const hasRecord = state.data !== undefined && !state.error;

  useEffect(() => {
    if (hasRecord) onRecordKnown(file.id, true);
    else if (notAnalyzed) onRecordKnown(file.id, false);
  }, [hasRecord, notAnalyzed, file.id, onRecordKnown]);

  if (notAnalyzed) {
    return (
      <Panel>
        <EmptyState
          icon={ScanSearch}
          title="Not analyzed yet"
          description={`Analyze ${file.name} to see its sheet structure, formula patterns, cycles, broken references and named ranges.`}
          action={
            <Button size="sm" variant="primary" icon={<Play size={14} aria-hidden="true" />} onClick={onAnalyze} loading={analyzing} disabled={analyzeDisabled}>
              Analyze
            </Button>
          }
        />
      </Panel>
    );
  }
  if (state.error) {
    return <ErrorState title="Could not load the X-Ray analysis" code={state.error.code} message={state.error.message} status={state.errorStatus} onRetry={state.refetch} />;
  }
  if (!state.data) return <LoadingState label="Loading X-Ray analysis…" />;

  const record = state.data;
  const x = record.xray;
  return (
    <div className="flex flex-col gap-3" data-testid="xray-viewer">
      <XRayHeader projectId={projectId} record={record} getView={getView} analyzing={analyzing} analyzeDisabled={analyzeDisabled} onAnalyze={onAnalyze} />
      <XRayBanners xray={x} />
      <OverviewCards xray={x} />
      <SheetGraph xray={x} />
      <div className="grid gap-3 xl:grid-cols-2">
        <DiagnosticsPanel diagnostics={x.diagnostics} emptyDescription="The analysis reported no errors, warnings or notes." />
        <DynamicCells cells={x.dynamic_reference_cells} />
      </div>
      <PatternCheckTool key={record.xray_id} projectId={projectId} fileId={file.id} sheets={x.sheets} />
      <XRayTabs key={`tabs:${record.xray_id}`} record={record} projectId={projectId} anomalyView={view} onAnomalyViewChange={setView} />
    </div>
  );
}
