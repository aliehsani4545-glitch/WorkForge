import { Database, Play, RotateCw } from 'lucide-react';
import { useEffect } from 'react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { DataQualityRecord, DataQualityReport } from '@/api/types';
import { Button, EmptyState, ErrorState, KeyValueList, LoadingState, Panel, cn } from '@/components/ui';
import { formatElapsedMs } from '@/pages/file-explorer/inspectionModel';
import { formatDateTime } from '@/lib/format';
import { ExportButton } from '@/components/export/ExportButton';

import { QualityTabs } from './QualityTabs';
import { SEVERITIES, countBySeverity, fmtPct } from './qualityModel';

export interface QualityViewerProps {
  projectId: string;
  fileId: string;
  tableId: string;
  fileName: string;
  analyzing: boolean;
  analyzeDisabled: boolean;
  onAnalyze: () => void;
  /** The loaded record, or null when the table is confirmed not analysed. */
  onRecord: (record: DataQualityRecord | null) => void;
}

export function SummaryCards({ report }: { report: DataQualityReport }) {
  const sev = countBySeverity(report.findings);
  const cards = [
    { key: 'rows', label: 'Rows', value: report.row_count.toLocaleString(), flagged: false },
    { key: 'columns', label: 'Columns', value: report.column_count.toLocaleString(), flagged: false },
    {
      key: 'complete',
      label: 'Complete rows',
      value: report.complete_row_count.toLocaleString(),
      sub: report.row_count > 0 ? fmtPct(report.complete_row_count / report.row_count) : undefined,
      flagged: false,
    },
    { key: 'duplicates', label: 'Duplicate rows', value: report.duplicates.duplicate_row_count.toLocaleString(), flagged: report.duplicates.duplicate_row_count > 0 },
  ];
  return (
    <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-5" aria-label="Data quality summary">
      {cards.map((c) => (
        <li key={c.key} data-testid={`summary-${c.key}`} className={cn('rounded-lg border bg-surface px-3 py-2', c.flagged ? 'border-warning/60' : 'border-line')}>
          <p className="text-[11px] font-medium tracking-wide text-fg-subtle uppercase">{c.label}</p>
          <p className={cn('mt-0.5 text-xl font-semibold tabular', c.flagged ? 'text-warning' : 'text-fg')}>
            {c.value}
            {c.sub && <span className="ml-1.5 text-xs font-normal text-fg-muted">{c.sub}</span>}
          </p>
        </li>
      ))}
      <li data-testid="summary-findings" className="rounded-lg border border-line bg-surface px-3 py-2">
        <p className="text-[11px] font-medium tracking-wide text-fg-subtle uppercase">Findings by severity</p>
        <p className="mt-1 flex flex-wrap gap-x-2 gap-y-0.5 text-xs text-fg-muted tabular">
          {SEVERITIES.map((s) => (
            <span key={s}>
              {s} <strong className={cn('text-fg', (s === 'critical' || s === 'high') && sev[s] > 0 && 'text-danger')}>{sev[s]}</strong>
            </span>
          ))}
        </p>
      </li>
    </ul>
  );
}

export function QualityViewer({ projectId, fileId, tableId, fileName, analyzing, analyzeDisabled, onAnalyze, onRecord }: QualityViewerProps) {
  const state = useBackendApi(() => endpoints.getQuality(projectId, fileId, tableId), [projectId, fileId, tableId]);
  const notAnalyzed = state.error?.code === 'not_analyzed';
  const record = state.error ? undefined : state.data;

  useEffect(() => {
    if (record) onRecord(record);
    else if (notAnalyzed) onRecord(null);
  }, [record, notAnalyzed, onRecord]);

  if (notAnalyzed) {
    return (
      <Panel>
        <EmptyState
          icon={Database}
          title="Not analyzed yet"
          description={`Analyze table ${tableId} of ${fileName} to profile its columns and check missing values, duplicates, outliers, correlations and category variants.`}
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
    return <ErrorState title="Could not load the data quality analysis" code={state.error.code} message={state.error.message} status={state.errorStatus} onRetry={state.refetch} />;
  }
  if (!record) return <LoadingState label="Loading data quality analysis…" />;

  const r = record.report;
  return (
    <div className="flex flex-col gap-3" data-testid="quality-viewer">
      <Panel
        title={
          <span className="normal-case">
            {fileName} · {record.table_id}
          </span>
        }
        subtitle="Latest data quality analysis"
        actions={
          <div className="flex items-center gap-2">
            <ExportButton projectId={projectId} module="data_studio" source={{ kind: 'quality', file_id: fileId, table_id: record.table_id }} />
            <Button size="sm" variant="secondary" icon={<RotateCw size={13} aria-hidden="true" />} onClick={onAnalyze} loading={analyzing} disabled={analyzeDisabled}>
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
              label: 'Request',
              value: `duplicates by ${record.request.duplicate_key_columns.join(', ') || 'whole row'} · outliers ${record.request.outlier_method} ${record.request.outlier_threshold ?? '(default)'} · correlations ${record.request.correlation_methods.join('+') || 'none'} · missing ${record.request.missing_warn_fraction}/${record.request.missing_high_fraction}`,
              mono: true,
            },
            { label: 'Elapsed', value: formatElapsedMs(r.elapsed_ms) },
            { label: 'Engine version', value: r.engine_version, mono: true },
          ]}
        />
      </Panel>
      <SummaryCards report={r} />
      <Panel>
        <QualityTabs report={r} />
      </Panel>
    </div>
  );
}
