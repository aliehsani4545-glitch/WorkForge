/**
 * Path and query construction for API calls.
 *
 * The main-process IPC validator only accepts query strings matching
 * /^[A-Za-z0-9_\-.~%=&+,:]*$/, so values are percent-encoded strictly
 * (encodeURIComponent leaves !'()* unescaped, which the validator rejects).
 */

export function encodeStrict(value: string): string {
  return encodeURIComponent(value).replace(/[!'()*]/g, (c) => `%${c.charCodeAt(0).toString(16).toUpperCase()}`);
}

export type QueryValue = string | number | boolean | null | undefined;

export function apiPath(path: string, query?: Record<string, QueryValue>): string {
  const base = `/api/v1${path}`;
  if (!query) return base;
  const parts: string[] = [];
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === '') continue;
    parts.push(`${encodeStrict(key)}=${encodeStrict(String(value))}`);
  }
  return parts.length ? `${base}?${parts.join('&')}` : base;
}

/** Encodes a single path segment (e.g. an ID). */
export function seg(value: string): string {
  return encodeStrict(value);
}
