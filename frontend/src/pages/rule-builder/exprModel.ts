/**
 * Pure model for the visual rule builder. The editor edits the contract's Expr
 * tree directly (backend/app/models/rules.py), so what you see in the JSON
 * preview is exactly what is sent. Serialisation conventions:
 *  - literals always carry `value_type`;
 *  - `right` is omitted for is_null/not_null, `upper` is only present for between;
 *  - `case_sensitive` is only written when false (true is the contract default).
 */
import type {
  AggregateFn,
  AggregateOp,
  ArithmeticOp,
  Comparison,
  CompareOp,
  Expr,
  FunctionName,
  LiteralNode,
  LiteralValueType,
  Logical,
  LogicalOp,
  RuleBody,
  ScalarValue,
} from '@/api/types';
import { RULE_BOUNDS } from '@/api/types';

// ---------------------------------------------------------------- contract vocabularies
export const COMPARE_OPS: ReadonlyArray<{ value: CompareOp; label: string }> = [
  { value: 'eq', label: '= equals' },
  { value: 'ne', label: '≠ not equal' },
  { value: 'lt', label: '< less than' },
  { value: 'le', label: '≤ at most' },
  { value: 'gt', label: '> greater than' },
  { value: 'ge', label: '≥ at least' },
  { value: 'in', label: 'in list' },
  { value: 'not_in', label: 'not in list' },
  { value: 'between', label: 'between (inclusive)' },
  { value: 'is_null', label: 'is empty' },
  { value: 'not_null', label: 'is not empty' },
  { value: 'matches', label: 'matches regex' },
  { value: 'contains', label: 'contains' },
  { value: 'starts_with', label: 'starts with' },
  { value: 'ends_with', label: 'ends with' },
];

export const LOGICAL_OPS: ReadonlyArray<{ value: LogicalOp; label: string }> = [
  { value: 'and', label: 'ALL of (AND)' },
  { value: 'or', label: 'ANY of (OR)' },
  { value: 'not', label: 'NOT' },
];

export const ARITHMETIC_OPS: ReadonlyArray<{ value: ArithmeticOp; label: string }> = [
  { value: '+', label: '+' },
  { value: '-', label: '−' },
  { value: '*', label: '×' },
  { value: '/', label: '÷' },
];

/** Function whitelist with arity (mirrors the compiler's _ARITY table). */
export const FUNCTIONS: ReadonlyArray<{ name: FunctionName; min: number; max: number; args: readonly string[]; help: string }> = [
  { name: 'abs', min: 1, max: 1, args: ['number'], help: 'Absolute value' },
  { name: 'round', min: 1, max: 2, args: ['number', 'decimals (0–15)'], help: 'Round to n decimals (default 0)' },
  { name: 'length', min: 1, max: 1, args: ['text'], help: 'Number of characters' },
  { name: 'lower', min: 1, max: 1, args: ['text'], help: 'Lower-case' },
  { name: 'upper', min: 1, max: 1, args: ['text'], help: 'Upper-case' },
  { name: 'trim', min: 1, max: 1, args: ['text'], help: 'Strip surrounding whitespace' },
  { name: 'year', min: 1, max: 1, args: ['date'], help: 'Year of a date/datetime' },
  { name: 'month', min: 1, max: 1, args: ['date'], help: 'Month 1–12' },
  { name: 'day', min: 1, max: 1, args: ['date'], help: 'Day of month' },
  { name: 'weekday', min: 1, max: 1, args: ['date'], help: 'ISO weekday, Monday=1 … Sunday=7' },
  { name: 'hour', min: 1, max: 1, args: ['datetime/time'], help: 'Hour 0–23' },
  { name: 'minute', min: 1, max: 1, args: ['datetime/time'], help: 'Minute 0–59' },
  { name: 'date', min: 1, max: 1, args: ['datetime/text'], help: 'Date part (text parsed as YYYY-MM-DD)' },
  { name: 'days_between', min: 2, max: 2, args: ['start', 'end'], help: 'end − start in days' },
  { name: 'hours_between', min: 2, max: 2, args: ['start', 'end'], help: 'end − start in hours (times crossing midnight count as overnight)' },
  { name: 'coalesce', min: 1, max: 4, args: ['value', 'value', 'value', 'value'], help: 'First non-empty argument' },
];

export const FUNCTION_BY_NAME = new Map(FUNCTIONS.map((f) => [f.name, f]));

export const VALUE_TYPES: readonly LiteralValueType[] = ['auto', 'string', 'number', 'boolean', 'date', 'datetime', 'time'];

export const AGGREGATES: readonly AggregateFn[] = ['count', 'sum', 'mean', 'min', 'max', 'distinct_count'];
export const AGGREGATE_OPS: ReadonlyArray<{ value: AggregateOp; label: string }> = COMPARE_OPS.slice(0, 6) as ReadonlyArray<{ value: AggregateOp; label: string }>;

export type OperandKind = 'column' | 'literal' | 'function' | 'arithmetic';

// ---------------------------------------------------------------- constructors
export function column(name: string): Expr {
  return { type: 'column', name };
}

export function literal(value: ScalarValue | ScalarValue[], value_type: LiteralValueType = 'auto'): LiteralNode {
  return { type: 'literal', value, value_type };
}

export function defaultComparison(columns: readonly string[] | null): Comparison {
  return { type: 'compare', op: 'eq', left: column(columns?.[0] ?? ''), right: literal('') };
}

export function defaultGroup(columns: readonly string[] | null, op: LogicalOp = 'and'): Logical {
  return { type: 'logical', op, args: [defaultComparison(columns)] };
}

export function defaultOperand(kind: OperandKind, columns: readonly string[] | null): Expr {
  switch (kind) {
    case 'column':
      return column(columns?.[0] ?? '');
    case 'literal':
      return literal('');
    case 'function':
      return { type: 'function', name: 'abs', args: [column(columns?.[0] ?? '')] };
    case 'arithmetic':
      return { type: 'arithmetic', op: '+', left: column(columns?.[0] ?? ''), right: literal(0, 'number') };
  }
}

export function operandKind(e: Expr): OperandKind | null {
  return e.type === 'column' || e.type === 'literal' || e.type === 'function' || e.type === 'arithmetic' ? e.type : null;
}

// ---------------------------------------------------------------- normalisation (Pydantic dump -> builder form)
/** Strips nulls/defaults from a Pydantic dump so loaded rules serialise exactly like builder output. */
export function normalizeExpr(e: Expr): Expr {
  switch (e.type) {
    case 'column':
      return { type: 'column', name: e.name };
    case 'literal':
      return { type: 'literal', value: Array.isArray(e.value) ? [...e.value] : e.value, value_type: e.value_type ?? 'auto' };
    case 'function':
      return { type: 'function', name: e.name, args: e.args.map(normalizeExpr) };
    case 'arithmetic':
      return { type: 'arithmetic', op: e.op, left: normalizeExpr(e.left), right: normalizeExpr(e.right) };
    case 'logical':
      return { type: 'logical', op: e.op, args: e.args.map(normalizeExpr) };
    case 'compare': {
      const out: Comparison = { type: 'compare', op: e.op, left: normalizeExpr(e.left) };
      if (e.op !== 'is_null' && e.op !== 'not_null' && e.right) out.right = normalizeExpr(e.right);
      if (e.op === 'between' && e.upper) out.upper = normalizeExpr(e.upper);
      if (e.case_sensitive === false) out.case_sensitive = false;
      return out;
    }
  }
}

export function normalizeBody(b: RuleBody): RuleBody {
  switch (b.kind) {
    case 'row': {
      const out: RuleBody = { kind: 'row', condition: normalizeExpr(b.condition) };
      if (b.when) out.when = normalizeExpr(b.when);
      return out;
    }
    case 'aggregate': {
      const out: RuleBody = { kind: 'aggregate', group_by: [...(b.group_by ?? [])], aggregate: b.aggregate, op: b.op, value: b.value };
      if (b.aggregate !== 'count' || b.column) out.column = b.column ?? null;
      if (b.when) out.when = normalizeExpr(b.when);
      return out;
    }
    case 'unique':
      return { kind: 'unique', columns: [...b.columns], ignore_nulls: b.ignore_nulls ?? true };
    case 'reference':
      return { kind: 'reference', columns: [...b.columns], reference: { ...b.reference }, reference_columns: [...b.reference_columns] };
  }
}

// ---------------------------------------------------------------- edits
function scalarOf(v: ScalarValue | ScalarValue[]): ScalarValue {
  return Array.isArray(v) ? (v[0] ?? '') : v;
}

/** Changes a comparison's operator, reshaping right/upper to what the new operator needs. */
export function setCompareOp(c: Comparison, op: CompareOp): Comparison {
  const out: Comparison = { type: 'compare', op, left: c.left };
  if (c.case_sensitive === false && op !== 'is_null' && op !== 'not_null') out.case_sensitive = false;
  if (op === 'is_null' || op === 'not_null') return out;
  const right = c.right ?? literal('');
  if (op === 'in' || op === 'not_in') {
    if (right.type === 'literal') {
      const vals = Array.isArray(right.value) ? right.value : right.value === '' || right.value === null ? [] : [right.value];
      out.right = { type: 'literal', value: vals, value_type: right.value_type ?? 'auto' };
    } else out.right = literal([]);
    return out;
  }
  if (right.type === 'literal' && Array.isArray(right.value)) out.right = { type: 'literal', value: scalarOf(right.value), value_type: right.value_type ?? 'auto' };
  else out.right = right;
  if (op === 'matches') {
    const r = out.right!;
    out.right = r.type === 'literal' ? { type: 'literal', value: r.value === null ? '' : String(r.value), value_type: 'string' } : literal('', 'string');
  }
  if (op === 'between') out.upper = c.upper ?? literal('');
  return out;
}

/** Changes a logical group's operator. NOT takes exactly one argument: several children are wrapped in an AND group. */
export function setLogicalOp(g: Logical, op: LogicalOp): Logical {
  if (op === 'not' && g.args.length > 1) return { type: 'logical', op, args: [{ type: 'logical', op: g.op === 'not' ? 'and' : g.op, args: g.args }] };
  return { type: 'logical', op, args: g.args };
}

/** Resizes a function's arguments to the new function's arity. */
export function setFunctionName(args: readonly Expr[], name: FunctionName, columns: readonly string[] | null): Expr {
  const meta = FUNCTION_BY_NAME.get(name)!;
  const next = args.slice(0, meta.max);
  while (next.length < meta.min) next.push(column(columns?.[next.length] ?? columns?.[0] ?? ''));
  return { type: 'function', name, args: next };
}

/** Converts a literal to another value type, parsing the current value where possible. */
export function convertLiteral(l: LiteralNode, vt: LiteralValueType): LiteralNode {
  const conv = (v: ScalarValue): ScalarValue => {
    if (v === null) return null;
    if (vt === 'number') {
      const n = typeof v === 'number' ? v : Number(String(v).trim());
      return String(v).trim() !== '' && Number.isFinite(n) ? n : String(v);
    }
    if (vt === 'boolean') return v === true || String(v).toLowerCase() === 'true';
    return typeof v === 'string' ? v : String(v);
  };
  return { type: 'literal', value: Array.isArray(l.value) ? l.value.map(conv) : conv(l.value), value_type: vt };
}

/** Parses typed text for a literal of the given value type. Invalid numbers stay strings (flagged by validation). */
export function parseLiteralText(text: string, vt: LiteralValueType): ScalarValue {
  if (vt === 'number') {
    const n = Number(text.trim());
    return text.trim() !== '' && Number.isFinite(n) ? n : text;
  }
  if (vt === 'boolean') return text === 'true';
  return text;
}

export function literalText(v: ScalarValue): string {
  return v === null ? '' : String(v);
}

// ---------------------------------------------------------------- validation (client-side mirror; the backend has the final word)
export function validateExpr(e: Expr, where: string, role: 'condition' | 'operand' = 'condition'): string[] {
  const errs: string[] = [];
  const walk = (n: Expr, at: string) => {
    switch (n.type) {
      case 'column':
        if (n.name.trim().length < RULE_BOUNDS.columnName.min) errs.push(`${at}: choose or type a column name.`);
        else if (n.name.length > RULE_BOUNDS.columnName.max) errs.push(`${at}: column name longer than ${RULE_BOUNDS.columnName.max} characters.`);
        break;
      case 'literal': {
        const vals = Array.isArray(n.value) ? n.value : [n.value];
        if (Array.isArray(n.value)) errs.push(`${at}: a list is only allowed for in / not in.`);
        if (n.value_type === 'number' && vals.some((v) => typeof v !== 'number')) errs.push(`${at}: value must be a number.`);
        if (!Array.isArray(n.value) && (n.value === '' || n.value === null) && n.value_type !== 'string')
          errs.push(`${at}: enter a value.`);
        break;
      }
      case 'function': {
        const meta = FUNCTION_BY_NAME.get(n.name);
        if (!meta) errs.push(`${at}: unknown function ${String(n.name)}.`);
        else if (n.args.length < meta.min || n.args.length > meta.max)
          errs.push(`${at}: ${n.name}() takes ${meta.min === meta.max ? meta.min : `${meta.min}–${meta.max}`} argument(s).`);
        n.args.forEach((a, i) => walk(a, `${at} › ${n.name} arg ${i + 1}`));
        break;
      }
      case 'arithmetic':
        walk(n.left, `${at} › left of ${n.op}`);
        walk(n.right, `${at} › right of ${n.op}`);
        break;
      case 'logical':
        if (n.args.length < RULE_BOUNDS.logicalArgs.min) errs.push(`${at}: a group needs at least one condition.`);
        if (n.args.length > RULE_BOUNDS.logicalArgs.max) errs.push(`${at}: a group allows at most ${RULE_BOUNDS.logicalArgs.max} conditions.`);
        if (n.op === 'not' && n.args.length !== 1) errs.push(`${at}: NOT takes exactly one condition.`);
        n.args.forEach((a, i) => {
          if (a.type !== 'compare' && a.type !== 'logical') errs.push(`${at} › ${i + 1}: must be a comparison or a group.`);
          walk(a, `${at} › ${i + 1}`);
        });
        break;
      case 'compare': {
        walk(n.left, `${at} › left`);
        const needsRight = n.op !== 'is_null' && n.op !== 'not_null';
        if (!needsRight) break;
        if (!n.right) {
          errs.push(`${at}: missing right-hand value.`);
          break;
        }
        if (n.op === 'in' || n.op === 'not_in') {
          if (n.right.type !== 'literal' || !Array.isArray(n.right.value)) errs.push(`${at}: ${n.op} needs a list of values.`);
          else if (n.right.value.length === 0) errs.push(`${at}: add at least one value to the list.`);
          else if (n.right.value_type === 'number' && n.right.value.some((v) => typeof v !== 'number')) errs.push(`${at}: list values must be numbers.`);
          break;
        }
        if (n.op === 'matches') {
          if (n.right.type !== 'literal' || typeof n.right.value !== 'string' || n.right.value === '') errs.push(`${at}: matches needs a non-empty regular expression.`);
          break;
        }
        walk(n.right, `${at} › right`);
        if (n.op === 'between') {
          if (!n.upper) errs.push(`${at}: between needs an upper bound.`);
          else walk(n.upper, `${at} › upper bound`);
        }
        break;
      }
    }
  };
  walk(e, where);
  if (role === 'condition' && e.type !== 'compare' && e.type !== 'logical') errs.push(`${where}: must be a comparison or a group.`);
  return errs;
}
