"""JobManager unit and property tests."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from app.core.errors import NotFoundError, WorkForgeError
from app.jobs.context import JobCancelled, JobContext
from app.jobs.manager import JobManager, JobsUnavailable
from app.models.common import TERMINAL_JOB_STATUSES, Job, JobStatus

TIMEOUT = 10.0


def wait_for(mgr: JobManager, job_id: str, pred: Callable[[Job], bool] = lambda j:
             j.status in TERMINAL_JOB_STATUSES) -> Job:
    deadline = time.monotonic() + TIMEOUT
    while time.monotonic() < deadline:
        job = mgr.get(job_id)
        if pred(job):
            return job
        time.sleep(0.005)
    raise AssertionError(f"timed out waiting for job {job_id}: {mgr.get(job_id)}")


@pytest.fixture()
def mgr() -> Iterator[JobManager]:
    m = JobManager(max_workers=2)
    yield m
    m.shutdown(timeout=2)


def test_success_with_result_and_progress(mgr):
    def fn(ctx: JobContext) -> dict:
        ctx.report(0.5, "half")
        return {"answer": 42}

    job = mgr.submit("test.ok", fn, project_id="prj_0123456789abcdef")
    assert job.status in (JobStatus.queued, JobStatus.running, JobStatus.succeeded)
    assert job.id.startswith("job_")
    done = wait_for(mgr, job.id)
    assert done.status == JobStatus.succeeded
    assert done.result == {"answer": 42} and done.progress == 1.0 and done.message == "half"
    assert done.created_at <= done.started_at <= done.finished_at
    assert done.error is None
    assert [j.id for j in mgr.list(project_id="prj_0123456789abcdef")] == [job.id]
    assert mgr.list(project_id="prj_ffffffffffffffff") == []


def test_workforge_error_keeps_code(mgr):
    def fn(ctx: JobContext) -> None:
        raise WorkForgeError("bad input", code="bad_sheet", details={"sheet": "S1"})

    done = wait_for(mgr, mgr.submit("test.fail", fn).id)
    assert done.status == JobStatus.failed
    assert done.error is not None
    assert (done.error.code, done.error.message, done.error.details) == (
        "bad_sheet", "bad input", {"sheet": "S1"})


def test_unexpected_error_hides_internals(mgr):
    def fn(ctx: JobContext) -> None:
        raise RuntimeError("secret C:\\Users\\x stack detail")

    done = wait_for(mgr, mgr.submit("test.crash", fn).id)
    assert done.status == JobStatus.failed and done.error is not None
    assert done.error.code == "internal_error"
    assert done.error.details == {"type": "RuntimeError"}
    dumped = done.model_dump_json()
    assert "secret" not in dumped and "Traceback" not in dumped


def test_non_serializable_result_fails(mgr):
    done = wait_for(mgr, mgr.submit("test.obj", lambda ctx: object()).id)
    assert done.status == JobStatus.failed and done.error is not None
    assert done.error.code == "result_not_serializable"


def test_cancel_queued_job_is_immediate_and_never_runs():
    m = JobManager(max_workers=1)
    release = threading.Event()
    ran: list[str] = []
    try:
        blocker = m.submit("test.block", lambda ctx: release.wait(TIMEOUT) and None)
        wait_for(m, blocker.id, lambda j: j.status == JobStatus.running)
        queued = m.submit("test.queued", lambda ctx: ran.append("ran"))
        assert m.get(queued.id).status == JobStatus.queued
        cancelled = m.cancel(queued.id)
        assert cancelled.status == JobStatus.cancelled
        assert cancelled.cancel_requested and cancelled.finished_at is not None
        release.set()
        assert wait_for(m, blocker.id).status == JobStatus.succeeded
        assert m.get(queued.id).status == JobStatus.cancelled
        assert ran == []
    finally:
        release.set()
        m.shutdown(timeout=2)


def test_cancel_running_job(mgr):
    started = threading.Event()

    def fn(ctx: JobContext) -> None:
        started.set()
        while True:
            ctx.sleep(5)  # wakes immediately on cancel

    job = mgr.submit("test.loop", fn)
    assert started.wait(TIMEOUT)
    snap = mgr.cancel(job.id)
    assert snap.cancel_requested is True
    assert snap.status in (JobStatus.running, JobStatus.cancelled)
    done = wait_for(mgr, job.id)
    assert done.status == JobStatus.cancelled and done.error is None
    # Cancelling a terminal job is idempotent.
    assert mgr.cancel(job.id).status == JobStatus.cancelled


def test_check_cancelled_raises(mgr):
    gate = threading.Event()
    started = threading.Event()

    def fn(ctx: JobContext) -> str:
        started.set()
        gate.wait(TIMEOUT)
        assert ctx.cancelled
        ctx.check_cancelled()
        return "unreachable"

    job = mgr.submit("test.check", fn)
    assert started.wait(TIMEOUT)
    mgr.cancel(job.id)
    gate.set()
    assert wait_for(mgr, job.id).status == JobStatus.cancelled


def test_progress_monotonic_and_clamped(mgr):
    seen: list[float | None] = []

    def fn(ctx: JobContext) -> None:
        for p in (0.1, 0.5, 0.3, 1.7, -2.0, 0.9):
            ctx.report(p)
            seen.append(mgr.get(ctx.job_id).progress)
        with pytest.raises(ValueError):
            ctx.report(float("nan"))

    assert wait_for(mgr, mgr.submit("test.progress", fn).id).status == JobStatus.succeeded
    assert seen == [0.1, 0.5, 0.5, 1.0, 1.0, 1.0]


def test_unknown_job_404(mgr):
    with pytest.raises(NotFoundError):
        mgr.get("job_missing")
    with pytest.raises(NotFoundError):
        mgr.cancel("job_missing")


def test_finished_jobs_evicted_beyond_cap():
    m = JobManager(max_workers=1, max_jobs=3)
    try:
        ids = []
        for i in range(5):
            job = m.submit("test.n", lambda ctx, i=i: i)
            wait_for(m, job.id)
            ids.append(job.id)
        assert [j.id for j in m.list(limit=50)] == list(reversed(ids))[:3]
        with pytest.raises(NotFoundError):
            m.get(ids[0])
    finally:
        m.shutdown(timeout=2)


def test_list_newest_first_with_limit(mgr):
    ids = [mgr.submit("test.n", lambda ctx: None).id for _ in range(4)]
    assert [j.id for j in mgr.list(limit=2)] == [ids[3], ids[2]]


def test_shutdown_cancels_and_does_not_block():
    m = JobManager(max_workers=1)
    started = threading.Event()

    def loop(ctx: JobContext) -> None:
        started.set()
        while True:
            ctx.sleep(5)

    running = m.submit("test.loop", loop)
    assert started.wait(TIMEOUT)
    queued = m.submit("test.queued", lambda ctx: None)
    t0 = time.monotonic()
    m.shutdown(timeout=5)
    assert time.monotonic() - t0 < 4
    assert m.get(queued.id).status == JobStatus.cancelled
    assert wait_for(m, running.id).status == JobStatus.cancelled
    with pytest.raises(JobsUnavailable):
        m.submit("test.late", lambda ctx: None)


# ---------------------------------------------------------------- property tests
# Reachability between two observed snapshots (polling may skip intermediate states).
# Terminal states are absorbing, and nothing ever returns to queued.
_VALID_NEXT = {
    JobStatus.queued: set(JobStatus),
    JobStatus.running: {JobStatus.running, *TERMINAL_JOB_STATUSES},
    JobStatus.succeeded: {JobStatus.succeeded},
    JobStatus.failed: {JobStatus.failed},
    JobStatus.cancelled: {JobStatus.cancelled},
}

progress_values = st.lists(
    st.one_of(st.floats(min_value=-5, max_value=5, allow_nan=False), st.none()), max_size=15)


@settings(max_examples=40, deadline=None, database=None,
          suppress_health_check=[HealthCheck.too_slow])
@given(values=progress_values, outcome=st.sampled_from(["return", "raise", "cancel"]))
def test_property_progress_and_transitions(values: list[float | None], outcome: str) -> None:
    m = JobManager(max_workers=1)
    observed: list[Job] = []
    try:
        def fn(ctx: JobContext) -> int:
            for v in values:
                ctx.report(v, "step")
                observed.append(m.get(ctx.job_id))
            if outcome == "raise":
                raise ValueError("boom")
            if outcome == "cancel":
                raise JobCancelled()
            return len(values)

        job = m.submit("test.prop", fn)
        observed.insert(0, job)
        final = wait_for(m, job.id)
        observed.append(final)
    finally:
        m.shutdown(timeout=2)

    expected = {"return": JobStatus.succeeded, "raise": JobStatus.failed,
                "cancel": JobStatus.cancelled}[outcome]
    assert final.status == expected
    for prev, nxt in zip(observed, observed[1:]):
        assert nxt.status in _VALID_NEXT[prev.status]
    progresses = [j.progress for j in observed if j.progress is not None]
    assert all(0.0 <= p <= 1.0 for p in progresses)
    assert progresses == sorted(progresses)
    if expected == JobStatus.succeeded:
        assert final.progress == 1.0 and final.result == len(values)
    else:
        assert final.result is None
