/**
 * Test-only Review Center fixtures shaped like backend/app/models/reviews.py.
 * Never imported by application code.
 */
import type {
  Finding,
  FindingDetail,
  Job,
  MethodDescriptor,
  ReviewExportPreview,
  ReviewExportRecord,
  ReviewHistoryEvent,
  ReviewImport,
  ReviewImportDetail,
  VerificationRecord,
} from '@/api/types';

import { PROJECT } from './fileFixtures';

export const PRIVACY_NOTICE =
  'This package includes source file metadata, workbook structure, column names and types, the formula inventory, rule definitions and aggregate rule results, and findings.\n' +
  'Anonymisation does not guarantee privacy: equal values receive equal pseudonyms within this export.';

export function preview(over: Partial<ReviewExportPreview> = {}): ReviewExportPreview {
  return {
    mode: 'metadata_only',
    included: ['Source file metadata for 1 file(s): data.csv'],
    excluded: ['Data extracts (row-level data)'],
    privacy_notice: PRIVACY_NOTICE,
    estimated_size_bytes: 42_000,
    ...over,
  };
}

export function exportRecord(over: Partial<ReviewExportRecord> = {}): ReviewExportRecord {
  return {
    review_id: 'REV-20261116-abcdef01',
    project_id: PROJECT.id,
    round: 1,
    created_at: '2026-11-16T10:00:00Z',
    mode: 'metadata_only',
    format: 'zip',
    file_name: 'REV-20261116-abcdef01.zip',
    sha256: 'a'.repeat(64),
    size_bytes: 41_000,
    document_type: 'review_package',
    related_import_id: null,
    source_file_ids: ['pfl_0000000000000001'],
    source_hashes: {},
    included: [],
    excluded: [],
    ...over,
  };
}

export function reviewImport(over: Partial<ReviewImport> = {}): ReviewImport {
  return {
    import_id: 'imp_0001',
    project_id: PROJECT.id,
    review_id: 'REV-20261116-abcdef01',
    linked_export: true,
    reviewer_provider: 'anthropic',
    reviewer: { name: 'Claude' },
    round: 2,
    protocol_version: '1.0',
    imported_at: '2026-11-16T11:00:00Z',
    raw_sha256: 'b'.repeat(64),
    raw_file_name: 'review.json',
    finding_count: 3,
    rejected_findings: [],
    warnings: [],
    project_mismatch_accepted: false,
    has_markdown_report: false,
    ...over,
  };
}

export function reviewImportDetail(over: Partial<ReviewImportDetail> = {}): ReviewImportDetail {
  return { ...reviewImport(), kind: 'structured', linked_export_id: 'REV-20261116-abcdef01', markdown_text: null, ignored_members: [], ...over };
}

export function finding(over: Partial<Finding> = {}): Finding {
  return {
    id: 'fnd_0001',
    import_id: 'imp_0001',
    finding_id: 'F001',
    origin: 'external',
    reviewer_provider: 'anthropic',
    round: 2,
    category: 'data_quality',
    severity: 'high',
    finding_type: 'issue',
    confidence: 'medium',
    claim: 'Column Hours has duplicates',
    location: { source_id: 'pfl_0000000000000001', table: 'data' },
    evidence: ['rows 3 and 7'],
    reasoning: 'Looked at the extract',
    suggested_method: null,
    suggested_parameters: {},
    requires_human_review: false,
    independently_verifiable: true,
    raw: { finding_id: 'F001' },
    current_status: 'PENDING',
    latest_verification_id: null,
    ...over,
  };
}

export function verification(over: Partial<VerificationRecord> = {}): VerificationRecord {
  return {
    verification_id: 'ver_0001',
    finding_key: 'fnd_0001',
    finding_id: 'F001',
    method_id: 'duplicate_records',
    method_version: '1.0',
    parameters: { file_id: 'pfl_0000000000000001', table_id: 'data' },
    tested_proposition: 'Rows are duplicated on all columns',
    status: 'CONFIRMED',
    status_reason: '2 duplicate groups found',
    criteria: { min_groups: 1 },
    evidence: [{ description: 'Group 1: rows 3, 7', location: null, values: null }],
    calculation_details: { groups: 2 },
    data_references: [],
    limitations: ['Null equals null'],
    additional_requirements: [],
    decided_by: 'system',
    created_at: '2026-11-16T12:00:00Z',
    ...over,
  };
}

export function findingDetail(f: Finding, verifications: VerificationRecord[] = []): FindingDetail {
  return { finding: f, verifications, decisions: [] };
}

export const METHOD_WITH_SCHEMA: MethodDescriptor = {
  method_id: 'workload_distribution',
  version: '1.0',
  title: 'Workload distribution',
  description: 'Aggregates a value column per entity.',
  parameters_schema: {
    type: 'object',
    additionalProperties: false,
    properties: {
      file_id: { type: 'string', minLength: 1 },
      table_id: { type: 'string', minLength: 1 },
      aggregate: { enum: ['sum', 'count', 'mean'], default: 'sum' },
      cv_threshold: { type: 'number', exclusiveMinimum: 0 },
      min_neighbors: { type: 'integer', minimum: 1 },
      allow_touching: { type: 'boolean', default: true },
      id_columns: { type: 'array', items: { type: 'string' } },
    },
    required: ['file_id', 'table_id'],
  },
  applicable_categories: ['workload_distribution'],
  status: 'available',
};

export const PLANNED_METHOD: MethodDescriptor = { ...METHOD_WITH_SCHEMA, method_id: 'future_method', title: 'Future method', status: 'planned' };

export function history(): ReviewHistoryEvent[] {
  return [
    { type: 'verification_response', id: 'VRS-1', round: 3, created_at: '2026-11-16T13:00:00Z', summary: { file_name: 'VRS-1.zip', format: 'zip', related_import_id: 'imp_0001', source_count: 1 } },
    { type: 'export', id: 'REV-1', round: 1, created_at: '2026-11-16T10:00:00Z', summary: { file_name: 'REV-1.zip', format: 'zip', related_import_id: null, source_count: 1 } },
    { type: 'import', id: 'imp_0001', round: 2, created_at: '2026-11-16T11:00:00Z', summary: { review_id: 'REV-1', reviewer_provider: 'anthropic', kind: 'structured', finding_count: 3, rejected_count: 0, warning_count: 0 } },
    { type: 'verification', id: 'ver_1', round: 2, created_at: '2026-11-16T12:00:00Z', summary: { finding_id: 'F001', status: 'CONFIRMED', method_id: 'duplicate_records', decided_by: 'system' } },
  ];
}

export function job(over: Partial<Job> = {}): Job {
  return {
    id: 'job_1',
    kind: 'review.export',
    project_id: PROJECT.id,
    status: 'succeeded',
    progress: 1,
    message: null,
    created_at: '2026-11-16T10:00:00Z',
    started_at: '2026-11-16T10:00:00Z',
    finished_at: '2026-11-16T10:00:01Z',
    cancel_requested: false,
    result: null,
    error: null,
    ...over,
  };
}
