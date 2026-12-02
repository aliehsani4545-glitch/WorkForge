import { ArrowDown, ArrowUp, Plus, Trash2 } from 'lucide-react';

import type { ReportSection, SectionType } from '@/api/reportsTypes';
import type { AnalysisResultSummary } from '@/api/resultsTypes';
import { Button, Checkbox, Input, Select, Textarea } from '@/components/ui';

import { moveSection, newSection, SECTION_LABELS, type ReportDraft } from './reportModel';

const ADDABLE: SectionType[] = ['text', 'result', 'results_table', 'methodology'];

function resultLabel(r: AnalysisResultSummary): string {
  return `${r.title} (${r.module}, ${new Date(r.created_at).toLocaleString()})`;
}

function SectionEditor({ section, index, results, onChange }: { section: ReportSection; index: number; results: AnalysisResultSummary[]; onChange: (s: ReportSection) => void }) {
  const n = index + 1;
  return (
    <div className="flex flex-col gap-2">
      <Input label={`Section ${n} heading`} placeholder="Default heading" value={section.heading ?? ''} maxLength={300} onChange={(e) => onChange({ ...section, heading: e.target.value })} />
      {section.type === 'text' && (
        <Textarea label={`Section ${n} text`} hint="Plain text; Markdown is kept as written and never interpreted." rows={5} maxLength={100000} value={section.body} onChange={(e) => onChange({ ...section, body: e.target.value })} />
      )}
      {section.type === 'result' && (
        <>
          <Select
            label={`Section ${n} result`}
            value={section.result_id}
            options={[
              { value: '', label: results.length ? 'Choose a result…' : 'No results in this project yet' },
              ...(section.result_id && !results.some((r) => r.id === section.result_id) ? [{ value: section.result_id, label: `${section.result_id} (not in the results index)` }] : []),
              ...results.map((r) => ({ value: r.id, label: resultLabel(r) })),
            ]}
            onChange={(v) => onChange({ ...section, result_id: v })}
          />
          <div className="flex flex-wrap gap-3">
            <Checkbox label="Metrics" checked={section.include_metrics} onChange={(v) => onChange({ ...section, include_metrics: v })} />
            <Checkbox label="Findings" checked={section.include_findings} onChange={(v) => onChange({ ...section, include_findings: v })} />
            <Checkbox label="Provenance" checked={section.include_provenance} onChange={(v) => onChange({ ...section, include_provenance: v })} />
          </div>
        </>
      )}
      {section.type === 'results_table' && (
        <fieldset className="flex flex-col gap-1" aria-label={`Section ${n} results to compare`}>
          <legend className="text-xs font-medium text-fg-muted">Results to compare (metrics are shown side by side only when unit and basis match)</legend>
          {results.length === 0 && <p className="text-xs text-fg-subtle">No results in this project yet.</p>}
          {results.map((r) => (
            <Checkbox
              key={r.id}
              label={resultLabel(r)}
              checked={section.result_ids.includes(r.id)}
              disabled={!section.result_ids.includes(r.id) && section.result_ids.length >= 12}
              onChange={(v) => onChange({ ...section, result_ids: v ? [...section.result_ids, r.id] : section.result_ids.filter((x) => x !== r.id) })}
            />
          ))}
          {section.result_ids
            .filter((id) => !results.some((r) => r.id === id))
            .map((id) => (
              <Checkbox key={id} label={`${id} (not in the results index)`} checked onChange={() => onChange({ ...section, result_ids: section.result_ids.filter((x) => x !== id) })} />
            ))}
        </fieldset>
      )}
      {section.type === 'methodology' && <p className="text-xs text-fg-subtle">Generated from the provenance of every result included in the report: engines, versions, parameters, seeds, input fingerprints and dates.</p>}
    </div>
  );
}

export function ReportEditor({ draft, results, onChange }: { draft: ReportDraft; results: AnalysisResultSummary[]; onChange: (d: ReportDraft) => void }) {
  const setSections = (sections: ReportSection[]) => onChange({ ...draft, sections });
  return (
    <div className="flex flex-col gap-3" data-testid="report-editor">
      <Input label="Title" value={draft.title} maxLength={200} onChange={(e) => onChange({ ...draft, title: e.target.value })} />
      <Textarea label="Description" rows={2} maxLength={4000} value={draft.description} onChange={(e) => onChange({ ...draft, description: e.target.value })} />
      <Input label="Audience" value={draft.audience} maxLength={200} placeholder="For example: management, auditors" onChange={(e) => onChange({ ...draft, audience: e.target.value })} />
      <ol className="flex flex-col gap-2" aria-label="Sections">
        {draft.sections.map((s, i) => (
          <li key={s.id ?? `new-${i}`} className="rounded-md border border-line bg-surface-2 p-2">
            <div className="mb-2 flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-fg">
                {i + 1}. {SECTION_LABELS[s.type]}
              </span>
              <div className="flex gap-1">
                <Button size="icon" variant="ghost" aria-label={`Move section ${i + 1} up`} disabled={i === 0} onClick={() => setSections(moveSection(draft.sections, i, -1))} icon={<ArrowUp size={14} />} />
                <Button size="icon" variant="ghost" aria-label={`Move section ${i + 1} down`} disabled={i === draft.sections.length - 1} onClick={() => setSections(moveSection(draft.sections, i, 1))} icon={<ArrowDown size={14} />} />
                <Button size="icon" variant="ghost" aria-label={`Remove section ${i + 1}`} onClick={() => setSections(draft.sections.filter((_, j) => j !== i))} icon={<Trash2 size={14} />} />
              </div>
            </div>
            <SectionEditor section={s} index={i} results={results} onChange={(next) => setSections(draft.sections.map((x, j) => (j === i ? next : x)))} />
          </li>
        ))}
      </ol>
      {draft.sections.length === 0 && <p className="text-xs text-fg-subtle">No sections yet. Add text, results, a side-by-side table or the methodology.</p>}
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Add section">
        {ADDABLE.map((t) => (
          <Button key={t} size="sm" icon={<Plus size={13} />} disabled={draft.sections.length >= 100} onClick={() => setSections([...draft.sections, newSection(t)])}>
            {SECTION_LABELS[t]}
          </Button>
        ))}
      </div>
    </div>
  );
}
