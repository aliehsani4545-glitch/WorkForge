import type { Project } from '@/api/types';
import { Select } from '@/components/ui';

export const LAST_PROJECT_KEY = 'wf.fileExplorer.lastProjectId';

export function readLastProjectId(): string | null {
  try {
    return window.localStorage.getItem(LAST_PROJECT_KEY);
  } catch {
    return null;
  }
}

export function writeLastProjectId(id: string): void {
  try {
    window.localStorage.setItem(LAST_PROJECT_KEY, id);
  } catch {
    /* storage unavailable: selection is simply not remembered */
  }
}

/** Picks the stored project if it is still in the list, else the first project. */
export function resolveInitialProject(projects: readonly Project[], stored: string | null): string | null {
  if (stored && projects.some((p) => p.id === stored)) return stored;
  return projects[0]?.id ?? null;
}

export function ProjectPicker({ projects, value, onChange }: { projects: readonly Project[]; value: string; onChange: (id: string) => void }) {
  return (
    <div className="w-full max-w-sm">
      <Select label="Project" value={value} onChange={onChange} options={projects.map((p) => ({ value: p.id, label: p.name }))} />
    </div>
  );
}
