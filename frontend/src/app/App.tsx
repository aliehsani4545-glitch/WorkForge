import { useEffect, useState } from 'react';

import type { BackendStatus } from '@shared/contracts/bridge';
import { api, getBridge, hasBridge } from '@/api/bridge';

interface Health { status: string; version: string; pid: number; uptime_seconds: number }

/** Phase 0 bootstrap view: proves the renderer -> main -> backend round trip. */
export function App() {
  const [status, setStatus] = useState<BackendStatus>({ state: 'starting' });
  const [health, setHealth] = useState<Health | null>(null);

  useEffect(() => {
    if (!hasBridge()) {
      setStatus({ state: 'error', message: 'Not running inside WorkForge desktop' });
      return;
    }
    const bridge = getBridge();
    void bridge.backend.getStatus().then(setStatus);
    return bridge.backend.onStatus(setStatus);
  }, []);

  useEffect(() => {
    if (status.state !== 'ready') return;
    void api<Health>('GET', '/api/v1/system/health').then((r) => setHealth(r.ok ? r.data : null));
  }, [status.state]);

  return (
    <main className="p-6 font-sans">
      <h1 className="text-xl font-semibold">Ultimate WorkForge</h1>
      <p data-testid="backend-state">Backend: {status.state}</p>
      {health && <p data-testid="backend-health">Health: {health.status} (v{health.version}, pid {health.pid})</p>}
      {status.message && <pre>{status.message}</pre>}
    </main>
  );
}
