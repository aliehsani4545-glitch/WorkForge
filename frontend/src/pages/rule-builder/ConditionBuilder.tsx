/**
 * Visual builder for the rule expression tree (no free-text code). Every
 * control edits the contract's Expr nodes directly.
 */
import { Plus, Trash2, X } from 'lucide-react';
import { useEffect, useState } from 'react';

import type { Comparison, Expr, FunctionName, LiteralNode, LiteralValueType, Logical, ScalarValue } from '@/api/types';
import { RULE_BOUNDS } from '@/api/types';
import { Button, Checkbox, Input, Select, cn } from '@/components/ui';

import {
  ARITHMETIC_OPS,
  COMPARE_OPS,
  FUNCTIONS,
  FUNCTION_BY_NAME,
  LOGICAL_OPS,
  VALUE_TYPES,
  convertLiteral,
  defaultComparison,
  defaultGroup,
  defaultOperand,
  literalText,
  operandKind,
  parseLiteralText,
  setCompareOp,
  setFunctionName,
  setLogicalOp,
  type OperandKind,
} from './exprModel';

type Columns = readonly string[] | null;

// ---------------------------------------------------------------- column
export function ColumnInput({ value, onChange, columns, label = 'Column' }: { value: string; onChange: (v: string) => void; columns: Columns; label?: string }) {
  if (columns && columns.length > 0) {
    const known = columns.includes(value);
    const options = columns.map((c) => ({ value: c, label: c }));
    return (
      <div className="w-44">
        <Select
          label={label}
          hideLabel
          value={value}
          onChange={onChange}
          options={known ? options : [{ value, label: value ? `${value} (not in table)` : 'Choose a column…' }, ...options]}
        />
      </div>
    );
  }
  return (
    <div className="w-44">
      <Input label={label} hideLabel placeholder="Column name" value={value} onChange={(e) => onChange(e.target.value)} maxLength={RULE_BOUNDS.columnName.max} />
    </div>
  );
}

// ---------------------------------------------------------------- literals
/** Text input with local text state, so partial numbers ("1.") are not reformatted while typing. */
function ScalarText({ value, valueType, onChange, label, placeholder }: { value: ScalarValue; valueType: LiteralValueType; onChange: (v: ScalarValue) => void; label: string; placeholder?: string }) {
  const [text, setText] = useState(literalText(value));
  useEffect(() => {
    if (parseLiteralText(text, valueType) !== value) setText(literalText(value));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value, valueType]);
  if (valueType === 'boolean') {
    return (
      <div className="w-28">
        <Select label={label} hideLabel value={value === true ? 'true' : 'false'} onChange={(v) => onChange(v === 'true')} options={[{ value: 'true', label: 'true' }, { value: 'false', label: 'false' }]} />
      </div>
    );
  }
  const ph = placeholder ?? { auto: 'value', string: 'text', number: 'number', boolean: '', date: 'YYYY-MM-DD', datetime: 'YYYY-MM-DDTHH:MM', time: 'HH:MM' }[valueType];
  const invalid = valueType === 'number' && text.trim() !== '' && typeof parseLiteralText(text, 'number') !== 'number';
  return (
    <div className="w-36">
      <Input
        label={label}
        hideLabel
        placeholder={ph}
        inputMode={valueType === 'number' ? 'decimal' : undefined}
        value={text}
        error={invalid ? 'Not a number' : undefined}
        onChange={(e) => {
          setText(e.target.value);
          onChange(parseLiteralText(e.target.value, valueType));
        }}
      />
    </div>
  );
}

function ValueTypeSelect({ node, onChange }: { node: LiteralNode; onChange: (n: LiteralNode) => void }) {
  return (
    <div className="w-28">
      <Select<LiteralValueType>
        label="Value type"
        hideLabel
        value={node.value_type ?? 'auto'}
        onChange={(vt) => onChange(convertLiteral(node, vt))}
        options={VALUE_TYPES.map((v) => ({ value: v, label: v === 'auto' ? 'auto type' : v }))}
      />
    </div>
  );
}

export function LiteralEditor({ node, onChange, label = 'Value', fixedType }: { node: LiteralNode; onChange: (n: LiteralNode) => void; label?: string; fixedType?: LiteralValueType }) {
  const vt = node.value_type ?? 'auto';
  const scalar = Array.isArray(node.value) ? (node.value[0] ?? '') : node.value;
  return (
    <div className="flex items-start gap-1">
      {!fixedType && <ValueTypeSelect node={node} onChange={onChange} />}
      <ScalarText label={label} value={scalar} valueType={fixedType ?? vt} onChange={(v) => onChange({ ...node, value: v })} />
    </div>
  );
}

/** List literal for in / not_in: one input per value. */
export function ListLiteralEditor({ node, onChange }: { node: LiteralNode; onChange: (n: LiteralNode) => void }) {
  const values = Array.isArray(node.value) ? node.value : [node.value];
  const vt = node.value_type ?? 'auto';
  const setAt = (i: number, v: ScalarValue) => onChange({ ...node, value: values.map((x, j) => (j === i ? v : x)) });
  return (
    <div className="flex flex-wrap items-start gap-1" data-testid="list-literal">
      <ValueTypeSelect node={{ ...node, value: values }} onChange={onChange} />
      {values.map((v, i) => (
        <div key={i} className="flex items-start">
          <ScalarText label={`List value ${i + 1}`} value={v} valueType={vt} onChange={(nv) => setAt(i, nv)} />
          <Button size="icon" variant="ghost" aria-label={`Remove list value ${i + 1}`} onClick={() => onChange({ ...node, value: values.filter((_, j) => j !== i) })}>
            <X size={13} aria-hidden="true" />
          </Button>
        </div>
      ))}
      <Button size="sm" variant="secondary" icon={<Plus size={12} aria-hidden="true" />} onClick={() => onChange({ ...node, value: [...values, vt === 'number' ? 0 : vt === 'boolean' ? true : ''] })}>
        Add value
      </Button>
    </div>
  );
}

// ---------------------------------------------------------------- operands
const KIND_OPTIONS: ReadonlyArray<{ value: OperandKind; label: string }> = [
  { value: 'column', label: 'column' },
  { value: 'literal', label: 'value' },
  { value: 'function', label: 'function' },
  { value: 'arithmetic', label: 'arithmetic' },
];

export interface OperandEditorProps {
  expr: Expr;
  onChange: (e: Expr) => void;
  columns: Columns;
  /** Accessible slot name, e.g. "Left operand". */
  slot: string;
  kinds?: readonly OperandKind[];
}

export function OperandEditor({ expr, onChange, columns, slot, kinds }: OperandEditorProps) {
  const kind = operandKind(expr);
  const options = KIND_OPTIONS.filter((k) => !kinds || kinds.includes(k.value));
  return (
    <div className="flex flex-wrap items-start gap-1" data-testid="operand">
      <div className="w-28">
        <Select<OperandKind | ''>
          label={`${slot} type`}
          hideLabel
          value={kind ?? ''}
          onChange={(k) => k && onChange(defaultOperand(k, columns))}
          options={kind ? options : [{ value: '', label: expr.type }, ...options]}
        />
      </div>
      {expr.type === 'column' && <ColumnInput value={expr.name} columns={columns} onChange={(name) => onChange({ type: 'column', name })} />}
      {expr.type === 'literal' && <LiteralEditor node={expr} onChange={onChange} />}
      {expr.type === 'function' && <FunctionEditor expr={expr} onChange={onChange} columns={columns} />}
      {expr.type === 'arithmetic' && (
        <div className="flex flex-wrap items-start gap-1 rounded border border-dashed border-line-strong p-1">
          <span className="pt-1.5 text-xs text-fg-subtle">(</span>
          <OperandEditor expr={expr.left} columns={columns} slot={`${slot} left`} onChange={(l) => onChange({ ...expr, left: l })} />
          <div className="w-16">
            <Select label="Arithmetic operator" hideLabel value={expr.op} onChange={(op) => onChange({ ...expr, op })} options={ARITHMETIC_OPS} />
          </div>
          <OperandEditor expr={expr.right} columns={columns} slot={`${slot} right`} onChange={(r) => onChange({ ...expr, right: r })} />
          <span className="pt-1.5 text-xs text-fg-subtle">)</span>
        </div>
      )}
      {!kind && <code className="pt-1.5 font-mono text-[11px] text-fg-muted">{JSON.stringify(expr)}</code>}
    </div>
  );
}

function FunctionEditor({ expr, onChange, columns }: { expr: Extract<Expr, { type: 'function' }>; onChange: (e: Expr) => void; columns: Columns }) {
  const meta = FUNCTION_BY_NAME.get(expr.name);
  return (
    <div className="flex flex-wrap items-start gap-1 rounded border border-dashed border-line-strong p-1" data-testid="function">
      <div className="w-36">
        <Select<FunctionName>
          label="Function"
          hideLabel
          value={expr.name}
          onChange={(name) => onChange(setFunctionName(expr.args, name, columns))}
          options={FUNCTIONS.map((f) => ({ value: f.name, label: `${f.name}()` }))}
          title={meta?.help}
        />
      </div>
      <span className="pt-1.5 text-xs text-fg-subtle">(</span>
      {expr.args.map((a, i) => (
        <div key={i} className="flex items-start gap-0.5">
          <OperandEditor
            expr={a}
            columns={columns}
            slot={`${expr.name} argument ${i + 1} (${meta?.args[i] ?? 'value'})`}
            onChange={(na) => onChange({ ...expr, args: expr.args.map((x, j) => (j === i ? na : x)) })}
          />
          {meta && expr.args.length > meta.min && (
            <Button size="icon" variant="ghost" aria-label={`Remove argument ${i + 1}`} onClick={() => onChange({ ...expr, args: expr.args.filter((_, j) => j !== i) })}>
              <X size={13} aria-hidden="true" />
            </Button>
          )}
        </div>
      ))}
      {meta && expr.args.length < meta.max && (
        <Button
          size="sm"
          variant="ghost"
          icon={<Plus size={12} aria-hidden="true" />}
          onClick={() => onChange({ ...expr, args: [...expr.args, expr.name === 'round' ? { type: 'literal', value: 0, value_type: 'number' } : defaultOperand('column', columns)] })}
        >
          {meta.args[expr.args.length] ?? 'argument'}
        </Button>
      )}
      <span className="pt-1.5 text-xs text-fg-subtle">)</span>
    </div>
  );
}

// ---------------------------------------------------------------- comparison
const CASE_OPS = new Set(['eq', 'ne', 'in', 'not_in', 'matches', 'contains', 'starts_with', 'ends_with', 'lt', 'le', 'gt', 'ge', 'between']);

export function ComparisonEditor({ node, onChange, onRemove, columns }: { node: Comparison; onChange: (c: Comparison) => void; onRemove?: () => void; columns: Columns }) {
  const right = node.right ?? null;
  return (
    <div className="flex flex-wrap items-start gap-1.5 rounded-md border border-line bg-surface p-1.5" data-testid="comparison">
      <OperandEditor expr={node.left} columns={columns} slot="Left operand" kinds={['column', 'function', 'arithmetic']} onChange={(left) => onChange({ ...node, left })} />
      <div className="w-40">
        <Select label="Operator" hideLabel value={node.op} onChange={(op) => onChange(setCompareOp(node, op))} options={COMPARE_OPS} />
      </div>
      {(node.op === 'in' || node.op === 'not_in') && right?.type === 'literal' && <ListLiteralEditor node={right} onChange={(r) => onChange({ ...node, right: r })} />}
      {node.op === 'matches' && right?.type === 'literal' && (
        <LiteralEditor node={right} fixedType="string" label="Regular expression" onChange={(r) => onChange({ ...node, right: { ...r, value_type: 'string' } })} />
      )}
      {node.op !== 'in' && node.op !== 'not_in' && node.op !== 'matches' && node.op !== 'is_null' && node.op !== 'not_null' && right && (
        <OperandEditor expr={right} columns={columns} slot={node.op === 'between' ? 'Lower bound' : 'Right operand'} onChange={(r) => onChange({ ...node, right: r })} />
      )}
      {node.op === 'between' && (
        <>
          <span className="pt-1.5 text-xs text-fg-subtle">and</span>
          {node.upper ? (
            <OperandEditor expr={node.upper} columns={columns} slot="Upper bound" onChange={(u) => onChange({ ...node, upper: u })} />
          ) : (
            <Button size="sm" variant="secondary" onClick={() => onChange({ ...node, upper: { type: 'literal', value: '', value_type: 'auto' } })}>
              Add upper bound
            </Button>
          )}
        </>
      )}
      {CASE_OPS.has(node.op) && (
        <div className="pt-1.5">
          <Checkbox
            label="Case-sensitive"
            checked={node.case_sensitive !== false}
            onChange={(on) => {
              const next: Comparison = { ...node };
              if (on) delete next.case_sensitive;
              else next.case_sensitive = false;
              onChange(next);
            }}
          />
        </div>
      )}
      {onRemove && (
        <Button size="icon" variant="ghost" aria-label="Remove condition" onClick={onRemove} className="ml-auto">
          <Trash2 size={13} aria-hidden="true" />
        </Button>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- groups
export function ConditionNode({ expr, onChange, onRemove, columns, depth = 0 }: { expr: Expr; onChange: (e: Expr) => void; onRemove?: () => void; columns: Columns; depth?: number }) {
  if (expr.type === 'logical') return <GroupEditor node={expr} onChange={onChange} onRemove={onRemove} columns={columns} depth={depth} />;
  if (expr.type === 'compare') return <ComparisonEditor node={expr} onChange={onChange} onRemove={onRemove} columns={columns} />;
  return (
    <div className="flex items-center gap-2 rounded-md border border-warning/50 bg-warning-soft p-2 text-xs">
      <span>This node is not a condition:</span>
      <code className="font-mono">{JSON.stringify(expr)}</code>
      <Button size="sm" variant="secondary" onClick={() => onChange(defaultComparison(columns))}>
        Replace with a comparison
      </Button>
    </div>
  );
}

function GroupEditor({ node, onChange, onRemove, columns, depth }: { node: Logical; onChange: (e: Expr) => void; onRemove?: () => void; columns: Columns; depth: number }) {
  const canAdd = node.op === 'not' ? node.args.length < 1 : node.args.length < RULE_BOUNDS.logicalArgs.max;
  const setArg = (i: number, e: Expr) => onChange({ ...node, args: node.args.map((a, j) => (j === i ? e : a)) });
  return (
    <div className={cn('flex flex-col gap-1.5 rounded-md border p-2', depth % 2 === 0 ? 'border-line-strong bg-surface-2' : 'border-line bg-surface')} data-testid="group" role="group" aria-label={`Condition group (${node.op})`}>
      <div className="flex flex-wrap items-center gap-2">
        <div className="w-36">
          <Select label="Group operator" hideLabel value={node.op} onChange={(op) => onChange(setLogicalOp(node, op))} options={LOGICAL_OPS} />
        </div>
        <span className="text-xs text-fg-subtle">{node.op === 'not' ? 'the following must be false' : node.op === 'and' ? 'every condition must hold' : 'at least one condition must hold'}</span>
        {onRemove && (
          <Button size="icon" variant="ghost" aria-label="Remove group" onClick={onRemove} className="ml-auto">
            <Trash2 size={13} aria-hidden="true" />
          </Button>
        )}
      </div>
      <div className="flex flex-col gap-1.5 border-l-2 border-line pl-2">
        {node.args.map((a, i) => (
          <ConditionNode
            key={i}
            expr={a}
            columns={columns}
            depth={depth + 1}
            onChange={(e) => setArg(i, e)}
            onRemove={node.args.length > 1 || node.op === 'not' ? () => onChange({ ...node, args: node.args.filter((_, j) => j !== i) }) : undefined}
          />
        ))}
      </div>
      {canAdd && (
        <div className="flex gap-1.5">
          <Button size="sm" variant="ghost" icon={<Plus size={12} aria-hidden="true" />} onClick={() => onChange({ ...node, args: [...node.args, defaultComparison(columns)] })}>
            Add condition
          </Button>
          <Button size="sm" variant="ghost" icon={<Plus size={12} aria-hidden="true" />} onClick={() => onChange({ ...node, args: [...node.args, defaultGroup(columns)] })}>
            Add group
          </Button>
        </div>
      )}
    </div>
  );
}

/** Root of a condition tree. A bare comparison root can be wrapped in a group. */
export function ConditionBuilder({ value, onChange, columns, label }: { value: Expr; onChange: (e: Expr) => void; columns: Columns; label: string }) {
  return (
    <div className="flex flex-col gap-1.5" aria-label={label} role="region">
      <ConditionNode expr={value} onChange={onChange} columns={columns} />
      {value.type !== 'logical' && (
        <div>
          <Button size="sm" variant="ghost" onClick={() => onChange({ type: 'logical', op: 'and', args: [value] })}>
            Wrap in group
          </Button>
        </div>
      )}
    </div>
  );
}
