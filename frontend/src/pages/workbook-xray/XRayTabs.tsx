import { useState } from 'react';

import type { XRayRecord } from '@/api/types';
import { Badge, Panel, Tabs } from '@/components/ui';

import { AnomaliesPanel } from './AnomaliesPanel';
import type { AnomalyViewState } from './anomalyModel';
import { BrokenReferencesTable } from './BrokenReferencesTable';
import { AnalysisInfoPanel, ArchitecturePanel, GraphCoveragePanel, ValueStatesPanel } from './CoveragePanels';
import { CyclesList } from './CyclesList';
import { DependencyExplorer } from './DependencyExplorer';
import { FocusPanel } from './FocusPanel';
import { FormulaGroupsTable } from './FormulaGroupsTable';
import { FormulasTable } from './FormulasTable';
import { FunctionUsageChart } from './FunctionUsageChart';
import { InconsistenciesTable } from './InconsistenciesTable';
import { NamedRangesTable } from './NamedRangesTable';

type TabId = 'inconsistencies' | 'anomalies' | 'explorer' | 'focus' | 'coverage' | 'architecture' | 'groups' | 'formulas' | 'cycles' | 'broken' | 'names' | 'functions';

function Count({ n, tone = 'neutral' }: { n: number; tone?: 'neutral' | 'warning' | 'danger' }) {
  return <Badge tone={n > 0 ? tone : 'neutral'}>{n.toLocaleString()}</Badge>;
}

export interface XRayTabsProps {
  record: XRayRecord;
  projectId: string;
  anomalyView: AnomalyViewState;
  onAnomalyViewChange: (v: AnomalyViewState) => void;
}

export function XRayTabs({ record, projectId, anomalyView, onAnomalyViewChange }: XRayTabsProps) {
  const x = record.xray;
  const [tab, setTab] = useState<TabId>('inconsistencies');
  const invalidNames = x.named_ranges.filter((n) => !n.valid).length;
  const items = [
    { value: 'inconsistencies' as const, label: <span className="inline-flex items-center gap-1.5">Inconsistencies <Count n={x.inconsistencies.length} tone="warning" /></span> },
    { value: 'anomalies' as const, label: <span className="inline-flex items-center gap-1.5">Anomalies <Count n={x.inconsistencies.length + (x.run_breaks?.length ?? 0)} tone="warning" /></span> },
    { value: 'explorer' as const, label: 'Dependency explorer' },
    { value: 'focus' as const, label: 'Focused analysis' },
    { value: 'coverage' as const, label: 'Coverage and values' },
    { value: 'architecture' as const, label: 'Architecture' },
    { value: 'groups' as const, label: <span className="inline-flex items-center gap-1.5">Formula groups <Count n={x.groups.length} /></span> },
    { value: 'formulas' as const, label: <span className="inline-flex items-center gap-1.5">Formulas <Count n={x.formula_count} /></span> },
    { value: 'cycles' as const, label: <span className="inline-flex items-center gap-1.5">Cycles <Count n={x.cycles.length} tone="danger" /></span> },
    { value: 'broken' as const, label: <span className="inline-flex items-center gap-1.5">Broken references <Count n={x.broken_references.length} tone="danger" /></span> },
    { value: 'names' as const, label: <span className="inline-flex items-center gap-1.5">Named ranges <Count n={invalidNames} tone="danger" /></span> },
    { value: 'functions' as const, label: 'Function usage' },
  ];
  return (
    <Panel>
      <div className="overflow-x-auto">
        <Tabs items={items} value={tab} onChange={setTab} label="X-Ray findings">
          {tab === 'inconsistencies' && <InconsistenciesTable items={x.inconsistencies} minNeighbors={record.parameters.min_neighbors} />}
          {tab === 'anomalies' && (
            <AnomaliesPanel projectId={projectId} fileId={record.file_id} xray={x} minNeighbors={record.parameters.min_neighbors}
              view={anomalyView} onViewChange={onAnomalyViewChange} />
          )}
          {tab === 'explorer' && <DependencyExplorer projectId={projectId} fileId={record.file_id} />}
          {tab === 'focus' && <FocusPanel projectId={projectId} fileId={record.file_id} xray={x} />}
          {tab === 'coverage' && (
            <div className="flex flex-col gap-4">
              <AnalysisInfoPanel xray={x} />
              <GraphCoveragePanel xray={x} />
              <ValueStatesPanel xray={x} />
            </div>
          )}
          {tab === 'architecture' && <ArchitecturePanel xray={x} />}
          {tab === 'groups' && <FormulaGroupsTable groups={x.groups} />}
          {tab === 'formulas' && <FormulasTable formulas={x.formulas} sheets={x.sheets} totalCount={x.formula_count} truncated={x.formulas_truncated} />}
          {tab === 'cycles' && <CyclesList cycles={x.cycles} truncated={x.cycles_truncated} />}
          {tab === 'broken' && <BrokenReferencesTable items={x.broken_references} />}
          {tab === 'names' && <NamedRangesTable items={x.named_ranges} />}
          {tab === 'functions' && <FunctionUsageChart usage={x.function_usage} formulaCount={x.formula_count} />}
        </Tabs>
      </div>
    </Panel>
  );
}
