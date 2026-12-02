/** Project risk register endpoint (read-only). */
import { call } from './endpoints';
import { apiPath, seg } from './paths';
import type { RiskRegister, RiskSeverity, RiskSource } from './riskRegisterTypes';

export const riskRegisterApi = {
  get: (projectId: string, opts: { minSeverity?: RiskSeverity; source?: RiskSource } = {}) =>
    call<RiskRegister>('GET', apiPath(`/projects/${seg(projectId)}/risk-register`, {
      min_severity: opts.minSeverity, source: opts.source,
    })),
};
