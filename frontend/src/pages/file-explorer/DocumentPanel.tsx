import type { DocumentInspection } from '@/api/types';
import { Badge, KeyValueList, Panel } from '@/components/ui';

const EXTRACTION: Record<DocumentInspection['extraction'], { tone: 'success' | 'warning' | 'danger'; label: string; note: string }> = {
  complete: { tone: 'success', label: 'complete', note: 'All text in the document body was read.' },
  partial: { tone: 'warning', label: 'partial', note: 'Some content could not be read or decoded; see the diagnostics. Counts may be incomplete.' },
  none: { tone: 'danger', label: 'no text', note: 'No text could be extracted (for example a scanned PDF; OCR is not available).' },
};

/** A document file (TXT, Markdown, XML, DOCX, PDF): counts, headings and a plain-text preview. Documents hold no data
 *  tables, so they cannot be used for data quality, rules or comparisons. */
export function DocumentPanel({ document: d }: { document: DocumentInspection }) {
  const ex = EXTRACTION[d.extraction];
  const items: Array<[string, string]> = [
    ['Words', d.word_count.toLocaleString()],
    ['Characters', d.char_count.toLocaleString()],
    ['Lines', d.line_count.toLocaleString()],
    ['Paragraphs', d.paragraph_count.toLocaleString()],
  ];
  if (d.page_count != null) items.push(['Pages', `${d.page_count} (${d.pages_with_text ?? 0} with text)`]);
  if (d.kind === 'markdown' || d.kind === 'docx') items.push(['Tables in the text', String(d.table_count)]);
  if (d.xml_root) items.push(['XML root element', d.xml_root]);
  const elements = Object.entries(d.xml_element_counts);
  return (
    <Panel title="Document">
      <div className="flex flex-col gap-4">
        <p className="flex flex-wrap items-center gap-2 text-xs text-fg-muted">
          Text extraction <Badge tone={ex.tone}>{ex.label}</Badge> <span>{ex.note}</span>
        </p>
        <KeyValueList items={items.map(([label, value]) => ({ label, value }))} />
        <p className="text-xs text-fg-subtle">A document contains no data tables, so it cannot be used for data quality, rules or comparisons.</p>
        {d.headings.length > 0 && (
          <section aria-label="Headings">
            <h3 className="mb-1 text-xs font-semibold text-fg-muted">Headings{d.headings_truncated ? ' (first 200)' : ''}</h3>
            <ul className="flex flex-col gap-0.5 text-sm">
              {d.headings.map((h, i) => (
                <li key={`${i}-${h.text}`} style={{ paddingLeft: `${(h.level - 1) * 12}px` }}>
                  <span className="mr-1 font-mono text-[11px] text-fg-subtle">H{h.level}</span>{h.text || <em className="text-fg-subtle">(empty)</em>}
                </li>
              ))}
            </ul>
          </section>
        )}
        {elements.length > 0 && (
          <section aria-label="XML elements">
            <h3 className="mb-1 text-xs font-semibold text-fg-muted">Most frequent elements</h3>
            <p className="font-mono text-xs break-all">{elements.map(([k, v]) => `${k} ×${v}`).join(' · ')}</p>
          </section>
        )}
        <section aria-label="Text preview">
          <h3 className="mb-1 text-xs font-semibold text-fg-muted">Text preview{d.preview_truncated ? ' (first 4,000 characters)' : ''}</h3>
          {d.preview ? (
            <pre className="max-h-80 overflow-auto rounded-md border border-line bg-surface-2 p-2 text-xs whitespace-pre-wrap">{d.preview}</pre>
          ) : (
            <p className="text-xs text-fg-subtle">No text.</p>
          )}
        </section>
      </div>
    </Panel>
  );
}
