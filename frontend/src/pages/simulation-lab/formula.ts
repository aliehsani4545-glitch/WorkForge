/**
 * Formula text <-> typed expression tree. A small tokenizer and recursive-descent parser: the text is
 * never evaluated as code (no eval, no Function). The backend accepts only the typed tree.
 *
 * Syntax: numbers, names, + - * / ^, parentheses, comparisons (< <= > >= == !=), and the functions
 * min, max, sum, abs, round, floor, ceil, sqrt, and, or, not, if(condition, then, otherwise).
 */
import type { CompareOp, Expr, FuncName } from '@/api/simulationTypes';

const FUNCS: ReadonlySet<string> = new Set(['min', 'max', 'sum', 'abs', 'round', 'floor', 'ceil', 'sqrt']);
const ONE_ARG: ReadonlySet<string> = new Set(['abs', 'round', 'floor', 'ceil', 'sqrt', 'not']);
const CMP: Record<string, CompareOp> = { '<': 'lt', '<=': 'le', '>': 'gt', '>=': 'ge', '==': 'eq', '!=': 'ne' };
const CMP_TEXT: Record<CompareOp, string> = { lt: '<', le: '<=', gt: '>', ge: '>=', eq: '==', ne: '!=' };
export const FUNCTION_HELP = 'min, max, sum, abs, round, floor, ceil, sqrt, if(c, a, b), and, or, not';

type Token = { kind: 'num'; value: number; pos: number } | { kind: 'name'; value: string; pos: number } | { kind: 'op'; value: string; pos: number };

export class FormulaError extends Error {
  constructor(
    message: string,
    public readonly position: number,
  ) {
    super(message);
  }
}

function tokenize(text: string): Token[] {
  const out: Token[] = [];
  let i = 0;
  while (i < text.length) {
    const ch = text[i]!;
    if (/\s/.test(ch)) {
      i++;
      continue;
    }
    const num = /^(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?/.exec(text.slice(i));
    if (num) {
      out.push({ kind: 'num', value: Number(num[0]), pos: i });
      i += num[0].length;
      continue;
    }
    const name = /^[A-Za-z_][A-Za-z0-9_]*/.exec(text.slice(i));
    if (name) {
      out.push({ kind: 'name', value: name[0], pos: i });
      i += name[0].length;
      continue;
    }
    const two = text.slice(i, i + 2);
    if (['<=', '>=', '==', '!='].includes(two)) {
      out.push({ kind: 'op', value: two, pos: i });
      i += 2;
      continue;
    }
    if ('+-*/^(),<>'.includes(ch)) {
      out.push({ kind: 'op', value: ch, pos: i });
      i++;
      continue;
    }
    throw new FormulaError(`Unexpected character '${ch}'`, i);
  }
  return out;
}

export function parseFormula(text: string): Expr {
  const tokens = tokenize(text);
  let p = 0;
  const peek = () => tokens[p];
  const isOp = (v: string) => {
    const t = tokens[p];
    return t !== undefined && t.kind === 'op' && t.value === v;
  };
  const expect = (v: string) => {
    if (!isOp(v)) throw new FormulaError(`Expected '${v}'`, tokens[p]?.pos ?? text.length);
    p++;
  };

  function comparison(): Expr {
    const left = additive();
    const t = peek();
    if (t && t.kind === 'op' && t.value in CMP) {
      p++;
      return { type: 'compare', op: CMP[t.value]!, left, right: additive() };
    }
    return left;
  }
  function additive(): Expr {
    let left = term();
    while (isOp('+') || isOp('-')) {
      const op = (tokens[p++] as { value: '+' | '-' }).value;
      left = { type: 'binary', op, left, right: term() };
    }
    return left;
  }
  function term(): Expr {
    let left = unary();
    while (isOp('*') || isOp('/')) {
      const op = (tokens[p++] as { value: '*' | '/' }).value;
      left = { type: 'binary', op, left, right: unary() };
    }
    return left;
  }
  function unary(): Expr {
    if (isOp('-')) {
      p++;
      return { type: 'neg', arg: unary() };
    }
    if (isOp('+')) {
      p++;
      return unary();
    }
    return power();
  }
  function power(): Expr {
    const base = primary();
    if (isOp('^')) {
      p++;
      return { type: 'binary', op: '^', left: base, right: unary() };
    }
    return base;
  }
  function primary(): Expr {
    const t = peek();
    if (!t) throw new FormulaError('Unexpected end of formula', text.length);
    if (t.kind === 'num') {
      p++;
      return { type: 'const', value: t.value };
    }
    if (t.kind === 'name') {
      p++;
      if (!isOp('(')) return { type: 'var', name: t.value };
      p++;
      const args: Expr[] = [];
      if (!isOp(')')) {
        args.push(comparison());
        while (isOp(',')) {
          p++;
          args.push(comparison());
        }
      }
      expect(')');
      const fn = t.value.toLowerCase();
      if (args.length === 0) throw new FormulaError(`${fn}() needs at least one argument`, t.pos);
      if (ONE_ARG.has(fn) && args.length !== 1) throw new FormulaError(`${fn}() takes exactly one argument`, t.pos);
      if (fn === 'if') {
        if (args.length !== 3) throw new FormulaError('if() takes three arguments: condition, then, otherwise', t.pos);
        return { type: 'if', condition: args[0]!, then: args[1]!, otherwise: args[2]! };
      }
      if (fn === 'and' || fn === 'or' || fn === 'not') return { type: 'logic', op: fn, args };
      if (FUNCS.has(fn)) return { type: 'func', name: fn as FuncName, args };
      throw new FormulaError(`Unknown function '${t.value}' (available: ${FUNCTION_HELP})`, t.pos);
    }
    if (t.value === '(') {
      p++;
      const inner = comparison();
      expect(')');
      return inner;
    }
    throw new FormulaError(`Unexpected '${t.value}'`, t.pos);
  }

  if (tokens.length === 0) throw new FormulaError('The formula is empty', 0);
  const expr = comparison();
  if (p < tokens.length) throw new FormulaError(`Unexpected '${String(tokens[p]!.value)}'`, tokens[p]!.pos);
  return expr;
}

const PREC: Record<string, number> = { '+': 1, '-': 1, '*': 2, '/': 2, '^': 4 };

function num(v: number): string {
  return Number.isInteger(v) ? String(v) : String(v);
}

/** Formula text of a tree (the same rendering as the backend's). */
export function renderFormula(e: Expr, parent = 0): string {
  switch (e.type) {
    case 'const':
      return num(e.value);
    case 'var':
      return e.name;
    case 'neg': {
      const text = `-${renderFormula(e.arg, 3)}`;
      return parent > 3 ? `(${text})` : text;
    }
    case 'binary': {
      const p = PREC[e.op]!;
      const text =
        e.op === '^'
          ? `${renderFormula(e.left, p + 1)} ^ ${renderFormula(e.right, p)}`
          : `${renderFormula(e.left, p)} ${e.op} ${renderFormula(e.right, e.op === '-' || e.op === '/' ? p + 1 : p)}`;
      return p < parent ? `(${text})` : text;
    }
    case 'func':
      return `${e.name}(${e.args.map((a) => renderFormula(a)).join(', ')})`;
    case 'compare': {
      const text = `${renderFormula(e.left, 1)} ${CMP_TEXT[e.op]} ${renderFormula(e.right, 1)}`;
      return parent > 0 ? `(${text})` : text;
    }
    case 'logic':
      return `${e.op}(${e.args.map((a) => renderFormula(a)).join(', ')})`;
    case 'if':
      return `if(${renderFormula(e.condition)}, ${renderFormula(e.then)}, ${renderFormula(e.otherwise)})`;
  }
}

export function references(e: Expr, out: Set<string> = new Set()): Set<string> {
  switch (e.type) {
    case 'var':
      out.add(e.name);
      break;
    case 'neg':
      references(e.arg, out);
      break;
    case 'binary':
    case 'compare':
      references(e.left, out);
      references(e.right, out);
      break;
    case 'func':
    case 'logic':
      e.args.forEach((a) => references(a, out));
      break;
    case 'if':
      references(e.condition, out);
      references(e.then, out);
      references(e.otherwise, out);
      break;
    default:
      break;
  }
  return out;
}

/** Parses and checks that every name is known; returns the tree or an error message. */
export function checkFormula(text: string, known: readonly string[]): { expr: Expr | null; error: string | null } {
  try {
    const expr = parseFormula(text);
    const unknown = [...references(expr)].filter((n) => !known.includes(n));
    if (unknown.length) return { expr: null, error: `Unknown name(s): ${unknown.join(', ')} (use inputs or earlier outputs)` };
    return { expr, error: null };
  } catch (err) {
    if (err instanceof FormulaError) return { expr: null, error: `${err.message} at position ${err.position + 1}` };
    throw err;
  }
}
