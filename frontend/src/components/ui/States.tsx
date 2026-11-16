import { CircleAlert, Inbox, type LucideIcon } from 'lucide-react';
import type { ReactNode } from 'react';

import { Button } from './Button';
import { cn } from './cn';
import { Spinner } from './Spinner';

export function EmptyState({
  title,
  description,
  icon: Icon = Inbox,
  action,
  compact,
}: {
  title: string;
  description?: ReactNode;
  icon?: LucideIcon;
  action?: ReactNode;
  compact?: boolean;
}) {
  return (
    <div className={cn('flex flex-col items-center justify-center text-center', compact ? 'gap-1.5 py-5' : 'gap-2 py-10')}>
      <Icon size={compact ? 20 : 28} className="text-fg-subtle" aria-hidden="true" />
      <p className="text-[13px] font-medium text-fg">{title}</p>
      {description && <div className="max-w-md text-xs text-fg-muted">{description}</div>}
      {action && <div className="mt-1">{action}</div>}
    </div>
  );
}

export interface ErrorStateProps {
  code: string;
  message: string;
  title?: string;
  status?: number;
  onRetry?: () => void;
  compact?: boolean;
}

export function ErrorState({ code, message, title = 'Request failed', status, onRetry, compact }: ErrorStateProps) {
  return (
    <div
      role="alert"
      className={cn('flex items-start gap-3 rounded-md border border-danger/40 bg-danger-soft text-left', compact ? 'p-2.5' : 'p-3')}
    >
      <CircleAlert size={16} className="mt-0.5 shrink-0 text-danger" aria-hidden="true" />
      <div className="min-w-0 flex-1">
        <p className="text-[13px] font-medium text-fg">{title}</p>
        <p className="mt-0.5 text-xs break-words text-fg-muted">{message}</p>
        <p className="mt-1 font-mono text-[11px] text-danger">
          <span data-testid="error-code">{code}</span>
          {status !== undefined && status > 0 && <span> · HTTP {status}</span>}
        </p>
      </div>
      {onRetry && (
        <Button size="sm" variant="secondary" onClick={onRetry}>
          Retry
        </Button>
      )}
    </div>
  );
}

export function LoadingState({ label = 'Loading…' }: { label?: string }) {
  return (
    <div className="flex items-center justify-center py-6">
      <Spinner label={label} />
    </div>
  );
}
