import type { Project } from '@/api/types';
import type { SortState } from '@/components/ui';

export type ProjectSortKey = 'name' | 'updated';

export function filterAndSortProjects(projects: readonly Project[], search: string, sort: SortState<ProjectSortKey>): Project[] {
  const q = search.trim().toLocaleLowerCase();
  const filtered = q
    ? projects.filter((p) => p.name.toLocaleLowerCase().includes(q) || p.description.toLocaleLowerCase().includes(q))
    : [...projects];
  const dir = sort.direction === 'asc' ? 1 : -1;
  filtered.sort((a, b) =>
    sort.key === 'name'
      ? dir * a.name.localeCompare(b.name, undefined, { sensitivity: 'base' })
      : dir * a.updated_at.localeCompare(b.updated_at),
  );
  return filtered;
}

/** Client-side mirror of ProjectCreate/ProjectUpdate name constraints. */
export function validateProjectName(name: string): string | null {
  if (name.trim().length === 0) return 'Name is required.';
  if (name.length > 120) return 'Name must be at most 120 characters.';
  return null;
}

export function validateProjectDescription(description: string): string | null {
  return description.length > 4000 ? 'Description must be at most 4000 characters.' : null;
}
