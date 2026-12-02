/**
 * A parameter form generated from an operation's JSON Schema (the engine's own Pydantic request model).
 *
 * Objects become field groups, enums selects, booleans checkboxes, lists of strings comma-separated inputs, lists
 * of objects repeatable groups and discriminated unions a selector plus the chosen variant's fields. Parts the form
 * cannot render well (recursive expression trees, tuples, free-form maps) get a JSON editor for that part only.
 * Every field can be bound (to a workflow parameter or an earlier step's output) instead of given a value.
 */
import { Link2, Plus, Trash2, Unlink } from 'lucide-react';
import { useEffect, useId, useState, type ReactNode } from 'react';

import { Button } from '@/components/ui';

import { getPath, resolveRef, schemaTitle, setPath, unionInfo, unwrapNullable, type Schema } from './workflowModel';

const MAX_DEPTH = 5;

export interface SchemaFormProps {
  schema: Schema;
  value: Record<string, unknown>;
  onChange: (value: Record<string, unknown>) => void;
  /** Bound field paths and a short description of the source. */
  bound: Record<string, string>;
  onBind?: (path: string) => void;
  onUnbind?: (path: string) => void;
  /** Validation messages by field path. */
  errors?: Record<string, string>;
}

interface Ctx extends SchemaFormProps {
  root: Schema;
}

const CONTROL = 'w-full rounded-md border border-line-strong bg-surface px-2 text-[13px] text-fg disabled:opacity-60';

function BindControls({ ctx, path, label }: { ctx: Ctx; path: string; label: string }) {
  if (!ctx.onBind) return null;
  if (ctx.bound[path] !== undefined)
    return (
      <Button size="sm" variant="ghost" icon={<Unlink size={11} aria-hidden="true" />} aria-label={`Unbind ${label}`} onClick={() => ctx.onUnbind?.(path)}>
        Unbind
      </Button>
    );
  return (
    <Button size="sm" variant="ghost" icon={<Link2 size={11} aria-hidden="true" />} aria-label={`Bind ${label}`} onClick={() => ctx.onBind?.(path)}>
      Bind
    </Button>
  );
}

function Row({ ctx, path, label, htmlFor, description, children }: { ctx: Ctx; path: string; label: string; htmlFor?: string; description?: string; children: ReactNode }) {
  const err = ctx.errors?.[path];
  const bound = ctx.bound[path];
  return (
    <div className="flex flex-col gap-0.5" data-path={path}>
      <div className="flex items-center justify-between gap-2">
        <label htmlFor={htmlFor} className="text-xs font-medium text-fg-muted" title={description}>
          {label}
        </label>
        <BindControls ctx={ctx} path={path} label={label} />
      </div>
      {bound !== undefined ? (
        <p className="rounded border border-dashed border-accent bg-accent-soft px-2 py-1 text-xs text-fg" data-testid="bound-field">
          ← {bound}
        </p>
      ) : (
        children
      )}
      {err && (
        <p role="alert" className="text-xs text-danger">
          {err}
        </p>
      )}
    </div>
  );
}

/** Text that is committed on blur (lists, JSON), so typing separators does not fight the parsed value. */
function CommitInput({ id, value, onCommit, placeholder, multiline }: { id: string; value: string; onCommit: (raw: string) => void; placeholder?: string; multiline?: boolean }) {
  const [draft, setDraft] = useState(value);
  useEffect(() => setDraft(value), [value]);
  if (multiline)
    return (
      <textarea id={id} className={`${CONTROL} py-1 font-mono text-xs`} rows={6} value={draft} placeholder={placeholder} onChange={(e) => setDraft(e.target.value)} onBlur={() => onCommit(draft)} />
    );
  return (
    <input
      id={id}
      className={`${CONTROL} h-8`}
      value={draft}
      placeholder={placeholder}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={() => onCommit(draft)}
      onKeyDown={(e) => {
        if (e.key === 'Enter') onCommit(draft);
      }}
    />
  );
}

function JsonField({ ctx, path, label, value }: { ctx: Ctx; path: string; label: string; value: unknown }) {
  const id = useId();
  const [error, setError] = useState<string | null>(null);
  return (
    <Row ctx={ctx} path={path} label={`${label} (JSON)`} htmlFor={id}>
      <CommitInput
        id={id}
        multiline
        value={value === undefined ? '' : JSON.stringify(value, null, 2)}
        onCommit={(raw) => {
          if (!raw.trim()) {
            setError(null);
            ctx.onChange(setPath(ctx.value, path, undefined));
            return;
          }
          try {
            ctx.onChange(setPath(ctx.value, path, JSON.parse(raw)));
            setError(null);
          } catch {
            setError('Not valid JSON; the previous value is kept.');
          }
        }}
      />
      {error && <p className="text-xs text-danger">{error}</p>}
    </Row>
  );
}

function Field({ ctx, schema: raw, path, name, depth }: { ctx: Ctx; schema: Schema; path: string; name: string; depth: number }) {
  const id = useId();
  const { schema } = unwrapNullable(raw, ctx.root);
  // The property's own title (a $ref'd model or enum carries its class name as title, which is not a label).
  const label = schemaTitle(raw, name);
  const description = typeof schema.description === 'string' ? schema.description : undefined;
  const value = getPath(ctx.value, path);
  const set = (v: unknown) => ctx.onChange(setPath(ctx.value, path, v));
  const dflt = schema.default;

  if (depth > MAX_DEPTH) return <JsonField ctx={ctx} path={path} label={label} value={value} />;

  const union = unionInfo(schema, ctx.root);
  if (union) {
    const current = (value as Record<string, unknown> | undefined)?.[union.property] as string | undefined;
    const chosen = union.variants.find((v) => v.value === current);
    return (
      <fieldset className="flex flex-col gap-2 rounded-md border border-line p-2" data-path={path}>
        <Row ctx={ctx} path={path} label={label} htmlFor={id} description={description}>
          <select
            id={id}
            className={`${CONTROL} h-8`}
            value={current ?? ''}
            onChange={(e) => set(e.target.value ? { [union.property]: e.target.value } : undefined)}
          >
            <option value="">Choose…</option>
            {union.variants.map((v) => (
              <option key={v.value} value={v.value}>
                {v.value.replace(/_/g, ' ')}
              </option>
            ))}
          </select>
        </Row>
        {chosen && ctx.bound[path] === undefined && <ObjectFields ctx={ctx} schema={chosen.schema} path={path} depth={depth + 1} skip={union.property} />}
      </fieldset>
    );
  }

  if (schema.type === 'object' || schema.properties) {
    if (!schema.properties) return <JsonField ctx={ctx} path={path} label={label} value={value} />;
    return (
      <fieldset className="flex flex-col gap-2 rounded-md border border-line p-2" data-path={path}>
        <div className="flex items-center justify-between gap-2">
          <legend className="text-xs font-semibold text-fg">{label}</legend>
          <BindControls ctx={ctx} path={path} label={label} />
        </div>
        {ctx.bound[path] !== undefined ? (
          <p className="text-xs text-fg">← {ctx.bound[path]}</p>
        ) : (
          <ObjectFields ctx={ctx} schema={schema} path={path} depth={depth + 1} />
        )}
      </fieldset>
    );
  }

  const enumValues = Array.isArray(schema.enum) ? (schema.enum as unknown[]) : null;
  if (typeof schema.const === 'string' || (enumValues && enumValues.length === 1)) {
    return (
      <Row ctx={ctx} path={path} label={label} description={description}>
        <p className="text-xs text-fg-subtle">{String(schema.const ?? enumValues?.[0])}</p>
      </Row>
    );
  }
  if (enumValues) {
    return (
      <Row ctx={ctx} path={path} label={label} htmlFor={id} description={description}>
        <select id={id} className={`${CONTROL} h-8`} value={String(value ?? dflt ?? '')} onChange={(e) => set(e.target.value || undefined)}>
          {dflt === undefined && <option value="">Choose…</option>}
          {enumValues.map((v) => (
            <option key={String(v)} value={String(v)}>
              {String(v)}
            </option>
          ))}
        </select>
      </Row>
    );
  }
  if (schema.type === 'boolean') {
    return (
      <Row ctx={ctx} path={path} label={label} htmlFor={id} description={description}>
        <input id={id} type="checkbox" className="h-3.5 w-3.5 self-start" checked={Boolean(value ?? dflt ?? false)} onChange={(e) => set(e.target.checked)} />
      </Row>
    );
  }
  if (schema.type === 'number' || schema.type === 'integer') {
    return (
      <Row ctx={ctx} path={path} label={label} htmlFor={id} description={description}>
        <input
          id={id}
          type="number"
          step={schema.type === 'integer' ? 1 : 'any'}
          className={`${CONTROL} h-8`}
          value={typeof value === 'number' ? value : ''}
          placeholder={dflt !== undefined && dflt !== null ? String(dflt) : ''}
          onChange={(e) => set(e.target.value === '' ? undefined : Number(e.target.value))}
        />
      </Row>
    );
  }
  if (schema.type === 'string') {
    return (
      <Row ctx={ctx} path={path} label={label} htmlFor={id} description={description}>
        <input
          id={id}
          className={`${CONTROL} h-8`}
          value={typeof value === 'string' ? value : ''}
          placeholder={typeof dflt === 'string' ? dflt : ''}
          onChange={(e) => set(e.target.value === '' ? undefined : e.target.value)}
        />
      </Row>
    );
  }
  if (schema.type === 'array' && schema.items && !schema.prefixItems) {
    const items = resolveRef(schema.items as Schema, ctx.root);
    const list = Array.isArray(value) ? value : [];
    const itemEnum = Array.isArray(items.enum) ? (items.enum as string[]) : null;
    if (itemEnum) {
      const current = Array.isArray(value) ? (value as string[]) : Array.isArray(dflt) ? (dflt as string[]) : [];
      return (
        <Row ctx={ctx} path={path} label={label} description={description}>
          <div className="flex flex-wrap gap-3" role="group" aria-label={label}>
            {itemEnum.map((v) => (
              <label key={v} className="inline-flex items-center gap-1 text-xs text-fg-muted">
                <input type="checkbox" checked={current.includes(v)} onChange={(e) => set(e.target.checked ? [...current, v] : current.filter((x) => x !== v))} />
                {v}
              </label>
            ))}
          </div>
        </Row>
      );
    }
    if (items.type === 'string' || items.type === 'number' || items.type === 'integer') {
      const numeric = items.type !== 'string';
      return (
        <Row ctx={ctx} path={path} label={label} htmlFor={id} description={description ?? 'Comma-separated'}>
          <CommitInput
            id={id}
            value={list.map(String).join(', ')}
            placeholder="comma-separated"
            onCommit={(raw) => {
              const parts = raw.split(',').map((x) => x.trim()).filter(Boolean);
              set(numeric ? parts.map(Number) : parts);
            }}
          />
        </Row>
      );
    }
    if (items.type === 'object' || items.properties || unionInfo(items, ctx.root)) {
      const u = unionInfo(items, ctx.root);
      return (
        <fieldset className="flex flex-col gap-2 rounded-md border border-line p-2" data-path={path}>
          <div className="flex items-center justify-between gap-2">
            <legend className="text-xs font-semibold text-fg">{label}</legend>
            <BindControls ctx={ctx} path={path} label={label} />
          </div>
          {ctx.bound[path] !== undefined ? (
            <p className="text-xs text-fg">← {ctx.bound[path]}</p>
          ) : (
            <>
              {list.map((_, i) => (
                <div key={i} className="flex flex-col gap-1 rounded border border-line bg-surface-2 p-2">
                  <div className="flex justify-end">
                    <Button size="sm" variant="ghost" icon={<Trash2 size={11} aria-hidden="true" />} aria-label={`Remove ${label} ${i + 1}`} onClick={() => set(list.filter((__, j) => j !== i))}>
                      Remove
                    </Button>
                  </div>
                  <Field ctx={ctx} schema={items} path={`${path}.${i}`} name={`${label} ${i + 1}`} depth={depth + 1} />
                </div>
              ))}
              <Button size="sm" variant="ghost" icon={<Plus size={11} aria-hidden="true" />} onClick={() => set([...list, u ? { [u.property]: u.variants[0].value } : {}])}>
                Add {label.toLowerCase()}
              </Button>
            </>
          )}
        </fieldset>
      );
    }
  }
  return <JsonField ctx={ctx} path={path} label={label} value={value} />;
}

function ObjectFields({ ctx, schema, path, depth, skip }: { ctx: Ctx; schema: Schema; path: string; depth: number; skip?: string }) {
  const props = (schema.properties ?? {}) as Record<string, Schema>;
  const required = new Set((schema.required ?? []) as string[]);
  const keys = Object.keys(props).filter((k) => k !== skip);
  // Required fields first, keeping the model's order otherwise.
  keys.sort((a, b) => Number(required.has(b)) - Number(required.has(a)));
  return (
    <div className="flex flex-col gap-2">
      {keys.map((k) => (
        <Field key={k} ctx={ctx} schema={props[k]} path={path ? `${path}.${k}` : k} name={k} depth={depth} />
      ))}
    </div>
  );
}

export function SchemaForm(props: SchemaFormProps) {
  const ctx: Ctx = { ...props, root: props.schema };
  return <ObjectFields ctx={ctx} schema={resolveRef(props.schema, props.schema)} path="" depth={0} />;
}
