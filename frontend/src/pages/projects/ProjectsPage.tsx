import { FolderKanban, Plus, RefreshCw, Search, X } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { Project } from '@/api/types';
import { useNavigation } from '@/app/navigation';
import { QueryView } from '@/components/QueryView';
import { Badge, Button, EmptyState, Input, Panel, Switch, Table, type Column, type SortState } from '@/components/ui';
import { formatRelative } from '@/lib/format';

import { CreateProjectDialog } from './CreateProjectDialog';
import { BackupsList } from './BackupsList';
import { ProjectDetail } from './ProjectDetail';
import { filterAndSortProjects, type ProjectSortKey } from './projectFilters';

const COLUMNS: ReadonlyArray<Column<Project, ProjectSortKey | 'files' | 'status'>> = [
  {
    key: 'name',
    header: 'Name',
    sortable: true,
    render: (p) => (
      <span className="block min-w-0">
        <span className="block truncate font-medium text-fg">{p.name}</span>
        {p.description && <span className="block truncate text-xs text-fg-subtle">{p.description}</span>}
      </span>
    ),
  },
  { key: 'status', header: 'Status', render: (p) => (p.archived ? <Badge tone="warning">archived</Badge> : <Badge tone="success">active</Badge>) },
  { key: 'files', header: 'Files', align: 'right', render: (p) => <span className="font-mono text-xs">{p.file_count}</span> },
  {
    key: 'updated',
    header: 'Updated',
    sortable: true,
    align: 'right',
    render: (p) => <span className="text-xs whitespace-nowrap text-fg-muted">{formatRelative(p.updated_at)}</span>,
  },
];

export function ProjectsPage() {
  const { params } = useNavigation();
  const ready = useBackendStatus().state === 'ready';
  const [includeArchived, setIncludeArchived] = useState(false);
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState<SortState<ProjectSortKey>>({ key: 'updated', direction: 'desc' });
  const [selectedId, setSelectedId] = useState<string | null>(params.projectId ?? null);
  const [createOpen, setCreateOpen] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const projects = useBackendApi(() => endpoints.listProjects(includeArchived), [includeArchived]);

  useEffect(() => {
    if (params.projectId) setSelectedId(params.projectId);
  }, [params.projectId]);

  const rows = useMemo(() => filterAndSortProjects(projects.data ?? [], search, sort), [projects.data, search, sort]);
  const selected = projects.data?.find((p) => p.id === selectedId) ?? null;

  return (
    <div className="flex h-full min-h-0 flex-col gap-3 p-4 lg:flex-row">
      <Panel
        className="min-h-0 lg:w-[46%] lg:min-w-[380px]"
        flush
        title="Projects"
        subtitle={projects.data ? `${rows.length} of ${projects.data.length} shown` : undefined}
        actions={
          <>
            <Button size="icon" variant="ghost" aria-label="Refresh projects" onClick={projects.refetch} disabled={!ready}>
              <RefreshCw size={14} aria-hidden="true" />
            </Button>
            <Button size="sm" variant="primary" icon={<Plus size={14} aria-hidden="true" />} onClick={() => setCreateOpen(true)} disabled={!ready}>
              New project
            </Button>
          </>
        }
      >
        <div className="flex flex-wrap items-end gap-3 border-b border-line px-3 py-2">
          <div className="relative min-w-[180px] flex-1">
            <Search size={14} aria-hidden="true" className="pointer-events-none absolute top-[9px] left-2.5 text-fg-subtle" />
            <Input label="Search projects" hideLabel placeholder="Search name or description" value={search} onChange={(e) => setSearch(e.target.value)} className="pl-8" type="search" />
          </div>
          <div className="pb-1.5">
            <Switch
              checked={includeArchived}
              onChange={(v) => {
                setIncludeArchived(v);
                setNotice(null);
              }}
              label="Include archived"
            />
          </div>
        </div>
        {notice && (
          <div role="status" className="flex items-center justify-between gap-2 border-b border-line bg-success-soft px-3 py-1.5 text-xs text-success">
            <span>{notice}</span>
            <button type="button" aria-label="Dismiss" className="rounded p-0.5 hover:bg-surface-3" onClick={() => setNotice(null)}>
              <X size={12} aria-hidden="true" />
            </button>
          </div>
        )}
        <div className="p-3">
          <QueryView
            state={projects}
            resource="projects"
            isEmpty={(d) => d.length === 0}
            empty={
              <EmptyState
                icon={FolderKanban}
                title={includeArchived ? 'No projects' : 'No active projects'}
                description="Projects group the files, analyses and history of one piece of work."
                action={
                  <Button size="sm" variant="primary" onClick={() => setCreateOpen(true)}>
                    Create your first project
                  </Button>
                }
              />
            }
          >
            {() =>
              rows.length === 0 ? (
                <EmptyState compact icon={Search} title="No projects match the search" />
              ) : (
                <div className="-m-3">
                  <Table
                    caption="Projects"
                    columns={COLUMNS}
                    rows={rows}
                    rowKey={(p) => p.id}
                    sort={sort}
                    onSortChange={(s) => setSort(s as SortState<ProjectSortKey>)}
                    onRowClick={(p) => setSelectedId(p.id)}
                    selectedKey={selectedId}
                  />
                </div>
              )
            }
          </QueryView>
        </div>
      </Panel>

      <div className="min-h-0 min-w-0 flex-1">
        {selected ? (
          <ProjectDetail
            key={selected.id}
            project={selected}
            onChanged={(p) => {
              projects.refetch();
              if (p.archived && !includeArchived) setNotice(`"${p.name}" archived. Enable "Include archived" to see it.`);
            }}
            onDeleted={(p, result) => {
              setSelectedId(null);
              setNotice(`"${p.name}" deleted (moved to trash as ${result.trash_path_name}).`);
              projects.refetch();
            }}
            onClose={() => setSelectedId(null)}
          />
        ) : (
          <div className="flex h-full flex-col gap-3">
          <Panel>
            <EmptyState
              icon={FolderKanban}
              title={selectedId && projects.data ? 'Project not in the current list' : 'No project selected'}
              description={
                selectedId && projects.data
                  ? 'It may be archived or deleted. Toggle "Include archived" to search archived projects.'
                  : 'Select a project to view details, activity and backups.'
              }
            />
          </Panel>
          <Panel title="Restore from a backup">
            <BackupsList
              onRestored={(p) => {
                setNotice(`"${p.name}" restored from a backup.`);
                projects.refetch();
                setSelectedId(p.id);
              }}
            />
          </Panel>
          </div>
        )}
      </div>

      <CreateProjectDialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={(p) => {
          setCreateOpen(false);
          setNotice(`Project "${p.name}" created.`);
          setSelectedId(p.id);
          projects.refetch();
        }}
      />
    </div>
  );
}
