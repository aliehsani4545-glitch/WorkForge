import { useState } from 'react';

import type { XRayRecord } from '@/api/types';
import { Badge, Panel, Tabs } from '@/components/ui';

import { BrokenReferencesTable } from './BrokenReferencesTable';
import { CyclesList } from './CyclesList';
import { FormulaGroupsTable } from './FormulaGroupsTable';
import { FormulasTable } from './FormulasTable';
import { FunctionUsageChart } from './FunctionUsageChart';
import { InconsistenciesTable } from './InconsistenciesTable';
import { NamedRangesTable } from './NamedRangesTable';

type TabId = 'inconsistencies' | 'groups' | 'formulas' | 'cycles' | 'broken' | 'names' | 'functions';

function Count({ n, tone = 'neutral' }: { n: number; tone?: 'neutral' | 'warning' | 'danger' }) {
  return <Badge tone={n > 0 ? tone : 'neutral'}>{n.toLocaleString()}</Badge>;
}

export function XRayTabs({ record }: { record: XRayRecord }) {
  const x = record.xray;
  const [tab, setTab] = useState<TabId>('inconsistencies');
  const invalidNames = x.named_ranges.filter((n) => !n.valid).length;
  const items = [
    { value: 'inconsistencies' as const, label: <span className="inline-flex items-center gap-1.5">Inconsistencies <Count n={x.inconsistencies.length} tone="warning" /></span> },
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
