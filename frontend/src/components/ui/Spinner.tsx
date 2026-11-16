import { LoaderCircle } from 'lucide-react';

import { cn } from './cn';

export function Spinner({ size = 16, label, className }: { size?: number; label?: string; className?: string }) {
  return (
    <span role={label ? 'status' : undefined} className={cn('inline-flex items-center gap-2 text-fg-muted', className)}>
      <LoaderCircle size={size} className="animate-spin" aria-hidden="true" />
      {label && <span>{label}</span>}
    </span>
  );
}

export interface ProgressBarProps {
  /** 0..1, or null for indeterminate. */
  value: number | null;
  label: string;
  tone?: 'accent' | 'success' | 'danger' | 'warning';
}

const TONES = { accent: 'bg-accent', success: 'bg-success', danger: 'bg-danger', warning: 'bg-warning' };

export function ProgressBar({ value, label, tone = 'accent' }: ProgressBarProps) {
  const pct = value === null ? null : Math.round(Math.min(1, Math.max(0, value)) * 100);
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={pct ?? undefined}
      className="h-2 w-full overflow-hidden rounded-full bg-surface-3"
    >
      <div
        className={cn('h-full rounded-full transition-[width] duration-300', TONES[tone], pct === null && 'w-1/3 animate-pulse')}
        style={pct === null ? undefined : { width: `${pct}%` }}
      />
    </div>
  );
}
