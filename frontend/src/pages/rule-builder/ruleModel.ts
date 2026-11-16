/** Pure helpers for the rule editor: draft <-> RuleCreate, validation, error extraction, run results. */
import type {
  AggregateRule,
  ConstraintKind,
  ErrorBody,
  Job,
  ReferenceRule,
  Rule,
  RuleBody,
  RuleCreate,
  RuleKind,
  RuleResultStatus,
  RuleTemplate,
  RowRule,
  Severity,
  TableBinding,
  UniqueRule,
} from '@/api/types';
import { RULE_BOUNDS } from '@/api/types';
import type { BadgeTone } from '@/components/ui';

import { defaultGroup, normalizeBody, validateExpr } from './exprModel';

export interface RuleDraft {
  name: string;
  description: string;
  binding: TableBinding;
  constraint: ConstraintKind;
  priority: string;
  severity: Severity;
  weight: string;
  /** Comma-separated. */
  tags: string;
  enabled: boolean;
  body: RuleBody;
  /** Text of AggregateRule.value (kept as text while typing). */
  aggregateValue: string;
}

export const RULE_KINDS: ReadonlyArray<{ value: RuleKind; label: string; help: string }> = [
  { value: 'row', label: 'Row', help: 'Every row (optionally only rows matching a precondition) must satisfy a condition.' },
  { value: 'aggregate', label: 'Aggregate', help: 'For each group, an aggregate of a column must satisfy a comparison.' },
  { value: 'unique', label: 'Unique', help: 'A column or combination of columns must not repeat.' },
  { value: 'reference', label: 'Reference', help: 'Non-empty values must exist in a column of another table.' },
];

export function defaultBody(kind: RuleKind, columns: readonly string[] | null): RuleBody {
  switch (kind) {
    case 'row':
      return { kind: 'row', condition: defaultGroup(columns) } satisfies RowRule;
    case 'aggregate':
      return { kind: 'aggregate', group_by: [], aggregate: 'count', op: 'le', value: 0 } satisfies AggregateRule;
    case 'unique':
      return { kind: 'unique', columns: [], ignore_nulls: true } satisfies UniqueRule;
    case 'reference':
      return { kind: 'reference', columns: [], reference: { file_id: '', table_id: '' }, reference_columns: [] } satisfies ReferenceRule;
  }
}

export function emptyDraft(binding: TableBinding = { file_id: '', table_id: '' }): RuleDraft {
  return {
    name: '',
    description: '',
    binding,
    constraint: 'hard',
    priority: String(RULE_BOUNDS.priority.default),
    severity: 'medium',
    weight: '1',
    tags: '',
    enabled: true,
    body: defaultBody('row', null),
    aggregateValue: '0',
  };
}

function fromCreate(r: RuleCreate, binding: TableBinding): RuleDraft {
  const body = normalizeBody(r.body);
  return {
    name: r.name,
    description: r.description ?? '',
    binding,
    constraint: r.constraint ?? 'hard',
    priority: String(r.priority ?? RULE_BOUNDS.priority.default),
    severity: r.severity ?? 'medium',
    weight: String(r.weight ?? 1),
    tags: (r.tags ?? []).join(', '),
    enabled: r.enabled ?? true,
    body,
    aggregateValue: body.kind === 'aggregate' ? String(body.value) : '0',
  };
}

export function draftFromRule(r: Rule): RuleDraft {
  return fromCreate(r, { ...r.binding });
}

/**
 * Pre-fills the editor from a template example. The example is bound to a
 * placeholder table, so the current binding is kept and a reference target is
 * cleared for the user to choose.
 */
export function draftFromTemplate(t: RuleTemplate, currentBinding: TableBinding): RuleDraft {
  const d = fromCreate(t.example, { ...currentBinding });
  if (d.body.kind === 'reference') d.body = { ...d.body, reference: { file_id: '', table_id: '' } };
  return d;
}

export function parseTags(raw: string): string[] {
  return raw
    .split(',')
    .map((t) => t.trim())
    .filter((t) => t.length > 0);
}

/** The payload as it would be sent (best effort, for the JSON preview). */
export function buildPayload(d: RuleDraft): RuleCreate {
  let body = d.body;
  if (body.kind === 'aggregate') {
    const n = Number(d.aggregateValue.trim());
    body = { ...body, value: d.aggregateValue.trim() !== '' && Number.isFinite(n) ? n : (d.aggregateValue as unknown as number) };
  }
  const priority = Number(d.priority);
  const weight = Number(d.weight);
  return {
    name: d.name.trim(),
    description: d.description,
    binding: { ...d.binding },
    constraint: d.constraint,
    priority: d.priority.trim() !== '' && Number.isFinite(priority) ? priority : (d.priority as unknown as number),
    severity: d.severity,
    weight: d.weight.trim() !== '' && Number.isFinite(weight) ? weight : (d.weight as unknown as number),
    enabled: d.enabled,
    tags: parseTags(d.tags),
    body,
  };
}

/** Client-side checks mirroring the contract bounds. The backend validates against the table schema. */
export function validateDraft(d: RuleDraft): string[] {
  const errs: string[] = [];
  const name = d.name.trim();
  if (name.length < RULE_BOUNDS.name.min) errs.push('Name is required.');
  if (name.length > RULE_BOUNDS.name.max) errs.push(`Name must be at most ${RULE_BOUNDS.name.max} characters.`);
  if (d.description.length > RULE_BOUNDS.description.max) errs.push(`Description must be at most ${RULE_BOUNDS.description.max} characters.`);
  if (!d.binding.file_id || !d.binding.table_id) errs.push('Choose the file and table the rule applies to.');
  const p = Number(d.priority);
  if (d.priority.trim() === '' || !Number.isInteger(p) || p < RULE_BOUNDS.priority.min || p > RULE_BOUNDS.priority.max)
    errs.push(`Priority must be a whole number from ${RULE_BOUNDS.priority.min} to ${RULE_BOUNDS.priority.max}.`);
  const w = Number(d.weight);
  if (d.weight.trim() === '' || !Number.isFinite(w) || w < 0) errs.push('Weight must be a number of at least 0.');
  if (parseTags(d.tags).length > RULE_BOUNDS.tags.max) errs.push(`At most ${RULE_BOUNDS.tags.max} tags.`);
  const b = d.body;
  switch (b.kind) {
    case 'row':
      errs.push(...validateExpr(b.condition, 'Condition'));
      if (b.when) errs.push(...validateExpr(b.when, 'Precondition'));
      break;
    case 'aggregate': {
      const v = Number(d.aggregateValue);
      if (d.aggregateValue.trim() === '' || !Number.isFinite(v)) errs.push('Aggregate comparison value must be a number.');
      if (b.aggregate !== 'count' && !b.column) errs.push(`Aggregate ${b.aggregate} needs a column.`);
      if ((b.group_by ?? []).length > RULE_BOUNDS.groupBy.max) errs.push(`At most ${RULE_BOUNDS.groupBy.max} group-by columns.`);
      if (b.when) errs.push(...validateExpr(b.when, 'Row filter'));
      break;
    }
    case 'unique':
      if (b.columns.length < RULE_BOUNDS.uniqueColumns.min || b.columns.length > RULE_BOUNDS.uniqueColumns.max)
        errs.push(`Unique rules need ${RULE_BOUNDS.uniqueColumns.min}–${RULE_BOUNDS.uniqueColumns.max} columns.`);
      break;
    case 'reference':
      if (b.columns.length < RULE_BOUNDS.referenceColumns.min || b.columns.length > RULE_BOUNDS.referenceColumns.max)
        errs.push(`Reference rules need ${RULE_BOUNDS.referenceColumns.min}–${RULE_BOUNDS.referenceColumns.max} columns.`);
      if (b.reference_columns.length < RULE_BOUNDS.referenceColumns.min || b.reference_columns.length > RULE_BOUNDS.referenceColumns.max)
        errs.push(`Choose ${RULE_BOUNDS.referenceColumns.min}–${RULE_BOUNDS.referenceColumns.max} reference columns.`);
      else if (b.reference_columns.length !== b.columns.length) errs.push('Reference columns must match the rule columns one to one.');
      if (!b.reference.file_id || !b.reference.table_id) errs.push('Choose the reference file and table.');
      break;
  }
  return errs;
}

/** Messages from a 422: rule_invalid (details.errors: string[]) or validation_failed (details: [{loc, msg}]). */
export function errorMessages(e: ErrorBody): string[] {
  const d = e.details as unknown;
  if (d && typeof d === 'object' && !Array.isArray(d) && Array.isArray((d as { errors?: unknown }).errors))
    return ((d as { errors: unknown[] }).errors).map((x) => String(x));
  if (Array.isArray(d))
    return d.map((x) => {
      if (x && typeof x === 'object' && 'msg' in x) {
        const loc = Array.isArray((x as { loc?: unknown }).loc) ? ((x as { loc: unknown[] }).loc).join('.') : '';
        return loc ? `${loc}: ${String((x as { msg: unknown }).msg)}` : String((x as { msg: unknown }).msg);
      }
      return String(x);
    });
  return [];
}

export const STATUS_TONE: Record<RuleResultStatus, BadgeTone> = {
  passed: 'success',
  violated: 'danger',
  error: 'warning',
  skipped: 'neutral',
};

export function runIdFromJob(job: Job): string | null {
  const r = job.result;
  if (r && typeof r === 'object' && !Array.isArray(r) && typeof (r as { run_id?: unknown }).run_id === 'string') return (r as { run_id: string }).run_id;
  return null;
}

export function bindingLabel(b: TableBinding, fileName: (id: string) => string | undefined): string {
  return `${fileName(b.file_id) ?? b.file_id} · ${b.table_id}`;
}

export function filterRules(rules: readonly Rule[], query: string): Rule[] {
  const q = query.trim().toLowerCase();
  if (!q) return [...rules];
  return rules.filter((r) =>
    [r.name, r.description, r.body.kind, r.constraint, r.severity, r.explanation, r.binding.table_id, ...r.tags].some((s) => s.toLowerCase().includes(q)),
  );
}
