import type { HTMLAttributes, ReactNode } from 'react';

import { cn } from './cn';

export interface PanelProps extends Omit<HTMLAttributes<HTMLElement>, 'title'> {
  title?: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  /** Remove body padding (e.g. for edge-to-edge tables). */
  flush?: boolean;
}

export function Panel({ title, subtitle, actions, flush, className, children, ...rest }: PanelProps) {
  return (
    <section className={cn('flex min-w-0 flex-col rounded-lg border border-line bg-surface', className)} {...rest}>
      {(title || actions) && (
        <header className="flex min-h-10 items-center justify-between gap-3 border-b border-line px-3 py-2">
          <div className="min-w-0">
            {title && <h2 className="truncate text-xs font-semibold tracking-wide text-fg uppercase">{title}</h2>}
            {subtitle && <p className="truncate text-xs text-fg-subtle">{subtitle}</p>}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-1.5">{actions}</div>}
        </header>
      )}
      <div className={cn('min-h-0 flex-1', !flush && 'p-3')}>{children}</div>
    </section>
  );
}

/** Label/value grid for compact metadata. */
export function KeyValueList({ items }: { items: ReadonlyArray<{ label: string; value: ReactNode; mono?: boolean }> }) {
  return (
    <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1.5 text-[13px]">
      {items.map((it) => (
        <div key={it.label} className="contents">
          <dt className="text-fg-subtle">{it.label}</dt>
          <dd className={cn('min-w-0 break-words text-fg', it.mono && 'font-mono text-xs')}>{it.value}</dd>
        </div>
      ))}
    </dl>
  );
}
