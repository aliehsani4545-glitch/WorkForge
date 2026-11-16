import { FileText, SearchCheck, type LucideIcon } from 'lucide-react';

import { EmptyState, Panel } from '@/components/ui';

import { EnginesPanel } from './EnginesPanel';
import { RecentJobsPanel } from './RecentJobsPanel';
import { RecentProjectsPanel } from './RecentProjectsPanel';
import { ReviewActivityPanel } from './ReviewActivityPanel';
import { SystemPanel } from './SystemPanel';

/** Panels whose data sources do not exist yet. They state so instead of showing content. */
const FUTURE_PANELS: ReadonlyArray<{ title: string; phase: number; icon: LucideIcon; text: string }> = [
  { title: 'Recent findings', phase: 4, icon: SearchCheck, text: 'Data quality findings are produced by Data Intelligence.' },
  { title: 'Reports', phase: 11, icon: FileText, text: 'Generated reports arrive with Report Studio.' },
];

export function DashboardPage() {
  return (
    <div className="grid grid-cols-1 gap-3 p-4 xl:grid-cols-3">
      <div className="xl:col-span-1">
        <SystemPanel />
      </div>
      <div className="xl:col-span-2">
        <RecentProjectsPanel />
      </div>
      <div className="xl:col-span-3">
        <EnginesPanel />
      </div>
      <div className="xl:col-span-3">
        <RecentJobsPanel />
      </div>
      <ReviewActivityPanel />
      {FUTURE_PANELS.map((p) => (
        <Panel key={p.title} title={p.title}>
          <EmptyState compact icon={p.icon} title={`Available from Phase ${p.phase}`} description={`${p.text} Not part of the current build.`} />
        </Panel>
      ))}
    </div>
  );
}
