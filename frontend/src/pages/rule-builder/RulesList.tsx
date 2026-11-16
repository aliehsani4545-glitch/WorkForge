import { Pencil, Trash2 } from 'lucide-react';

import type { Rule } from '@/api/types';
import { Badge, Button, Checkbox, EmptyState, Switch } from '@/components/ui';
import { SeverityBadge } from '@/pages/data-studio/FindingsTable';

import { bindingLabel } from './ruleModel';

export interface RulesListProps {
  rules: readonly Rule[];
  fileName: (id: string) => string | undefined;
  selected: ReadonlySet<string>;
  onSelect: (id: string, on: boolean) => void;
  onToggleEnabled: (rule: Rule) => void;
  toggling: ReadonlySet<string>;
  onEdit: (rule: Rule) => void;
  onDelete: (rule: Rule) => void;
  disabled?: boolean;
}

export function RulesList({ rules, fileName, selected, onSelect, onToggleEnabled, toggling, onEdit, onDelete, disabled }: RulesListProps) {
  if (rules.length === 0) return <EmptyState compact title="No matching rules" />;
  return (
    <div className="overflow-auto">
      <table className="w-full border-collapse text-[13px]" aria-label="Rules">
        <thead className="sticky top-0 z-[1] bg-surface-2">
          <tr className="text-[11px] font-semibold tracking-wide text-fg-subtle uppercase">
            <th scope="col" className="w-8 border-b border-line px-2 py-1.5 text-left">
              <span className="sr-only">Select</span>
            </th>
            <th scope="col" className="border-b border-line px-2 py-1.5 text-right">Priority</th>
            <th scope="col" className="border-b border-line px-2 py-1.5 text-left">Rule</th>
            <th scope="col" className="border-b border-line px-2 py-1.5 text-left">Kind</th>
            <th scope="col" className="border-b border-line px-2 py-1.5 text-left">Constraint</th>
            <th scope="col" className="border-b border-line px-2 py-1.5 text-left">Severity</th>
            <th scope="col" className="border-b border-line px-2 py-1.5 text-left">Enabled</th>
            <th scope="col" className="border-b border-line px-2 py-1.5 text-left">Binding</th>
            <th scope="col" className="border-b border-line px-2 py-1.5 text-right">Version</th>
            <th scope="col" className="border-b border-line px-2 py-1.5 text-left">
              <span className="sr-only">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {rules.map((r) => (
            <tr key={r.id} className="border-b border-line align-top last:border-b-0" data-testid={`rule-row-${r.id}`}>
              <td className="px-2 py-1.5">
                <Checkbox label={<span className="sr-only">Select {r.name}</span>} checked={selected.has(r.id)} onChange={(on) => onSelect(r.id, on)} />
              </td>
              <td className="px-2 py-1.5 text-right tabular">{r.priority}</td>
              <td className="max-w-md px-2 py-1.5">
                <p className="font-medium text-fg">{r.name}</p>
                <p className="text-xs text-fg-muted">{r.explanation}</p>
                {r.tags.length > 0 && (
                  <p className="mt-0.5 flex flex-wrap gap-1">
                    {r.tags.map((t) => (
                      <Badge key={t}>{t}</Badge>
                    ))}
                  </p>
                )}
              </td>
              <td className="px-2 py-1.5">{r.body.kind}</td>
              <td className="px-2 py-1.5">
                <Badge tone={r.constraint === 'hard' ? 'accent' : 'neutral'}>{r.constraint}</Badge>
                {r.constraint === 'soft' && <span className="ml-1 text-xs text-fg-subtle">w {r.weight}</span>}
              </td>
              <td className="px-2 py-1.5">
                <SeverityBadge severity={r.severity} />
              </td>
              <td className="px-2 py-1.5">
                <Switch
                  label={<span className="sr-only">Enable {r.name}</span>}
                  checked={r.enabled}
                  disabled={disabled || toggling.has(r.id)}
                  onChange={() => onToggleEnabled(r)}
                />
              </td>
              <td className="px-2 py-1.5 text-xs text-fg-muted">{bindingLabel(r.binding, fileName)}</td>
              <td className="px-2 py-1.5 text-right tabular">v{r.version}</td>
              <td className="px-2 py-1.5">
                <div className="flex gap-1">
                  <Button size="icon" variant="ghost" aria-label={`Edit ${r.name}`} onClick={() => onEdit(r)}>
                    <Pencil size={13} aria-hidden="true" />
                  </Button>
                  <Button size="icon" variant="ghost" aria-label={`Delete ${r.name}`} onClick={() => onDelete(r)} disabled={disabled}>
                    <Trash2 size={13} aria-hidden="true" />
                  </Button>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
