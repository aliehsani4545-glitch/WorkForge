/** Report Studio draft model: pure helpers for editing a report definition before it is saved. */
import { REPORT_FORMATS, type ReportFormat } from '@shared/contracts/bridge';

import type { ReportDefinition, ReportDefinitionUpdate, ReportSection, SectionType } from '@/api/reportsTypes';
import type { FindingClass } from '@/api/resultsTypes';
import type { BadgeTone } from '@/components/ui';

export interface ReportDraft {
  title: string;
  description: string;
  audience: string;
  sections: ReportSection[];
}

export const SECTION_LABELS: Record<SectionType, string> = {
  text: 'Text',
  result: 'Result',
  results_table: 'Results side by side',
  methodology: 'Methodology',
};

export const FORMAT_LABELS: Record<ReportFormat, string> = {
  pdf: 'PDF',
  docx: 'Word (DOCX)',
  xlsx: 'Excel (XLSX)',
  html: 'HTML',
  md: 'Markdown',
  json: 'JSON',
  csv: 'CSV (metrics)',
};

export const FORMATS: readonly ReportFormat[] = REPORT_FORMATS;

/** Each epistemic class keeps its own colour, so classes are never visually mixed. */
export const CLASS_TONES: Record<FindingClass, BadgeTone> = {
  fact: 'success',
  calculation: 'info',
  assumption: 'warning',
  inference: 'accent',
  recommendation: 'accent',
  unverified: 'danger',
  limitation: 'neutral',
};

export const EXCLUDED_MODULES: ReadonlySet<string> = new Set(['report']);

export function toDraft(def: ReportDefinition): ReportDraft {
  return { title: def.title, description: def.description, audience: def.audience, sections: def.sections.map((s) => ({ ...s })) };
}

export function newSection(type: SectionType, firstResultId?: string): ReportSection {
  switch (type) {
    case 'text':
      return { type: 'text', heading: '', body: '' };
    case 'result':
      return { type: 'result', heading: '', result_id: firstResultId ?? '', include_metrics: true, include_findings: true, include_provenance: true };
    case 'results_table':
      return { type: 'results_table', heading: '', result_ids: [] };
    case 'methodology':
      return { type: 'methodology', heading: '' };
  }
}

export function moveSection(sections: ReportSection[], index: number, delta: -1 | 1): ReportSection[] {
  const target = index + delta;
  if (target < 0 || target >= sections.length) return sections;
  const next = sections.slice();
  [next[index], next[target]] = [next[target], next[index]];
  return next;
}

/** Problems that would make the backend reject the draft (shown before saving). */
export function draftProblems(draft: ReportDraft): string[] {
  const out: string[] = [];
  if (!draft.title.trim()) out.push('The report needs a title.');
  draft.sections.forEach((s, i) => {
    if (s.type === 'result' && !s.result_id) out.push(`Section ${i + 1}: choose a result.`);
    if (s.type === 'results_table' && s.result_ids.length === 0) out.push(`Section ${i + 1}: choose at least one result.`);
  });
  return out;
}

export function draftToBody(draft: ReportDraft, expectedVersion: number): ReportDefinitionUpdate {
  return {
    title: draft.title.trim(),
    description: draft.description,
    audience: draft.audience.trim(),
    sections: draft.sections.map((s) => ({ ...s, heading: s.heading?.trim() ? s.heading.trim() : null })),
    expected_version: expectedVersion,
  };
}

export function sameDraft(a: ReportDraft, b: ReportDraft): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}
