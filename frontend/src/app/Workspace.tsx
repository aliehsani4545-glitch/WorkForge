import type { ComponentType } from 'react';

import { ComparisonStudioPage } from '@/pages/comparison-studio/ComparisonStudioPage';
import { DashboardPage } from '@/pages/dashboard/DashboardPage';
import { DataStudioPage } from '@/pages/data-studio/DataStudioPage';
import { FileExplorerPage } from '@/pages/file-explorer/FileExplorerPage';
import { GraphStudioPage } from '@/pages/graph-studio/GraphStudioPage';
import { ModelStudioPage } from '@/pages/model-studio/ModelStudioPage';
import { OptimizationLabPage } from '@/pages/optimization-lab/OptimizationLabPage';
import { PlannedPage } from '@/pages/planned/PlannedPage';
import { ProjectsPage } from '@/pages/projects/ProjectsPage';
import { ReviewCenterPage } from '@/pages/review-center/ReviewCenterPage';
import { RuleBuilderPage } from '@/pages/rule-builder/RuleBuilderPage';
import { SchedulingLabPage } from '@/pages/scheduling-lab/SchedulingLabPage';
import { SettingsPage } from '@/pages/settings/SettingsPage';
import { ReportStudioPage } from '@/pages/report-studio/ReportStudioPage';
import { StatisticsLabPage } from '@/pages/statistics-lab/StatisticsLabPage';
import { SimulationLabPage } from '@/pages/simulation-lab/SimulationLabPage';
import { WorkbookXRayPage } from '@/pages/workbook-xray/WorkbookXRayPage';

import { getSection, type SectionId } from './sections';

/** Pages with a working UI. Every other section renders the Planned page. */
export const IMPLEMENTED_PAGES: Partial<Record<SectionId, ComponentType>> = {
  dashboard: DashboardPage,
  projects: ProjectsPage,
  'file-explorer': FileExplorerPage,
  'data-studio': DataStudioPage,
  'workbook-xray': WorkbookXRayPage,
  'rule-builder': RuleBuilderPage,
  'review-center': ReviewCenterPage,
  'scheduling-lab': SchedulingLabPage,
  'graph-studio': GraphStudioPage,
  'statistics-lab': StatisticsLabPage,
  'simulation-lab': SimulationLabPage,
  'optimization-lab': OptimizationLabPage,
  'report-studio': ReportStudioPage,
  'comparison-studio': ComparisonStudioPage,
  'model-studio': ModelStudioPage,
  settings: SettingsPage,
};

export function Workspace({ section }: { section: SectionId }) {
  const def = getSection(section);
  const Page = def.implemented ? IMPLEMENTED_PAGES[section] : undefined;
  return (
    <main className="min-h-0 flex-1 overflow-auto bg-bg" aria-label={def.label}>
      {Page ? <Page /> : <PlannedPage section={def} />}
    </main>
  );
}
