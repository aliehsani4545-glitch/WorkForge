import { cleanup, render, screen } from '@testing-library/react';
import { Workflow } from 'lucide-react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import { installMockBridge, ok } from '@/test/mockBridge';

import { EnginesProvider } from './engines';
import { NavigationProvider } from './navigation';
import { PlannedPage } from '@/pages/planned/PlannedPage';

import { SECTIONS, type SectionDef, type SectionId } from './sections';
import { ThemeProvider } from './ThemeProvider';
import { IMPLEMENTED_PAGES, Workspace } from './Workspace';

const EXPECTED = [
  'Dashboard',
  'Projects',
  'File Explorer',
  'Data Studio',
  'Workbook X-Ray',
  'Rule Builder',
  'Statistics Lab',
  'Simulation Lab',
  'Optimization Lab',
  'Graph Studio',
  'Scheduling Lab',
  'Comparison Studio',
  'Report Studio',
  'Model Studio',
  'Review Center',
  'Settings',
];

describe('section registry', () => {
  it('has exactly the 16 sections in order', () => {
    expect(SECTIONS.map((s) => s.label)).toEqual(EXPECTED);
    expect(new Set(SECTIONS.map((s) => s.id)).size).toBe(16);
  });

  it('marks only Dashboard, Projects, File Explorer, Data Studio, Workbook X-Ray, Rule Builder, Statistics Lab, Simulation Lab, Optimization Lab, Graph Studio, Scheduling Lab, Comparison Studio, Report Studio, Model Studio, Review Center and Settings as implemented, each with a page', () => {
    const implemented = SECTIONS.filter((s) => s.implemented).map((s) => s.id);
    expect(implemented).toEqual(['dashboard', 'projects', 'file-explorer', 'data-studio', 'workbook-xray', 'rule-builder', 'statistics-lab', 'simulation-lab', 'optimization-lab', 'graph-studio', 'scheduling-lab', 'comparison-studio', 'report-studio', 'model-studio', 'review-center', 'settings']);
    for (const id of implemented) expect(IMPLEMENTED_PAGES[id]).toBeDefined();
  });

  it('gives every planned section a phase beyond 1 and at least one engine', () => {
    for (const s of SECTIONS.filter((x) => !x.implemented)) {
      expect(s.phase).toBeGreaterThan(1);
      expect(s.engines.length).toBeGreaterThan(0);
    }
  });
});

function renderSection(id: SectionId) {
  return render(
    <BackendStatusProvider>
      <ThemeProvider>
        <EnginesProvider>
          <NavigationProvider initial={id}>
            <Workspace section={id} />
          </NavigationProvider>
        </EnginesProvider>
      </ThemeProvider>
    </BackendStatusProvider>,
  );
}

function engineBridge(engines: readonly string[], phase: number) {
  installMockBridge((method, path) => {
    if (method === 'GET' && path === '/api/v1/engines') {
      return ok(
        engines.map((id, i) => ({
          id,
          number: i + 1,
          name: `Engine ${id}`,
          description: 'desc',
          status: 'planned',
          phase,
          capabilities: [],
        })),
      );
    }
    return { ok: false, status: 404, error: { code: 'not_found', message: 'nope' } };
  });
}

async function expectHonestPlannedPage(section: SectionDef) {
  expect(screen.getByTestId('planned-page')).toBeTruthy();
  expect(screen.getByText(`Planned — Phase ${section.phase}`)).toBeTruthy();
  expect(screen.getByText(/This module is not yet available/)).toBeTruthy();
  // Live engine status from /engines is rendered.
  expect(await screen.findByText(`Engine ${section.engines[0]}`, { exact: false })).toBeTruthy();
  // No interactive feature controls on a planned page.
  expect(screen.queryAllByRole('button')).toHaveLength(0);
  expect(screen.queryAllByRole('textbox')).toHaveLength(0);
}

describe('planned sections', () => {
  // A synthetic section, so the Planned page stays covered once every real section is implemented.
  const synthetic: SectionDef = {
    id: 'model-studio',
    label: 'Synthetic Module',
    icon: Workflow,
    engines: ['synthetic_engine'],
    phase: 42,
    implemented: false,
    summary: 'A module that does not exist.',
    planned: ['Something planned'],
  };

  it('the Planned page is honest: phase, engine status, no feature controls', async () => {
    engineBridge(synthetic.engines, synthetic.phase);
    render(
      <BackendStatusProvider>
        <ThemeProvider>
          <EnginesProvider>
            <NavigationProvider initial="dashboard">
              <PlannedPage section={synthetic} />
            </NavigationProvider>
          </EnginesProvider>
        </ThemeProvider>
      </BackendStatusProvider>,
    );
    await expectHonestPlannedPage(synthetic);
    expect(screen.getByText('Something planned')).toBeTruthy();
  });

  it('every section that is still planned renders the Planned page, not a feature UI', async () => {
    for (const section of SECTIONS.filter((s) => !s.implemented)) {
      engineBridge(section.engines, section.phase);
      renderSection(section.id);
      await expectHonestPlannedPage(section);
      cleanup();
    }
  });

  it('does not render the Planned page for implemented sections', () => {
    installMockBridge();
    renderSection('settings');
    expect(screen.queryByTestId('planned-page')).toBeNull();
  });
});
