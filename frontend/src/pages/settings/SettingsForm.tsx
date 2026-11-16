import { useEffect, useState, type FormEvent } from 'react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { SETTINGS_BOUNDS, type AppSettings, type ErrorBody, type Theme } from '@/api/types';
import { useTheme } from '@/app/ThemeProvider';
import { QueryView } from '@/components/QueryView';
import { Button, ErrorState, Input, Panel, Select } from '@/components/ui';

import { NUMERIC_KEYS, diffNumeric, draftFrom, validateNumeric, type NumericDraft, type NumericSettingKey } from './settingsValidation';

const THEME_OPTIONS = [
  { value: 'system', label: 'System (follow Windows)' },
  { value: 'dark', label: 'Dark' },
  { value: 'light', label: 'Light' },
] as const;

const FIELDS: Record<NumericSettingKey, { label: string; hint: string }> = {
  default_preview_rows: {
    label: 'Default preview rows',
    hint: `Rows shown in data previews (${SETTINGS_BOUNDS.default_preview_rows.min}–${SETTINGS_BOUNDS.default_preview_rows.max.toLocaleString('en-US')}).`,
  },
  max_import_mb: {
    label: 'Max import size (MB)',
    hint: `Files larger than this are refused on import (${SETTINGS_BOUNDS.max_import_mb.min}–${SETTINGS_BOUNDS.max_import_mb.max.toLocaleString('en-US')}).`,
  },
  random_seed_default: {
    label: 'Default random seed',
    hint: 'Seed for stochastic methods so results are reproducible (0 or greater).',
  },
};

function ThemeSetting() {
  const { theme, setTheme } = useTheme();
  const [status, setStatus] = useState<{ ok: boolean; text: string } | null>(null);
  return (
    <div className="flex flex-col gap-1.5">
      <Select<Theme>
        label="Theme"
        value={theme}
        options={THEME_OPTIONS}
        onChange={(t) => {
          setStatus(null);
          void setTheme(t).then((err) =>
            setStatus(err ? { ok: false, text: `Applied locally, not saved: ${err.code} — ${err.message}` } : { ok: true, text: 'Theme saved.' }),
          );
        }}
        hint="Applies immediately and is saved to settings."
      />
      {status && (
        <p role="status" className={status.ok ? 'text-xs text-success' : 'text-xs text-warning'}>
          {status.text}
        </p>
      )}
    </div>
  );
}

function NumericSettings({ settings, onSaved }: { settings: AppSettings; onSaved: (s: AppSettings) => void }) {
  const [draft, setDraft] = useState<NumericDraft>(() => draftFrom(settings));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<(ErrorBody & { status: number }) | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => setDraft(draftFrom(settings)), [settings]);

  const errors = Object.fromEntries(NUMERIC_KEYS.map((k) => [k, validateNumeric(k, draft[k])])) as Record<NumericSettingKey, string | null>;
  const invalid = NUMERIC_KEYS.some((k) => errors[k]);
  const changes = diffNumeric(settings, draft);
  const dirty = invalid || Object.keys(changes).length > 0;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (invalid || Object.keys(changes).length === 0) return;
    setSaving(true);
    setError(null);
    setSaved(false);
    const r = await endpoints.updateSettings(changes);
    setSaving(false);
    if (r.ok) {
      setSaved(true);
      onSaved(r.data);
    } else {
      setError({ ...r.error, status: r.status });
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)} noValidate className="flex flex-col gap-3">
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        {NUMERIC_KEYS.map((k) => (
          <Input
            key={k}
            label={FIELDS[k].label}
            hint={FIELDS[k].hint}
            inputMode="numeric"
            value={draft[k]}
            error={errors[k]}
            className="font-mono"
            onChange={(e) => {
              setSaved(false);
              setDraft((d) => ({ ...d, [k]: e.target.value }));
            }}
          />
        ))}
      </div>
      {error && <ErrorState compact title="Settings were not saved" code={error.code} message={error.message} status={error.status} />}
      <div className="flex items-center gap-2">
        <Button type="submit" variant="primary" size="sm" loading={saving} disabled={invalid || Object.keys(changes).length === 0}>
          Save settings
        </Button>
        <Button size="sm" variant="ghost" disabled={!dirty || saving} onClick={() => setDraft(draftFrom(settings))}>
          Revert
        </Button>
        {saved && !dirty && (
          <span role="status" className="text-xs text-success">
            Settings saved.
          </span>
        )}
      </div>
    </form>
  );
}

export function SettingsForm() {
  const { adoptTheme } = useTheme();
  const settings = useBackendApi(() => endpoints.getSettings(), []);
  const [current, setCurrent] = useState<AppSettings | undefined>(undefined);
  useEffect(() => {
    if (settings.data) setCurrent(settings.data);
  }, [settings.data]);

  return (
    <>
      <Panel title="Appearance">
        <div className="max-w-sm">
          <ThemeSetting />
        </div>
      </Panel>
      <Panel title="Data defaults" subtitle="Stored by the backend in the global catalog">
        <QueryView state={{ ...settings, data: current ?? settings.data }} resource="settings" compact>
          {(s) => (
            <NumericSettings
              settings={s}
              onSaved={(next) => {
                setCurrent(next);
                adoptTheme(next.theme);
              }}
            />
          )}
        </QueryView>
      </Panel>
    </>
  );
}
