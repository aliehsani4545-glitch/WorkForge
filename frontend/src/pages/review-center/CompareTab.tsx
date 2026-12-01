import { GitCompare } from 'lucide-react';
import { useState } from 'react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { FindingPair, FindingRef, ReviewComparison } from '@/api/types';
import { QueryView } from '@/components/QueryView';
import { Badge, EmptyState, ErrorState, LoadingState, Panel, Select, type BadgeTone } from '@/components/ui';

import { useReviewCenter } from './ReviewCenterProjectView';
import { StatusBadge, StringList } from './shared';

const PAIR: Record<FindingPair['status'], { tone: BadgeTone; label: string }> = {
  agreement: { tone: 'success', label: 'agreement' },
  conflict: { tone: 'danger', label: 'conflict' },
  severity_differs: { tone: 'warning', label: 'severity differs' },
  unresolved: { tone: 'neutral', label: 'unresolved' },
};
const BASIS: Record<FindingPair['basis'], string> = {
  same_location: 'same location',
  same_method: 'same verification method',
  similar_wording: 'similar wording (heuristic)',
};

function Ref({ f }: { f: FindingRef }) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="font-mono text-[11px] text-fg-subtle">{f.finding_id}</span>
        {f.severity && <Badge tone="neutral">{f.severity}</Badge>}
        <StatusBadge status={f.status} />
      </div>
      {/* Reviewer text is untrusted: plain text only. */}
      <p className="text-xs break-words whitespace-pre-wrap">{f.claim}</p>
    </div>
  );
}

function Result({ data }: { data: ReviewComparison }) {
  const c = data.counts;
  return (
    <div className="flex flex-col gap-4" data-testid="review-comparison">
      <p className="text-xs text-fg-muted">
        {c.pairs ?? 0} paired · {c.agreement ?? 0} agreement · {c.conflict ?? 0} conflict · {c.severity_differs ?? 0} severity differs · {c.unresolved ?? 0} unresolved ·{' '}
        {c.only_in_a ?? 0} only in A · {c.only_in_b ?? 0} only in B
      </p>
      {data.pairs.length > 0 && (
        <section aria-label="Paired findings" className="flex flex-col gap-2">
          {data.pairs.map((p) => (
            <div key={`${p.a.key}-${p.b.key}`} className="rounded-md border border-line p-2">
              <div className="mb-2 flex flex-wrap items-center gap-2 text-xs">
                <Badge tone={PAIR[p.status].tone}>{PAIR[p.status].label}</Badge>
                <span className="text-fg-subtle">
                  matched by {BASIS[p.basis]}
                  {p.similarity != null ? ` (${Math.round(p.similarity * 100)}% word overlap)` : ''}
                </span>
              </div>
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                <Ref f={p.a} />
                <Ref f={p.b} />
              </div>
              <p className="mt-2 text-[11px] text-fg-muted">{p.explanation}</p>
            </div>
          ))}
        </section>
      )}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        {(['a', 'b'] as const).map((side) => {
          const list = side === 'a' ? data.only_in_a : data.only_in_b;
          return (
            <section key={side} aria-label={`Only in ${side.toUpperCase()}`} className="flex flex-col gap-2">
              <h3 className="text-xs font-semibold text-fg-muted">Only in {side.toUpperCase()} ({list.length})</h3>
              {list.length === 0 ? <p className="text-xs text-fg-subtle">None</p> : list.map((f) => <Ref key={f.key} f={f} />)}
            </section>
          );
        })}
      </div>
      <section aria-label="Limitations">
        <h3 className="mb-1 text-xs font-semibold text-fg-muted">Limitations</h3>
        <StringList items={data.limitations} />
      </section>
    </div>
  );
}

function Comparison({ a, b }: { a: string; b: string }) {
  const { project, revision } = useReviewCenter();
  const cmp = useBackendApi(() => endpoints.compareReviews(project.id, a, b), [project.id, a, b, revision]);
  if (cmp.error) return <ErrorState compact title="Could not compare the reviews" code={cmp.error.code} message={cmp.error.message} status={cmp.errorStatus} onRetry={cmp.refetch} />;
  if (!cmp.data || cmp.data.import_a !== a || cmp.data.import_b !== b) return <LoadingState label="Comparing…" />;
  return <Result data={cmp.data} />;
}

/** Two alternative analyses (e.g. two Claude conversations about the same export) side by side. Pairing is
 *  rule-based; agreement or conflict comes only from WorkForge's own verification. */
export function CompareTab() {
  const { project, revision } = useReviewCenter();
  const imports = useBackendApi(() => endpoints.listReviewImports(project.id), [project.id, revision]);
  const [a, setA] = useState('');
  const [b, setB] = useState('');
  return (
    <Panel title="Compare reviews" subtitle="Pairs the findings of two imported reviews. WorkForge does not judge which reviewer is right; only its own verification decides agreement or conflict.">
      <QueryView state={imports} resource="imports" compact>
        {(list) => {
          if (list.length < 2) return <EmptyState compact icon={GitCompare} title="Import two reviews to compare them" description="For example two separate analyses of the same export." />;
          const opts = list.map((i) => ({ value: i.import_id, label: `${i.review_id} · ${i.reviewer_provider} · round ${i.round} · ${i.finding_count} findings` }));
          const ca = list.some((i) => i.import_id === a) ? a : list[0]!.import_id;
          const cb = list.some((i) => i.import_id === b && b !== ca) ? b : list.find((i) => i.import_id !== ca)!.import_id;
          return (
            <div className="flex flex-col gap-3">
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                <Select label="Review A" value={ca} onChange={setA} options={opts} />
                <Select label="Review B" value={cb} onChange={setB} options={opts.filter((o) => o.value !== ca)} />
              </div>
              <Comparison key={`${ca}-${cb}`} a={ca} b={cb} />
            </div>
          );
        }}
      </QueryView>
    </Panel>
  );
}
