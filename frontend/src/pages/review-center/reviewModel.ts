/**
 * Pure helpers for the Review Center: status labels, export mode texts,
 * parameter forms generated from a method's JSON schema, history grouping and
 * narrowing of untyped job results / error details. No React, no I/O.
 */
import type { BadgeTone } from '@/components/ui';
import type {
  ExportFormat,
  ExportMode,
  Job,
  ReviewExportRecord,
  ReviewHistoryEvent,
  VerificationStatus,
  VerifyAllResult,
} from '@/api/types';

// ---------------------------------------------------------------- statuses
export const STATUS_ORDER: readonly VerificationStatus[] = [
  'PENDING',
  'REQUIRES_HUMAN_REVIEW',
  'CONFIRMED',
  'CONTRADICTED',
  'PARTIALLY_CONFIRMED',
  'NOT_VERIFIABLE',
];

export const STATUS_LABELS: Record<VerificationStatus, string> = {
  CONFIRMED: 'Confirmed',
  CONTRADICTED: 'Contradicted',
  PARTIALLY_CONFIRMED: 'Partially confirmed',
  NOT_VERIFIABLE: 'Not verifiable',
  REQUIRES_HUMAN_REVIEW: 'Requires human review',
  PENDING: 'Pending',
};

/** One distinct tone per status. */
export const STATUS_TONES: Record<VerificationStatus, BadgeTone> = {
  CONFIRMED: 'success',
  CONTRADICTED: 'danger',
  PARTIALLY_CONFIRMED: 'warning',
  NOT_VERIFIABLE: 'neutral',
  REQUIRES_HUMAN_REVIEW: 'accent',
  PENDING: 'info',
};

/** Queue shortcuts shown above the findings table. */
export const QUEUES: ReadonlyArray<{ status: VerificationStatus; label: string }> = [
  { status: 'PENDING', label: 'Verification queue (Pending)' },
  { status: 'REQUIRES_HUMAN_REVIEW', label: 'Human review queue' },
  { status: 'CONFIRMED', label: 'Confirmed' },
  { status: 'CONTRADICTED', label: 'Contradicted' },
  { status: 'PARTIALLY_CONFIRMED', label: 'Partially confirmed' },
  { status: 'NOT_VERIFIABLE', label: 'Not verifiable' },
];

export function isVerificationStatus(v: unknown): v is VerificationStatus {
  return typeof v === 'string' && v in STATUS_LABELS;
}

// ---------------------------------------------------------------- export form
export const EXPORT_MODES: ReadonlyArray<{ value: ExportMode; label: string; explanation: string }> = [
  {
    value: 'full_file',
    label: 'Full file',
    explanation: 'Everything WorkForge knows about the selected files, including formulas, rule results, row-level evidence values and data extracts (up to the row limit per table).',
  },
  {
    value: 'selected_worksheets',
    label: 'Selected worksheets',
    explanation: 'Like Full file, but formulas and data extracts are limited to the worksheets you choose. Structure and findings may still mention other worksheets.',
  },
  {
    value: 'selected_tables',
    label: 'Selected tables',
    explanation: 'Like Full file, but data extracts are limited to the tables you choose. Structure and findings may still describe other tables.',
  },
  {
    value: 'metadata_only',
    label: 'Metadata only',
    explanation: 'Structure, column names and types, formulas, rules and findings - no data extracts, and row-level values are removed from evidence.',
  },
  {
    value: 'anonymized',
    label: 'Anonymised',
    explanation: 'Data extracts in which the columns you name are replaced by pseudonyms. Other columns, names and formula text are not changed. Anonymisation does not guarantee privacy.',
  },
  {
    value: 'findings_only',
    label: 'Findings only',
    explanation: "File metadata and WorkForge's own findings only - no formulas, structure, rules or data.",
  },
];

/** Modes that include data extracts (row limit applies). Mirrors package_builder.DATA_MODES. */
export const DATA_MODES: ReadonlySet<ExportMode> = new Set<ExportMode>(['full_file', 'selected_worksheets', 'selected_tables', 'anonymized']);

export const EXPORT_FORMATS: ReadonlyArray<{ value: ExportFormat; label: string }> = [
  { value: 'zip', label: 'ZIP package (recommended)' },
  { value: 'json', label: 'JSON document' },
  { value: 'markdown', label: 'Markdown document' },
];

/** Splits a comma or newline separated list, trimming and dropping empties and duplicates. */
export function splitList(text: string): string[] {
  const out: string[] = [];
  for (const part of text.split(/[,\n]/)) {
    const t = part.trim();
    if (t && !out.includes(t)) out.push(t);
  }
  return out;
}

// ---------------------------------------------------------------- method parameter forms
export type ParamFieldKind = 'string' | 'number' | 'integer' | 'boolean' | 'string_list' | 'enum' | 'json';

export interface ParamField {
  name: string;
  kind: ParamFieldKind;
  required: boolean;
  description?: string;
  options?: string[];
  defaultValue?: unknown;
}

function asRecord(v: unknown): Record<string, unknown> | null {
  return v !== null && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : null;
}

function typeIncludesString(t: unknown): boolean {
  return t === 'string' || (Array.isArray(t) && t.includes('string'));
}

function fieldKind(prop: Record<string, unknown>): ParamFieldKind {
  if (Array.isArray(prop.enum) && prop.enum.every((e) => typeof e === 'string')) return 'enum';
  const t = prop.type;
  if (t === 'string') return 'string';
  if (t === 'integer') return 'integer';
  if (t === 'number') return 'number';
  if (t === 'boolean') return 'boolean';
  if (t === 'array') {
    const items = asRecord(prop.items);
    if (items && typeIncludesString(items.type)) return 'string_list';
  }
  return 'json';
}

/** Form fields generated from a method's `parameters_schema.properties` (unknown shapes become JSON text). */
export function schemaFields(schema: Record<string, unknown>): ParamField[] {
  const props = asRecord(schema.properties) ?? {};
  const required = new Set(Array.isArray(schema.required) ? schema.required.filter((r): r is string => typeof r === 'string') : []);
  return Object.entries(props).map(([name, raw]) => {
    const prop = asRecord(raw) ?? {};
    const kind = fieldKind(prop);
    return {
      name,
      kind,
      required: required.has(name),
      description: typeof prop.description === 'string' ? prop.description : undefined,
      options: kind === 'enum' ? (prop.enum as string[]) : undefined,
      defaultValue: prop.default,
    };
  });
}

/** Form state: text for every kind except boolean ('' / 'true' / 'false' so "unset" is representable). */
export type ParamValues = Record<string, string>;

/** Initial form values, pre-filled from the reviewer's suggested parameters when they fit. */
export function initialParamValues(fields: readonly ParamField[], suggested: Record<string, unknown> = {}): ParamValues {
  const out: ParamValues = {};
  for (const f of fields) {
    const v = suggested[f.name];
    if (v === undefined || v === null) out[f.name] = '';
    else if (f.kind === 'string_list' && Array.isArray(v)) out[f.name] = v.map(String).join(', ');
    else if (f.kind === 'json') out[f.name] = JSON.stringify(v);
    else if (f.kind === 'boolean') out[f.name] = v === true ? 'true' : v === false ? 'false' : '';
    else out[f.name] = typeof v === 'object' ? JSON.stringify(v) : String(v);
  }
  return out;
}

export interface ParamBuildResult {
  parameters: Record<string, unknown>;
  errors: Record<string, string>;
}

/**
 * Converts form values to a parameters object. Empty optional fields are omitted
 * (schemas are strict; defaults are applied by the backend).
 */
export function buildParameters(fields: readonly ParamField[], values: ParamValues): ParamBuildResult {
  const parameters: Record<string, unknown> = {};
  const errors: Record<string, string> = {};
  for (const f of fields) {
    const text = (values[f.name] ?? '').trim();
    if (text === '') {
      if (f.required) errors[f.name] = 'Required';
      continue;
    }
    switch (f.kind) {
      case 'string':
      case 'enum':
        parameters[f.name] = text;
        break;
      case 'integer':
      case 'number': {
        const n = Number(text);
        if (!Number.isFinite(n)) errors[f.name] = 'Enter a number';
        else if (f.kind === 'integer' && !Number.isInteger(n)) errors[f.name] = 'Enter a whole number';
        else parameters[f.name] = n;
        break;
      }
      case 'boolean':
        parameters[f.name] = text === 'true';
        break;
      case 'string_list': {
        const list = splitList(text);
        if (list.length === 0 && f.required) errors[f.name] = 'Required';
        else parameters[f.name] = list;
        break;
      }
      case 'json':
        try {
          parameters[f.name] = JSON.parse(text) as unknown;
        } catch {
          errors[f.name] = 'Enter valid JSON';
        }
        break;
    }
  }
  return { parameters, errors };
}

// ---------------------------------------------------------------- history
export interface RoundGroup {
  /** null: events without a round. */
  round: number | null;
  events: ReviewHistoryEvent[];
}

/** Groups events by round (ascending, events without a round last); events inside a round are oldest first. */
export function groupByRound(events: readonly ReviewHistoryEvent[]): RoundGroup[] {
  const map = new Map<number | null, ReviewHistoryEvent[]>();
  for (const e of events) {
    const list = map.get(e.round) ?? [];
    list.push(e);
    map.set(e.round, list);
  }
  return [...map.entries()]
    .sort(([a], [b]) => (a === null ? 1 : b === null ? -1 : a - b))
    .map(([round, list]) => ({ round, events: [...list].sort((x, y) => x.created_at.localeCompare(y.created_at)) }));
}

const HISTORY_TYPE_LABELS: Record<string, string> = {
  export: 'WorkForge export',
  import: 'Reviewer import',
  verification: 'WorkForge verification',
  verification_response: 'WorkForge verification response',
  decision: 'User decision',
};

export function historyTypeLabel(type: string): string {
  return HISTORY_TYPE_LABELS[type] ?? type.replace(/_/g, ' ');
}

function str(v: unknown): string | null {
  if (v === null || v === undefined || v === '') return null;
  return typeof v === 'object' ? JSON.stringify(v) : String(v);
}

/** One-line plain-text summary of a history event's `summary` object. */
export function historySummaryText(e: ReviewHistoryEvent): string {
  const s = e.summary ?? {};
  const parts: Array<string | null> = [];
  switch (e.type) {
    case 'export':
      parts.push(str(s.file_name), s.source_count !== undefined ? `${str(s.source_count)} source file(s)` : null);
      break;
    case 'verification_response':
      parts.push(str(s.file_name), s.related_import_id ? `for import ${str(s.related_import_id)}` : null);
      break;
    case 'import':
      parts.push(
        s.reviewer_provider ? `from ${str(s.reviewer_provider)}` : null,
        s.review_id ? `review ${str(s.review_id)}` : null,
        s.finding_count !== undefined ? `${str(s.finding_count)} finding(s)` : null,
        s.rejected_count ? `${str(s.rejected_count)} rejected` : null,
        s.warning_count ? `${str(s.warning_count)} warning(s)` : null,
        s.kind === 'markdown_only' ? 'Markdown report only' : null,
      );
      break;
    case 'verification': {
      const status = isVerificationStatus(s.status) ? STATUS_LABELS[s.status] : str(s.status);
      parts.push(s.finding_id ? `Finding ${str(s.finding_id)}` : null, status, s.method_id ? `method ${str(s.method_id)}` : null, s.decided_by ? `by ${str(s.decided_by)}` : null);
      break;
    }
    case 'decision': {
      const payload = asRecord(s.payload);
      parts.push(s.finding_id ? `Finding ${str(s.finding_id)}` : null, str(s.decision), payload && Object.keys(payload).length ? str(payload) : null, s.note ? `note: ${str(s.note)}` : null);
      break;
    }
    default:
      for (const [k, v] of Object.entries(s)) parts.push(str(v) === null ? null : `${k}: ${str(v)}`);
  }
  return parts.filter(Boolean).join(' · ') || '—';
}

// ---------------------------------------------------------------- job results / error details
export function exportRecordFromJob(job: Job): ReviewExportRecord | null {
  const r = asRecord(job.result);
  if (!r || typeof r.review_id !== 'string' || typeof r.sha256 !== 'string' || typeof r.round !== 'number') return null;
  return r as unknown as ReviewExportRecord;
}

export function verifyAllResultFromJob(job: Job): VerifyAllResult | null {
  const r = asRecord(job.result);
  if (!r || typeof r.verified !== 'number') return null;
  const by = asRecord(r.by_status) ?? {};
  const by_status: VerifyAllResult['by_status'] = {};
  for (const [k, v] of Object.entries(by)) if (isVerificationStatus(k) && typeof v === 'number') by_status[k] = v;
  return { verified: r.verified, by_status };
}

export interface MismatchDetails {
  document_project_id: string | null;
  review_id: string | null;
}

export function mismatchDetails(details: unknown): MismatchDetails {
  const d = asRecord(details) ?? {};
  return {
    document_project_id: typeof d.document_project_id === 'string' ? d.document_project_id : null,
    review_id: typeof d.review_id === 'string' ? d.review_id : null,
  };
}

export interface SchemaError {
  path: string;
  message: string;
}

/** `details` of schema_invalid: a list of {path, message} (tolerates a {errors: [...]} wrapper). */
export function schemaErrors(details: unknown): SchemaError[] {
  const list = Array.isArray(details) ? details : (asRecord(details)?.errors ?? null);
  if (!Array.isArray(list)) return [];
  return list.map((e) => {
    const r = asRecord(e) ?? {};
    return { path: typeof r.path === 'string' ? r.path : '', message: typeof r.message === 'string' ? r.message : JSON.stringify(e) };
  });
}

/** Pretty JSON for display inside a <pre> (text only). */
export function prettyJson(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2) ?? String(value);
  } catch {
    return String(value);
  }
}

/** Compact one-line description of a location object, e.g. "sheet: Data · cell: G24". */
export function locationText(location: Record<string, unknown> | null | undefined): string {
  if (!location) return '—';
  const parts = Object.entries(location)
    .filter(([, v]) => v !== null && v !== undefined && v !== '')
    .map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v) : String(v)}`);
  return parts.length ? parts.join(' · ') : '—';
}
