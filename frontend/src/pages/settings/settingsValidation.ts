import { SETTINGS_BOUNDS, type AppSettings, type AppSettingsUpdate } from '@/api/types';

export type NumericSettingKey = 'default_preview_rows' | 'max_import_mb' | 'random_seed_default';
export type NumericDraft = Record<NumericSettingKey, string>;

export const NUMERIC_KEYS: readonly NumericSettingKey[] = ['default_preview_rows', 'max_import_mb', 'random_seed_default'];

export function draftFrom(s: AppSettings): NumericDraft {
  return {
    default_preview_rows: String(s.default_preview_rows),
    max_import_mb: String(s.max_import_mb),
    random_seed_default: String(s.random_seed_default),
  };
}

/** Returns an error message, or null when `raw` is a valid integer within the AppSettings bounds. */
export function validateNumeric(key: NumericSettingKey, raw: string): string | null {
  const { min, max } = SETTINGS_BOUNDS[key];
  if (!/^\d+$/.test(raw.trim())) return 'Enter a whole number.';
  const n = Number(raw.trim());
  if (!Number.isSafeInteger(n)) return 'Number is too large.';
  if (n < min) return `Must be at least ${min}.`;
  if (n > max) return `Must be at most ${max.toLocaleString('en-US')}.`;
  return null;
}

/** Builds a PATCH body containing only valid, changed numeric fields. */
export function diffNumeric(saved: AppSettings, draft: NumericDraft): AppSettingsUpdate {
  const out: AppSettingsUpdate = {};
  for (const key of NUMERIC_KEYS) {
    if (validateNumeric(key, draft[key])) continue;
    const n = Number(draft[key].trim());
    if (n !== saved[key]) out[key] = n;
  }
  return out;
}
