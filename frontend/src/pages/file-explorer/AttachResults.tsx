import { CheckCircle2, CircleAlert, X } from 'lucide-react';
import { useCallback, useState } from 'react';

import type { FileGrant } from '@shared/contracts/bridge';

import { pickFiles } from '@/api/bridge';
import { endpoints } from '@/api/endpoints';
import type { ErrorBody } from '@/api/types';
import { ErrorState } from '@/components/ui';

export interface AttachOutcome {
  grant: FileGrant;
  ok: boolean;
  error?: ErrorBody & { status: number };
}

export interface AttachState {
  busy: boolean;
  pickError: (ErrorBody & { status: number }) | null;
  outcomes: AttachOutcome[];
  addFiles: () => Promise<void>;
  dismiss: () => void;
}

const ATTACH_ERROR_TEXT: Record<string, string> = {
  already_attached: 'Already attached to this project.',
  project_archived: 'The project is archived; files cannot be attached.',
};

/** files.pick → POST attach for each grant, sequentially; collects a per-file outcome. */
export function useAttachFiles(projectId: string, onAttached: () => void): AttachState {
  const [busy, setBusy] = useState(false);
  const [pickError, setPickError] = useState<AttachState['pickError']>(null);
  const [outcomes, setOutcomes] = useState<AttachOutcome[]>([]);

  const addFiles = useCallback(async () => {
    setBusy(true);
    setPickError(null);
    setOutcomes([]);
    try {
      const picked = await pickFiles({ kind: 'data', multiple: true });
      if (!picked.ok) {
        setPickError({ ...picked.error, status: picked.status });
        return;
      }
      // An empty selection means the dialog was cancelled.
      if (picked.data.length === 0) return;
      const results: AttachOutcome[] = [];
      for (const grant of picked.data) {
        const r = await endpoints.attachProjectFile(projectId, grant.grant_id);
        results.push(r.ok ? { grant, ok: true } : { grant, ok: false, error: { ...r.error, status: r.status } });
      }
      setOutcomes(results);
      if (results.some((o) => o.ok)) onAttached();
    } finally {
      setBusy(false);
    }
  }, [projectId, onAttached]);

  const dismiss = useCallback(() => {
    setPickError(null);
    setOutcomes([]);
  }, []);

  return { busy, pickError, outcomes, addFiles, dismiss };
}

export function AttachResults({ state }: { state: AttachState }) {
  if (!state.pickError && state.outcomes.length === 0) return null;
  const okCount = state.outcomes.filter((o) => o.ok).length;
  return (
    <div className="flex flex-col gap-2 border-b border-line px-3 py-2" data-testid="attach-results">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-fg">
          {state.pickError ? 'File selection failed' : `Attached ${okCount} of ${state.outcomes.length} selected file${state.outcomes.length === 1 ? '' : 's'}`}
        </span>
        <button type="button" aria-label="Dismiss attach results" className="rounded p-0.5 text-fg-muted hover:bg-surface-3" onClick={state.dismiss}>
          <X size={12} aria-hidden="true" />
        </button>
      </div>
      {state.pickError && (
        <ErrorState compact title="Could not open the file dialog" code={state.pickError.code} message={state.pickError.message} status={state.pickError.status} />
      )}
      {state.outcomes.length > 0 && (
        <ul className="flex flex-col gap-1">
          {state.outcomes.map((o) => (
            <li key={o.grant.grant_id} className="flex items-start gap-2 text-xs">
              {o.ok ? (
                <CheckCircle2 size={14} aria-hidden="true" className="mt-px shrink-0 text-success" />
              ) : (
                <CircleAlert size={14} aria-hidden="true" className="mt-px shrink-0 text-danger" />
              )}
              <span className="min-w-0">
                <span className="font-medium break-all text-fg">{o.grant.name}</span>
                {o.ok ? (
                  <span className="text-fg-muted"> attached</span>
                ) : (
                  <span className="text-fg-muted">
                    {' '}
                    — {ATTACH_ERROR_TEXT[o.error!.code] ?? o.error!.message}{' '}
                    <span className="font-mono text-[11px] text-danger">
                      {o.error!.code}
                      {o.error!.status > 0 && ` · HTTP ${o.error!.status}`}
                    </span>
                  </span>
                )}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
