import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { GraphAnalysisPayload, GraphBuildInfo, GraphView, NodeDetail } from '@/api/graphTypes';
import type { AnalysisResult, AnalysisResultSummary, AnalysisResultWithPayload } from '@/api/resultsTypes';
import type { Job } from '@/api/types';
import { NavigationProvider } from '@/app/navigation';
import { PROJECT, projectFile } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';

import { GraphCanvas } from './GraphCanvas';
import { GraphStudioPage } from './GraphStudioPage';
import { GraphWorkspace } from './GraphWorkspace';
import { edgeKey } from './graphModel';

const BASE = `/api/v1/projects/${PROJECT.id}`;
const CSV = projectFile({ id: 'pfl_0000000000000001', name: 'edges.csv', extension: '.csv' });
const BOOK = projectFile({ id: 'pfl_0000000000000002', name: 'deps.xlsx', extension: '.xlsx' });
const BUILD_ID = 'RES-20261201-aaaaaaaaaaaa';
const PATH_ID = 'RES-20261201-bbbbbbbbbbbb';

function job(over: Partial<Job> = {}): Job {
  return {
    id: 'job_g', kind: 'graph.build', project_id: PROJECT.id, status: 'queued', progress: null, message: null,
    created_at: '2026-12-01T10:00:00Z', started_at: null, finished_at: null, cancel_requested: false, result: null, error: null,
    ...over,
  };
}

function envelope(over: Partial<AnalysisResult> = {}): AnalysisResult {
  return {
    id: BUILD_ID, project_id: PROJECT.id, created_at: '2026-12-01T10:00:00Z', module: 'graph_intelligence', kind: 'graph_build',
    title: 'edges.csv — from → to', status: 'completed', summary: '4 nodes, 3 edges',
    provenance: { inputs: [], parameters: {}, engine: 'graph_intelligence', engine_version: '1.0', deterministic: true, input_fingerprint: 'f'.repeat(64) },
    metrics: [{ key: 'graph.node_count', label: 'Nodes', value: 4, basis: 'measured', direction: 'neutral' },
      { key: 'graph.density', label: 'Density', value: null, basis: 'calculated', direction: 'neutral' }],
    findings: [{ id: 'graph.build.cycle.0001', finding_class: 'calculation', severity: 'medium', statement: '3 nodes form a cycle: A, B, C.', evidence: [] }],
    ...over,
  };
}

const INFO: GraphBuildInfo = {
  result: envelope(),
  source_kind: 'table', directed: true, edge_semantics: 'u -> v: a row with from = u and to = v', weight_meaning: 'none',
  complete: true, limitations: [], stats: {}, node_count: 4, edge_count: 3,
};

const VIEW: GraphView = {
  directed: true, edge_semantics: 'u -> v', layout: 'spring', total_nodes: 4, total_edges: 3, matched_nodes: 4, shown_nodes: 3,
  omitted_nodes: 1, omitted_edges: 0, omitted_by_kind: { entity: 1 }, selection_rule: 'highest degree', filters_applied: [],
  kinds: { entity: 4 }, component_sizes: [4],
  nodes: [
    { id: 'A', label: 'Alpha', kind: 'entity', x: 0, y: 0, degree: 2, in_degree: 0, out_degree: 2, score: 0.6 },
    { id: 'B', label: 'Beta', kind: 'entity', x: 0.5, y: 1, degree: 2, in_degree: 1, out_degree: 1, score: 0.6 },
    { id: 'C', label: 'Gamma', kind: 'entity', x: 1, y: 0.5, degree: 2, in_degree: 2, out_degree: 0, score: 0.6 },
  ],
  edges: [
    { source: 'A', target: 'B', kind: 'uses', weight: null, count: 1 },
    { source: 'B', target: 'C', kind: 'uses', weight: null, count: 1 },
  ],
};

const DETAIL: NodeDetail = {
  node: { id: 'B', label: 'Beta', kind: 'entity', attrs: {}, evidence: [{ kind: 'row', ref: 'data:0', detail: 'edges.csv, table data, data row 0' }], evidence_total: 1 },
  in_degree: 1, out_degree: 1,
  predecessors: [{ node: { id: 'A', label: 'Alpha', kind: 'entity' }, edge: { source: 'A', target: 'B', kind: 'uses', weight: null, count: 1, attrs: {}, evidence: [], evidence_total: 0 } }],
  successors: [], predecessors_truncated: false, successors_truncated: false,
};

const PATH: AnalysisResultWithPayload<GraphAnalysisPayload> = {
  result: envelope({ id: PATH_ID, kind: 'graph_paths', title: 'Shortest path: Alpha -> Gamma', findings: [],
    metrics: [{ key: 'graph.path_hops', label: 'Path length (hops)', value: 2, basis: 'calculated', direction: 'lower_is_better' }] }),
  payload: {
    analysis: 'paths', graph_result_id: BUILD_ID, graph_title: 'edges',
    result: {
      source: { id: 'A', label: 'Alpha', kind: 'entity' }, target: { id: 'C', label: 'Gamma', kind: 'entity' }, mode: 'shortest', ignore_direction: false,
      truncated: false, shortest_path_count: 1, explanation: 'Breadth-first search, following edge direction. Best path: 2 hops.',
      paths: [{ hops: 2, distance: 2, nodes: [{ id: 'A', label: 'Alpha', kind: 'entity' }, { id: 'B', label: 'Beta', kind: 'entity' }, { id: 'C', label: 'Gamma', kind: 'entity' }],
        steps: [{ source: 'A', target: 'B', kind: 'uses', weight: null, distance: 1, evidence: [{ kind: 'row', ref: 'data:0' }] },
          { source: 'B', target: 'C', kind: 'uses', weight: null, distance: 1, evidence: [] }] }],
    },
  },
};

function summary(r: AnalysisResult): AnalysisResultSummary {
  return { id: r.id, module: r.module, kind: r.kind, title: r.title, status: r.status, quality: null, created_at: r.created_at,
    input_fingerprint: r.provenance.input_fingerprint, metric_count: r.metrics.length, finding_count: r.findings.length };
}

function renderPage() {
  return render(
    <BackendStatusProvider>
      <NavigationProvider initial="graph-studio">
        <GraphStudioPage />
      </NavigationProvider>
    </BackendStatusProvider>,
  );
}

describe('GraphStudioPage', () => {
  it('builds an edge-list graph, shows real nodes, node evidence and a path analysis', async () => {
    let built = false;
    let buildBody: unknown;
    let analyseBody: unknown;
    let viewBodies: unknown[] = [];
    installMockBridge((method, path, body) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/files`) return ok([CSV]);
      if (method === 'GET' && path === `${BASE}/files/${CSV.id}/tables`) return ok(['data']);
      if (method === 'GET' && path === `${BASE}/graph/files/${CSV.id}/columns?table_id=data`)
        return ok([{ name: 'from', inferred_type: 'string' }, { name: 'to', inferred_type: 'string' }, { name: 'w', inferred_type: 'integer' }]);
      if (method === 'GET' && path.startsWith(`${BASE}/results?`)) return ok(built ? [summary(INFO.result)] : []);
      if (method === 'POST' && path === `${BASE}/graph/builds`) {
        buildBody = body;
        return ok(job(), 202);
      }
      if (method === 'GET' && path === '/api/v1/jobs/job_g') {
        built = true;
        return ok(job({ status: 'succeeded', progress: 1, result: { result_id: BUILD_ID } }));
      }
      if (method === 'GET' && path === `${BASE}/graph/builds/${BUILD_ID}`) return ok(INFO);
      if (method === 'POST' && path === `${BASE}/graph/builds/${BUILD_ID}/view`) {
        viewBodies = [...viewBodies, body];
        return ok(VIEW);
      }
      if (method === 'POST' && path === `${BASE}/graph/builds/${BUILD_ID}/node`) return ok(DETAIL);
      if (method === 'POST' && path === `${BASE}/graph/builds/${BUILD_ID}/search`) return ok([]);
      if (method === 'POST' && path === `${BASE}/graph/analyses`) {
        analyseBody = body;
        return ok(job({ id: 'job_a', kind: 'graph.analysis' }), 202);
      }
      if (method === 'GET' && path === '/api/v1/jobs/job_a') return ok(job({ id: 'job_a', status: 'succeeded', result: { result_id: PATH_ID } }));
      if (method === 'GET' && path === `${BASE}/results/${PATH_ID}`) return ok(PATH);
      return fail(404, 'not_found', path);
    });
    renderPage();
    const buildBtn = await screen.findByRole('button', { name: 'Build graph' });
    await waitFor(() => expect((buildBtn as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(buildBtn);
    expect(await screen.findByTestId('graph-workspace')).toBeTruthy();
    expect(buildBody).toEqual({
      spec: { source: 'table', file_id: CSV.id, table_id: 'data', source_column: 'from', target_column: 'to', weight_column: null, type_column: null, direction_column: null, directed: true, weight_meaning: 'strength' },
    });
    await waitFor(() => expect(screen.getAllByTestId('graph-node')).toHaveLength(3));
    expect(screen.getByTestId('view-summary').textContent).toContain('Left out by the node cap: 1 nodes (1 entity)');
    expect(screen.getByText('3 nodes form a cycle: A, B, C.')).toBeTruthy();
    expect(screen.getByTestId('metric-graph.density').textContent).toContain('not computable');
    expect(viewBodies[0]).toMatchObject({ max_nodes: 150, layout: 'spring', focus: null });

    fireEvent.click(screen.getByRole('button', { name: 'Node Beta' }));
    const details = await screen.findByTestId('node-details');
    expect(within(details).getByText('data:0')).toBeTruthy();
    expect(within(details).getByText('Alpha')).toBeTruthy();

    fireEvent.click(screen.getByRole('tab', { name: 'Paths' }));
    fireEvent.change(screen.getByLabelText('Source node'), { target: { value: 'A' } });
    fireEvent.change(screen.getByLabelText('Target node'), { target: { value: 'C' } });
    fireEvent.click(screen.getByRole('button', { name: 'Run paths' }));
    const result = await screen.findByTestId('paths-view');
    expect(analyseBody).toEqual({ graph_result_id: BUILD_ID, params: { analysis: 'paths', source: 'A', target: 'C', mode: 'shortest', ignore_direction: false, max_hops: 6 } });
    expect(result.textContent).toContain('Best path: 2 hops');
    fireEvent.click(within(result).getByRole('button', { name: 'Highlight' }));
    await waitFor(() => expect(viewBodies.at(-1)).toMatchObject({ include_nodes: ['A', 'B', 'C'] }));
  });

  it('offers Workbook X-Ray when the workbook has not been analysed', async () => {
    installMockBridge((method, path) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/files`) return ok([BOOK]);
      if (method === 'GET' && path === `${BASE}/files/${BOOK.id}/xray`) return fail(404, 'not_analyzed', 'Not analysed');
      if (method === 'GET' && path.startsWith(`${BASE}/results?`)) return ok([]);
      return fail(404, 'not_found', path);
    });
    renderPage();
    expect(await screen.findByRole('button', { name: 'Run Workbook X-Ray' })).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Build graph' }) as HTMLButtonElement).disabled).toBe(true);
    expect(await screen.findByText('No graphs yet')).toBeTruthy();
  });

  it('shows the empty state without projects', async () => {
    installMockBridge((_method, path) => (path === '/api/v1/projects?include_archived=false' ? ok([]) : fail(404, 'not_found', path)));
    renderPage();
    expect(await screen.findByText('No active projects')).toBeTruthy();
  });

  it('shows a failed build as an error', async () => {
    installMockBridge((method, path) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/files`) return ok([CSV]);
      if (method === 'GET' && path === `${BASE}/files/${CSV.id}/tables`) return ok(['data']);
      if (method === 'GET' && path.startsWith(`${BASE}/graph/files/`)) return ok([{ name: 'a', inferred_type: 'string' }, { name: 'b', inferred_type: 'string' }]);
      if (method === 'GET' && path.startsWith(`${BASE}/results?`)) return ok([]);
      if (method === 'POST' && path === `${BASE}/graph/builds`) return ok(job(), 202);
      if (method === 'GET' && path === '/api/v1/jobs/job_g')
        return ok(job({ status: 'failed', error: { code: 'unknown_column', message: "The weight column 'w' is not in table 'data'" } }));
      return fail(404, 'not_found', path);
    });
    renderPage();
    const btn = await screen.findByRole('button', { name: 'Build graph' });
    await waitFor(() => expect((btn as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(btn);
    expect(await screen.findByText('Could not build the graph')).toBeTruthy();
    expect(screen.getByText("The weight column 'w' is not in table 'data'")).toBeTruthy();
    expect(screen.queryByTestId('graph-workspace')).toBeNull();
  });
});

describe('GraphCanvas', () => {
  it('draws exactly the view nodes and edges and marks highlighted edges', () => {
    let picked = '';
    const { container } = render(
      <GraphCanvas view={VIEW} selected="A" highlightNodes={new Set(['A', 'B'])} highlightEdges={new Set([edgeKey('A', 'B')])} onSelect={(id) => (picked = id)} />,
    );
    expect(screen.getAllByTestId('graph-node').map((n) => n.getAttribute('data-node-id'))).toEqual(['A', 'B', 'C']);
    const edges = screen.getAllByTestId('graph-edge');
    expect(edges).toHaveLength(2);
    expect(edges[0]!.getAttribute('class')).toContain('stroke-accent');
    expect(edges[1]!.getAttribute('class')).not.toContain('stroke-accent');
    expect(container.querySelectorAll('marker')).toHaveLength(2);
    fireEvent.click(screen.getByRole('button', { name: 'Node Gamma' }));
    expect(picked).toBe('C');
    expect(screen.getByLabelText('Node kinds').textContent).toContain('entity (4)');
  });
});

describe('GraphWorkspace staleness', () => {
  it('warns when the source file changed after the graph was built', async () => {
    installMockBridge((method, path) => {
      if (method === 'GET' && path === `${BASE}/graph/builds/${BUILD_ID}`)
        return ok({ ...INFO, stale: true, stale_reason: "'deps.xlsx' has changed since the graph was built." });
      if (method === 'POST' && path === `${BASE}/graph/builds/${BUILD_ID}/view`) return ok(VIEW);
      return fail(404, 'not_found', path);
    });
    render(<BackendStatusProvider><GraphWorkspace projectId={PROJECT.id} resultId={BUILD_ID} initialAnalysis={null} onAnalysed={() => {}} /></BackendStatusProvider>);
    expect((await screen.findByTestId('graph-stale')).textContent).toContain('has changed since the graph was built');
  });

  it('shows no warning for a current graph', async () => {
    installMockBridge((method, path) => {
      if (method === 'GET' && path === `${BASE}/graph/builds/${BUILD_ID}`) return ok({ ...INFO, stale: false });
      if (method === 'POST' && path === `${BASE}/graph/builds/${BUILD_ID}/view`) return ok(VIEW);
      return fail(404, 'not_found', path);
    });
    render(<BackendStatusProvider><GraphWorkspace projectId={PROJECT.id} resultId={BUILD_ID} initialAnalysis={null} onAnalysed={() => {}} /></BackendStatusProvider>);
    await screen.findByTestId('graph-workspace');
    expect(screen.queryByTestId('graph-stale')).toBeNull();
  });
});
