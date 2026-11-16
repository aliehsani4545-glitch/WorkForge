"""In-process job manager on a bounded thread pool.

Interface contract (:class:`JobRunner`)
---------------------------------------
Callers (routers and engines) depend only on ``submit / get / list / cancel /
shutdown`` and on the :class:`~app.jobs.context.JobContext` that a job
function receives. None of these expose threads or futures. A future
``SubprocessJobRunner`` can implement the same protocol for heavy solvers: it
would pickle a job spec rather than a closure, relay ``report`` calls over a
pipe, and enforce cancellation by terminating the child after a grace period.
Routers would not change.

Semantics
---------
* ``queued -> running -> succeeded | failed | cancelled``. A queued job can also
  go straight to ``cancelled``.
* Cancelling a queued job cancels it immediately. The worker re-checks the
  status under the lock before it starts, so a job that loses the race with
  ``cancel`` never runs.
* Cancelling a running job sets ``cancel_requested``. The job ends as
  ``cancelled`` when it next calls ``check_cancelled()`` or ``sleep()``. A job
  that finishes without checking ends as ``succeeded``; its work is done.
* A failure is captured as an ErrorBody. A ``WorkForgeError`` keeps its code;
  any other exception becomes ``internal_error`` with only the exception type
  in its details. Tracebacks go to the log, never to the API.
* Results must be JSON-serialisable. A job returning anything else fails with
  ``result_not_serializable``.
* Finished jobs stay in memory up to ``max_jobs``. When the cap is exceeded the
  oldest terminal jobs are evicted. Active jobs are never evicted.
"""

from __future__ import annotations

import json
import logging
import threading
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.core.errors import NotFoundError, WorkForgeError
from app.jobs.context import JobCancelled, JobContext, JobFn
from app.models.common import TERMINAL_JOB_STATUSES, ErrorBody, Job, JobStatus
from app.storage.ids import new_job_id
from app.storage.timeutil import utcnow

log = logging.getLogger("workforge.jobs")

DEFAULT_WORKERS = 4
DEFAULT_MAX_JOBS = 500


class JobRunner(Protocol):
    def submit(self, kind: str, fn: JobFn, project_id: str | None = None) -> Job: ...
    def get(self, job_id: str) -> Job: ...
    def list(self, project_id: str | None = None, limit: int = 50) -> list[Job]: ...
    def cancel(self, job_id: str) -> Job: ...
    def shutdown(self, timeout: float = 5.0) -> None: ...


class JobsUnavailable(WorkForgeError):
    status_code = 503
    code = "jobs_unavailable"


@dataclass
class _Record:
    job: Job
    cancel_event: threading.Event = field(default_factory=threading.Event)
    future: Future[None] | None = None


def _json_safe(value: Any) -> Any:
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return repr(value)


class JobManager:
    """Thread-pool implementation of :class:`JobRunner`.

    One lock guards all records. Every mutation and every snapshot happens
    under it, and callers only ever receive copies (``model_copy``).
    """

    def __init__(self, max_workers: int = DEFAULT_WORKERS, max_jobs: int = DEFAULT_MAX_JOBS) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="wf-job")
        self._max_jobs = max_jobs
        self._lock = threading.Lock()
        self._records: OrderedDict[str, _Record] = OrderedDict()  # insertion order == submission order
        self._closed = False

    # ------------------------------------------------------------- public API
    def submit(self, kind: str, fn: JobFn, project_id: str | None = None) -> Job:
        job = Job(id=new_job_id(), kind=kind, project_id=project_id, status=JobStatus.queued,
                  created_at=utcnow())
        record = _Record(job=job)
        with self._lock:
            if self._closed:
                raise JobsUnavailable("The job manager is shutting down")
            self._records[job.id] = record
            # Submitted under the lock so the record and its future are published together.
            record.future = self._executor.submit(self._run, record, fn)
            self._evict_locked()
            return job.model_copy()

    def get(self, job_id: str) -> Job:
        with self._lock:
            return self._record_locked(job_id).job.model_copy()

    def list(self, project_id: str | None = None, limit: int = 50) -> list[Job]:
        """Newest first. Submission order is used, not ``created_at``, because
        the Windows clock can give consecutive jobs identical timestamps."""
        limit = max(1, int(limit))
        out: list[Job] = []
        with self._lock:
            for record in reversed(self._records.values()):
                if project_id is None or record.job.project_id == project_id:
                    out.append(record.job.model_copy())
                    if len(out) >= limit:
                        break
        return out

    def cancel(self, job_id: str) -> Job:
        with self._lock:
            record = self._record_locked(job_id)
            job = record.job
            if job.status == JobStatus.queued:
                job.cancel_requested = True
                record.cancel_event.set()
                self._finish_locked(record, JobStatus.cancelled)
                if record.future is not None:
                    record.future.cancel()  # best effort; _run re-checks the status anyway
            elif job.status == JobStatus.running:
                job.cancel_requested = True
                record.cancel_event.set()
            # Terminal jobs are returned unchanged: cancel is idempotent.
            return job.model_copy()

    def shutdown(self, timeout: float = 5.0) -> None:
        """Cancel queued jobs, ask running jobs to stop, and wait at most ``timeout`` seconds.

        Never blocks indefinitely. A job that ignores cancellation is left
        running in its (non-daemon) worker thread. The server process ends with
        ``os._exit`` after uvicorn shuts down, so such a thread cannot hold the
        process open.
        """
        with self._lock:
            if self._closed:
                return
            self._closed = True
            running: list[Future[None]] = []
            for record in self._records.values():
                if record.job.status == JobStatus.queued:
                    record.job.cancel_requested = True
                    self._finish_locked(record, JobStatus.cancelled)
                    record.cancel_event.set()
                elif record.job.status == JobStatus.running:
                    record.job.cancel_requested = True
                    record.cancel_event.set()
                    if record.future is not None:
                        running.append(record.future)
        self._executor.shutdown(wait=False, cancel_futures=True)
        if running:
            _, pending = wait(running, timeout=timeout)
            if pending:
                log.warning("%d job(s) did not stop within %.1fs of shutdown", len(pending), timeout)

    # ------------------------------------------------------------- worker side
    def _run(self, record: _Record, fn: JobFn) -> None:
        with self._lock:
            if record.job.status != JobStatus.queued:  # cancelled before it could start
                return
            record.job.status = JobStatus.running
            record.job.started_at = utcnow()
        ctx = JobContext(record.job.id, record.cancel_event,
                         lambda p, m: self._on_progress(record, p, m))
        try:
            result = fn(ctx)
        except JobCancelled:
            self._finish(record, JobStatus.cancelled)
            return
        except WorkForgeError as exc:
            self._finish(record, JobStatus.failed, error=ErrorBody(
                code=exc.code, message=exc.message, details=_json_safe(exc.details)))
            return
        except Exception as exc:
            self._fail_internal(record, exc)
            return
        try:
            json.dumps(result)
        except (TypeError, ValueError):
            self._finish(record, JobStatus.failed, error=ErrorBody(
                code="result_not_serializable", message="Job result is not JSON-serializable",
                details={"type": type(result).__name__}))
            return
        self._finish(record, JobStatus.succeeded, result=result)

    def _fail_internal(self, record: _Record, exc: Exception) -> None:
        log.exception("Job %s (%s) failed", record.job.id, record.job.kind, exc_info=exc)
        self._finish(record, JobStatus.failed, error=ErrorBody(
            code="internal_error", message="The job failed with an unexpected error",
            details={"type": type(exc).__name__}))

    def _on_progress(self, record: _Record, progress: float | None, message: str | None) -> None:
        with self._lock:
            job = record.job
            if job.status != JobStatus.running:
                return
            if progress is not None:
                job.progress = max(job.progress or 0.0, progress)
            if message is not None:
                job.message = message

    def _finish(self, record: _Record, status: JobStatus, *, result: Any = None,
                error: ErrorBody | None = None) -> None:
        with self._lock:
            self._finish_locked(record, status, result=result, error=error)

    # ------------------------------------------------------------- lock-held helpers
    @staticmethod
    def _finish_locked(record: _Record, status: JobStatus, *, result: Any = None,
                       error: ErrorBody | None = None) -> None:
        job = record.job
        if job.status in TERMINAL_JOB_STATUSES:
            return
        job.status = status
        job.finished_at = utcnow()
        job.result = result
        job.error = error
        if status == JobStatus.succeeded:
            job.progress = 1.0

    def _record_locked(self, job_id: str) -> _Record:
        record = self._records.get(job_id)
        if record is None:
            raise NotFoundError("Job not found")
        return record

    def _evict_locked(self) -> None:
        excess = len(self._records) - self._max_jobs
        if excess <= 0:
            return
        victims = [jid for jid, r in self._records.items()
                   if r.job.status in TERMINAL_JOB_STATUSES][:excess]
        for jid in victims:
            del self._records[jid]
