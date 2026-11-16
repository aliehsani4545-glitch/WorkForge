/**
 * File-inspection jobs per file id. Thin wrapper over the shared keyed job hook.
 */
import { useCallback } from 'react';

import { endpoints } from '@/api/endpoints';
import type { Job } from '@/api/types';
import {
  JOB_POLL_MS,
  isKeyedJobActive,
  useKeyedJobs,
  type JobTitles,
  type KeyedJobError,
  type KeyedJobs,
  type KeyedJobState,
} from '@/hooks/useKeyedJobs';

export const INSPECT_POLL_MS = JOB_POLL_MS;

export type InspectJobError = KeyedJobError;
export type FileJobState = KeyedJobState;
export type InspectJobs = KeyedJobs;

export const isJobActive = isKeyedJobActive;

const INSPECT_TITLES: JobTitles = {
  lost: 'Lost track of the inspection job',
  failed: 'Inspection failed',
  startFailed: 'Could not start inspection',
  cancelFailed: 'Cancel request failed',
};

/** `onFinished` runs once per job when it reaches a terminal status. */
export function useInspectJobs(projectId: string, onFinished: (fileId: string, job: Job) => void): InspectJobs {
  const startJob = useCallback((fileId: string) => endpoints.inspectProjectFile(projectId, fileId), [projectId]);
  return useKeyedJobs(startJob, onFinished, INSPECT_TITLES);
}
