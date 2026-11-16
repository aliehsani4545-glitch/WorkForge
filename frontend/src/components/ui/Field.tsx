import {
  forwardRef,
  useId,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from 'react';

import { cn } from './cn';

const CONTROL =
  'w-full rounded-md border bg-surface text-fg placeholder:text-fg-subtle px-2.5 text-[13px] ' +
  'disabled:opacity-60 disabled:cursor-not-allowed';

function borderFor(invalid: boolean) {
  return invalid ? 'border-danger' : 'border-line-strong hover:border-fg-subtle';
}

interface FieldChrome {
  label: string;
  hint?: ReactNode;
  error?: string | null;
  /** Visually hide the label (it stays available to assistive tech). */
  hideLabel?: boolean;
}

function FieldWrapper({
  id,
  label,
  hint,
  error,
  hideLabel,
  children,
}: FieldChrome & { id: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className={cn('text-xs font-medium text-fg-muted', hideLabel && 'sr-only')}>
        {label}
      </label>
      {children}
      {error ? (
        <p id={`${id}-error`} role="alert" className="text-xs text-danger">
          {error}
        </p>
      ) : hint ? (
        <p id={`${id}-hint`} className="text-xs text-fg-subtle">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

function describedBy(id: string, error?: string | null, hint?: ReactNode) {
  if (error) return `${id}-error`;
  if (hint) return `${id}-hint`;
  return undefined;
}

export type InputProps = FieldChrome & InputHTMLAttributes<HTMLInputElement>;

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { label, hint, error, hideLabel, id, className, ...rest },
  ref,
) {
  const auto = useId();
  const fid = id ?? auto;
  return (
    <FieldWrapper id={fid} label={label} hint={hint} error={error} hideLabel={hideLabel}>
      <input
        ref={ref}
        id={fid}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(fid, error, hint)}
        className={cn(CONTROL, 'h-8', borderFor(!!error), className)}
        {...rest}
      />
    </FieldWrapper>
  );
});

export type TextareaProps = FieldChrome & TextareaHTMLAttributes<HTMLTextAreaElement>;

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaProps>(function Textarea(
  { label, hint, error, hideLabel, id, className, rows = 4, ...rest },
  ref,
) {
  const auto = useId();
  const fid = id ?? auto;
  return (
    <FieldWrapper id={fid} label={label} hint={hint} error={error} hideLabel={hideLabel}>
      <textarea
        ref={ref}
        id={fid}
        rows={rows}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(fid, error, hint)}
        className={cn(CONTROL, 'py-1.5 resize-y', borderFor(!!error), className)}
        {...rest}
      />
    </FieldWrapper>
  );
});

export interface SelectOption<V extends string> {
  value: V;
  label: string;
}

export type SelectProps<V extends string> = FieldChrome &
  Omit<SelectHTMLAttributes<HTMLSelectElement>, 'onChange' | 'value'> & {
    value: V;
    options: ReadonlyArray<SelectOption<V>>;
    onChange: (value: V) => void;
  };

export function Select<V extends string>({
  label,
  hint,
  error,
  hideLabel,
  id,
  className,
  options,
  value,
  onChange,
  ...rest
}: SelectProps<V>) {
  const auto = useId();
  const fid = id ?? auto;
  return (
    <FieldWrapper id={fid} label={label} hint={hint} error={error} hideLabel={hideLabel}>
      <select
        id={fid}
        value={value}
        onChange={(e) => onChange(e.target.value as V)}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(fid, error, hint)}
        className={cn(CONTROL, 'h-8 pr-7', borderFor(!!error), className)}
        {...rest}
      >
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </FieldWrapper>
  );
}
