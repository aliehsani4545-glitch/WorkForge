/**
 * Section registry: the single source of truth for navigation.
 * Order here is the order in the sidebar. `implemented` must only be true
 * when the section renders a real, working UI (honesty rule).
 */
import {
  CalendarClock,
  Database,
  Dices,
  FileText,
  FolderKanban,
  FolderOpen,
  GitCompare,
  LayoutDashboard,
  ListChecks,
  Network,
  ScanSearch,
  Settings,
  ShieldCheck,
  Sigma,
  Target,
  Workflow,
  type LucideIcon,
} from 'lucide-react';

export type SectionId =
  | 'dashboard'
  | 'projects'
  | 'file-explorer'
  | 'data-studio'
  | 'workbook-xray'
  | 'rule-builder'
  | 'statistics-lab'
  | 'simulation-lab'
  | 'optimization-lab'
  | 'graph-studio'
  | 'scheduling-lab'
  | 'comparison-studio'
  | 'report-studio'
  | 'model-studio'
  | 'review-center'
  | 'settings';

export interface SectionDef {
  id: SectionId;
  label: string;
  icon: LucideIcon;
  /** Backend engine ids (see backend/app/engines/registry.py) this section depends on. */
  engines: readonly string[];
  /** Roadmap phase in which the section's UI is delivered. */
  phase: number;
  /** True only when a working UI exists for this section. */
  implemented: boolean;
  /** What the module does (shown on the Planned page and as a tooltip). */
  summary: string;
  /** Planned capabilities, shown on the Planned page. Describes intent, not current behaviour. */
  planned?: readonly string[];
}

export const SECTIONS: readonly SectionDef[] = [
  {
    id: 'dashboard',
    label: 'Dashboard',
    icon: LayoutDashboard,
    engines: [],
    phase: 1,
    implemented: true,
    summary: 'Backend health, engine availability, recent projects and jobs.',
  },
  {
    id: 'projects',
    label: 'Projects',
    icon: FolderKanban,
    engines: [],
    phase: 1,
    implemented: true,
    summary: 'Create, edit, archive, back up and delete analysis projects.',
  },
  {
    id: 'file-explorer',
    label: 'File Explorer',
    icon: FolderOpen,
    engines: ['file_intelligence'],
    phase: 2,
    implemented: true,
    summary: 'Import and inspect XLSX, CSV, JSON and Parquet files attached to a project.',
    planned: [
      'Attach files through the native file dialog (opaque grants, no raw paths)',
      'Sheet, column and type inspection with bounded previews',
      'Encoding, delimiter and header detection for delimited files',
      'Formula cells shown with their stored values; formulas are never recalculated',
    ],
  },
  {
    id: 'data-studio',
    label: 'Data Studio',
    icon: Database,
    engines: ['data_intelligence'],
    phase: 4,
    implemented: true,
    summary: 'Data quality analysis of imported tables and dataset comparison (schema changes and drift).',
    planned: [
      'Column profiles: distributions, cardinality, types',
      'Missing values, duplicates, outliers, correlations and category variants, each with its method',
      'Dataset comparison: schema changes and statistical drift tests',
    ],
  },
  {
    id: 'workbook-xray',
    label: 'Workbook X-Ray',
    icon: ScanSearch,
    engines: ['workbook_xray'],
    phase: 3,
    implemented: true,
    summary: 'Static analysis of Excel workbook formulas: sheet dependencies, formula patterns, cycles and broken references.',
    planned: [
      'Sheet dependency diagram, named range validity and function usage',
      'Formula inventory, pattern groups and inconsistency detection',
      'Cycle and broken-reference detection; formula-level workbook comparison',
    ],
  },
  {
    id: 'rule-builder',
    label: 'Rule Builder',
    icon: ListChecks,
    engines: ['rule_engine'],
    phase: 5,
    implemented: true,
    summary: 'Structured validation rules (row, aggregate, unique, reference) with hard and soft constraints.',
    planned: [
      'Visual condition builder over a typed expression tree; rules are never executed as code',
      'Hard vs soft constraints with priority, severity and weights',
      'Rule runs produce traceable violations with data fingerprints',
    ],
  },
  {
    id: 'statistics-lab',
    label: 'Statistics Lab',
    icon: Sigma,
    engines: ['statistics'],
    phase: 7,
    implemented: true,
    summary:
      'Descriptive statistics, distributions, frequencies, aggregation, outliers, correlation, trends, time series, group comparisons, missing data, quality indicators, hypothesis tests and OLS regression, with assumptions checked.',
    planned: [
      'Little\'s MCAR test and multiple imputation',
      'Mixed models and generalised linear models',
    ],
  },
  {
    id: 'simulation-lab',
    label: 'Simulation Lab',
    icon: Dices,
    engines: ['simulation'],
    phase: 8,
    implemented: true,
    summary: 'Parametric Monte Carlo with sensitivity, sweeps and best/base/worst cases; staffing simulation on solved schedules; discrete-event queue simulation. Seeded and reproducible; outcomes are not forecasts.',
    planned: [
      'Correlated inputs (inputs are sampled independently)',
      'Re-solving schedules inside staffing simulations (greedy call-ins only)',
    ],
  },
  {
    id: 'optimization-lab',
    label: 'Optimization Lab',
    icon: Target,
    engines: ['optimization'],
    phase: 9,
    implemented: true,
    summary: 'LP, MIP and constraint models with proven bounds, soft constraints, sensitivity and conflict explanations.',
    planned: [
      'Model definition: variables, constraints, objective',
      'Solver runs as cancellable jobs with progress',
      'Solution reports with feasibility and optimality status',
    ],
  },
  {
    id: 'graph-studio',
    label: 'Graph Studio',
    icon: Network,
    engines: ['graph_intelligence'],
    phase: 7,
    implemented: true,
    summary: 'Relationship graphs from workbook dependencies, table edge lists and scheduling models: components, paths, centrality, cycles, communities and impact.',
    planned: [
      'Graphs from Workbook X-Ray dependencies (sheets or formula cells), table edge lists and scheduling models',
      'Components, shortest and weighted paths, centrality, cycles, communities, dependency chains and impact sets',
      'Server-side filtering and capped, deterministic layouts with traceable node evidence',
    ],
  },
  {
    id: 'scheduling-lab',
    label: 'Scheduling Lab',
    icon: CalendarClock,
    engines: ['scheduling'],
    phase: 10,
    implemented: true,
    summary: 'Fair staff schedules: hard rules, capacity-proportional fairness, scenarios, risks and resilience.',
  },
  {
    id: 'comparison-studio',
    label: 'Comparison Studio',
    icon: GitCompare,
    engines: ['comparison'],
    phase: 10,
    implemented: true,
    summary: 'Result, dataset, workbook cell, schedule scenario and review comparison with comparability checks.',
    planned: ['Move detection for inserted rows and columns in workbook diffs', 'Comparisons of more than two datasets or workbooks at once'],
  },
  {
    id: 'report-studio',
    label: 'Report Studio',
    icon: FileText,
    engines: ['reporting'],
    phase: 11,
    implemented: true,
    summary: 'Reports from stored analysis results, with findings grouped by class and methodology from provenance; saved as PDF, DOCX, XLSX, HTML, Markdown, JSON or CSV.',
    planned: ['Charts embedded in reports', 'Report templates shared between projects'],
  },
  {
    id: 'model-studio',
    label: 'Model Studio',
    icon: Workflow,
    engines: ['model_studio'],
    phase: 11,
    implemented: true,
    summary: 'Reusable multi-engine analytical workflows: chain data quality, statistics, simulation, optimization, graph, rule, scheduling and X-Ray steps, with parameters and bindings between steps.',
    planned: ['Compose engines into reusable workflows', 'Parameterised, repeatable runs'],
  },
  {
    id: 'review-center',
    label: 'Review Center',
    icon: ShieldCheck,
    engines: ['review_protocol', 'cross_validation'],
    phase: 6,
    implemented: true,
    summary: 'File-based review exchange with external reviewers and deterministic verification of their claims.',
    planned: [
      'Export review packages (WorkForge Review Protocol)',
      'Import external reviews as data only; content is never executed',
      'Cross-validation of reviewer claims against the source data',
      'Recommendations are never applied automatically',
    ],
  },
  {
    id: 'settings',
    label: 'Settings',
    icon: Settings,
    engines: [],
    phase: 1,
    implemented: true,
    summary: 'Theme, import limits, defaults and diagnostics.',
  },
];

const BY_ID = new Map(SECTIONS.map((s) => [s.id, s]));

export function getSection(id: SectionId): SectionDef {
  const s = BY_ID.get(id);
  if (!s) throw new Error(`Unknown section: ${id}`);
  return s;
}

export const DEFAULT_SECTION: SectionId = 'dashboard';
