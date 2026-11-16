import { PanelLeftClose, PanelLeftOpen } from 'lucide-react';

import { Badge, cn } from '@/components/ui';

import { useNavigation } from './navigation';
import { SECTIONS } from './sections';

export function Sidebar({ collapsed, onToggle }: { collapsed: boolean; onToggle: () => void }) {
  const { section, navigate } = useNavigation();
  return (
    <nav
      aria-label="Sections"
      className={cn(
        'flex shrink-0 flex-col border-r border-line bg-surface transition-[width] duration-150',
        collapsed ? 'w-12' : 'w-56',
      )}
    >
      <div className={cn('flex h-11 items-center border-b border-line', collapsed ? 'justify-center' : 'justify-between pl-3 pr-1.5')}>
        {!collapsed && (
          <span className="truncate text-[13px] font-semibold tracking-tight text-fg">
            WorkForge <span className="font-normal text-fg-subtle">Lab</span>
          </span>
        )}
        <button
          type="button"
          onClick={onToggle}
          aria-label={collapsed ? 'Expand navigation' : 'Collapse navigation'}
          aria-expanded={!collapsed}
          className="rounded p-1.5 text-fg-muted hover:bg-surface-3 hover:text-fg"
        >
          {collapsed ? <PanelLeftOpen size={16} aria-hidden="true" /> : <PanelLeftClose size={16} aria-hidden="true" />}
        </button>
      </div>
      <ul className="flex-1 overflow-y-auto py-1.5">
        {SECTIONS.map((s) => {
          const active = s.id === section;
          const Icon = s.icon;
          return (
            <li key={s.id}>
              <button
                type="button"
                onClick={() => navigate(s.id)}
                aria-current={active ? 'page' : undefined}
                title={collapsed ? `${s.label}${s.implemented ? '' : ` (planned, Phase ${s.phase})`}` : s.summary}
                data-testid={`nav-${s.id}`}
                className={cn(
                  'group flex w-full items-center gap-2.5 py-1.5 text-left text-[13px]',
                  collapsed ? 'justify-center px-0' : 'px-3',
                  active
                    ? 'bg-accent-soft font-medium text-fg shadow-[inset_2px_0_0_var(--wf-accent)]'
                    : 'text-fg-muted hover:bg-surface-2 hover:text-fg',
                )}
              >
                <Icon size={16} aria-hidden="true" className={cn('shrink-0', active ? 'text-accent' : !s.implemented && 'opacity-60')} />
                {collapsed ? (
                  <span className="sr-only">{s.label}</span>
                ) : (
                  <>
                    <span className={cn('flex-1 truncate', !s.implemented && !active && 'text-fg-subtle')}>{s.label}</span>
                    {!s.implemented && (
                      <Badge tone="neutral" className="h-4 px-1 text-[10px]">
                        P{s.phase}
                      </Badge>
                    )}
                  </>
                )}
              </button>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
