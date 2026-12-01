import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { DocumentInspection } from '@/api/types';

import { DocumentPanel } from './DocumentPanel';

const BASE: DocumentInspection = {
  kind: 'docx', extraction: 'complete', char_count: 120, word_count: 20, line_count: 4, paragraph_count: 3,
  headings: [{ level: 1, text: 'Schema 2027' }, { level: 2, text: 'Detaljer' }], headings_truncated: false,
  table_count: 1, xml_element_counts: {}, preview: 'Schema 2027\nInledning', preview_truncated: false,
};

describe('DocumentPanel', () => {
  it('shows counts, headings and the preview', () => {
    render(<DocumentPanel document={BASE} />);
    expect(screen.getByText('complete')).toBeTruthy();
    expect(screen.getByText('20')).toBeTruthy();
    expect(screen.getByRole('region', { name: 'Headings' }).textContent).toContain('Detaljer');
    expect(screen.getByText(/Inledning/)).toBeTruthy();
    expect(screen.getByText(/cannot be used for data quality/)).toBeTruthy();
  });

  it('is explicit when a PDF has no extractable text', () => {
    render(<DocumentPanel document={{ ...BASE, kind: 'pdf', extraction: 'none', headings: [], preview: '', word_count: 0, page_count: 3, pages_with_text: 0 }} />);
    expect(screen.getByText('no text')).toBeTruthy();
    expect(screen.getByText(/OCR is not available/)).toBeTruthy();
    expect(screen.getByText('3 (0 with text)')).toBeTruthy();
  });
});
