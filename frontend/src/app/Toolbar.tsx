import { Monitor, Moon, Sun } from 'lucide-react';
import { useState } from 'react';

import type { Theme } from '@/api/types';

import { BackendIndicator } from './BackendIndicator';
import { getSection, type SectionId } from './sections';
import { useTheme } from './ThemeProvider';

const NEXT: Record<Theme, Theme> = { system: 'light', light: 'dark', dark: 'system' };
const LABEL: Record<Theme, string> = { system: 'System', light: 'Light', dark: 'Dark' };

function ThemeToggle() {
  const { theme, setTheme } = useTheme();
  const [saveError, setSaveError] = useState<string | null>(null);
  const Icon = theme === 'dark' ? Moon : theme === 'light' ? Sun : Monitor;
  const next = NEXT[theme];
  return (
    <button
      type="button"
      onClick={() => {
        void setTheme(next).then((err) => setSaveError(err ? `${err.code}: ${err.message}` : null));
      }}
      aria-label={`Theme: ${LABEL[theme]}. Switch to ${LABEL[next]}`}
      title={
        saveError
          ? `Theme applied locally but not saved to settings (${saveError})`
          : `Theme: ${LABEL[theme]} (click for ${LABEL[next]})`
      }
      className="inline-flex h-7 items-center gap-1.5 rounded-md border border-line px-2 text-xs text-fg-muted hover:bg-surface-3 hover:text-fg"
    >
      <Icon size={14} aria-hidden="true" />
      {LABEL[theme]}
      {saveError && <span className="text-warning" aria-hidden="true">*</span>}
    </button>
  );
}

export function Toolbar({ section }: { section: SectionId }) {
  const def = getSection(section);
  return (
    <header className="flex h-11 shrink-0 items-center justify-between gap-4 border-b border-line bg-surface px-4">
      <div className="flex min-w-0 items-baseline gap-3">
        <h1 className="shrink-0 whitespace-nowrap text-sm font-semibold text-fg">{def.label}</h1>
        <p className="hidden min-w-0 truncate text-xs text-fg-subtle lg:block" title={def.summary}>{def.summary}</p>
      </div>
      <div className="flex shrink-0 items-center gap-2">
        <BackendIndicator />
        <ThemeToggle />
      </div>
    </header>
  );
}
