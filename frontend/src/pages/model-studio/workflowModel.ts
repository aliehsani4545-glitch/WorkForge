/** Pure helpers for Model Studio: JSON Schema navigation (Pydantic output), immutable dotted-path edits and step
 * dependency/binding bookkeeping. */
import type { Binding, OperationInfo, ParameterType, ValidationIssue, WorkflowBody, WorkflowStep } from '@/api/modelStudioTypes';

export type Json = null | boolean | number | string | Json[] | { [k: string]: Json };
export type Schema = Record<string, unknown>;

// ---------------------------------------------------------------- schema navigation
export function resolveRef(schema: Schema, root: Schema): Schema {
  let s = schema;
  for (let i = 0; i < 20 && typeof s.$ref === 'string'; i++) {
    const name = (s.$ref as string).split('/').pop() ?? '';
    const defs = (root.$defs ?? {}) as Record<string, Schema>;
    const { $ref: _ref, ...rest } = s;
    s = { ...(defs[name] ?? {}), ...rest };
  }
  if (Array.isArray(s.allOf) && s.allOf.length === 1) {
    const { allOf, ...rest } = s;
    return resolveRef({ ...(allOf[0] as Schema), ...rest }, root);
  }
  return s;
}

/** Optional fields are `anyOf: [X, {type: null}]`: returns X (resolved) and whether null is allowed. */
export function unwrapNullable(schema: Schema, root: Schema): { schema: Schema; nullable: boolean } {
  const s = resolveRef(schema, root);
  const options = (s.anyOf ?? null) as Schema[] | null;
  if (options) {
    const nonNull = options.filter((o) => o.type !== 'null');
    if (nonNull.length === 1 && nonNull.length < options.length) {
      const { anyOf: _a, ...rest } = s;
      return { schema: resolveRef({ ...nonNull[0], ...rest }, root), nullable: true };
    }
  }
  return { schema: s, nullable: false };
}

export interface UnionInfo {
  property: string;
  variants: { value: string; schema: Schema }[];
}

function constOf(prop: Schema | undefined, root: Schema): string | null {
  if (!prop) return null;
  const p = resolveRef(prop, root);
  if (typeof p.const === 'string') return p.const;
  if (Array.isArray(p.enum) && p.enum.length === 1 && typeof p.enum[0] === 'string') return p.enum[0];
  if (typeof p.default === 'string' && (p.type === 'string' || p.const !== undefined)) return p.default;
  return null;
}

/** A discriminated union of objects (`oneOf` + `discriminator`, or object variants sharing a constant field). */
export function unionInfo(schema: Schema, root: Schema): UnionInfo | null {
  const s = resolveRef(schema, root);
  const options = (s.oneOf ?? s.anyOf ?? null) as Schema[] | null;
  if (!options || options.length < 2) return null;
  const variants = options.map((o) => resolveRef(o, root)).filter((o) => o.type !== 'null');
  if (variants.some((v) => typeof v.properties !== 'object')) return null;
  const disc = (s.discriminator as { propertyName?: string } | undefined)?.propertyName;
  const candidates = disc ? [disc] : Object.keys((variants[0].properties ?? {}) as object);
  for (const prop of candidates) {
    const values = variants.map((v) => constOf((v.properties as Record<string, Schema>)[prop], root));
    if (values.every((x): x is string => x !== null) && new Set(values).size === values.length) {
      return { property: prop, variants: variants.map((v, i) => ({ value: values[i], schema: v })) };
    }
  }
  return null;
}

/** The schema's own title (not one inherited through $ref), else the key in title case ('file_id' -> 'File Id'). */
export function schemaTitle(schema: Schema, key: string): string {
  if (typeof schema.title === 'string' && schema.title && typeof schema.$ref !== 'string') return schema.title;
  return key
    .split('_')
    .filter(Boolean)
    .map((w) => w[0].toUpperCase() + w.slice(1))
    .join(' ');
}

// ---------------------------------------------------------------- immutable paths
function seg(p: string): string | number {
  return /^\d+$/.test(p) ? Number(p) : p;
}

export function getPath(doc: unknown, path: string): unknown {
  if (!path) return doc;
  let cur: unknown = doc;
  for (const raw of path.split('.')) {
    if (cur === null || cur === undefined) return undefined;
    const k = seg(raw);
    cur = (cur as Record<string | number, unknown>)[k];
  }
  return cur;
}

/** Returns a copy with `value` at `path` (undefined removes an object key). Intermediate containers are created. */
export function setPath<T>(doc: T, path: string, value: unknown): T {
  const parts = path.split('.').map(seg);
  const rec = (cur: unknown, i: number): unknown => {
    const k = parts[i];
    const last = i === parts.length - 1;
    const container: Record<string | number, unknown> | unknown[] = Array.isArray(cur)
      ? [...cur]
      : cur && typeof cur === 'object'
        ? { ...(cur as object) }
        : typeof k === 'number'
          ? []
          : {};
    const c = container as Record<string | number, unknown>;
    if (last) {
      if (value === undefined && !Array.isArray(container)) delete c[k];
      else c[k] = value;
    } else {
      c[k] = rec(c[k], i + 1);
    }
    return container;
  };
  return rec(doc, 0) as T;
}

// ---------------------------------------------------------------- steps and bindings
export function stepDependencies(step: WorkflowStep): string[] {
  const out: string[] = [];
  for (const b of step.bindings ?? []) if (b.source !== 'parameter' && !out.includes(b.step)) out.push(b.step);
  for (const a of step.after ?? []) if (!out.includes(a)) out.push(a);
  return out;
}

export function nextStepId(steps: readonly WorkflowStep[]): string {
  for (let i = steps.length + 1; ; i++) {
    const id = `step${i}`;
    if (!steps.some((s) => s.id === id)) return id;
  }
}

export function moveStep(steps: readonly WorkflowStep[], index: number, delta: -1 | 1): WorkflowStep[] {
  const j = index + delta;
  if (j < 0 || j >= steps.length) return [...steps];
  const out = [...steps];
  [out[index], out[j]] = [out[j], out[index]];
  return out;
}

/** Steps whose bindings or 'after' refer to a step that is not before them (shown before the server says so). */
export function orderProblems(steps: readonly WorkflowStep[]): Record<string, string[]> {
  const seen = new Set<string>();
  const out: Record<string, string[]> = {};
  for (const s of steps) {
    const bad = stepDependencies(s).filter((d) => !seen.has(d));
    if (bad.length) out[s.id] = bad;
    seen.add(s.id);
  }
  return out;
}

export function bindingLabel(b: Binding): string {
  if (b.source === 'parameter') return `parameter ${b.parameter || '?'}`;
  if (b.source === 'step_output') return `${b.output || '?'} of step ${b.step || '?'}`;
  return `metric ${b.metric_key || '?'} of step ${b.step || '?'}`;
}

export function issuesFor(issues: readonly ValidationIssue[], stepId: string | null): ValidationIssue[] {
  return issues.filter((i) => i.step_id === stepId);
}

export function newStep(steps: readonly WorkflowStep[], op: OperationInfo): WorkflowStep {
  return { id: nextStepId(steps), title: op.label, operation: op.id, params: structuredClone(op.default_params), bindings: [], after: [] };
}

export function emptyWorkflow(): WorkflowBody {
  return { name: 'New workflow', description: '', parameters: [], steps: [] };
}

export const PARAMETER_TYPES: readonly { value: ParameterType; label: string }[] = [
  { value: 'file', label: 'Project file' },
  { value: 'table', label: 'Table' },
  { value: 'column', label: 'Column' },
  { value: 'columns', label: 'Columns' },
  { value: 'number', label: 'Number' },
  { value: 'integer', label: 'Whole number' },
  { value: 'string', label: 'Text' },
  { value: 'boolean', label: 'Yes / no' },
];

/** Parses a run-form text value for a parameter type. Returns undefined when empty (use the default). */
export function parseParameterInput(type: ParameterType, raw: string): unknown {
  const t = raw.trim();
  if (t === '') return undefined;
  if (type === 'number') return Number(t);
  if (type === 'integer') return Number.isInteger(Number(t)) ? Number(t) : t;
  if (type === 'columns') return t.split(',').map((x) => x.trim()).filter(Boolean);
  return t;
}
