"""Diagnostic job ``system.selftest``.

It does no analytical work. It exists so that the UI and the tests can verify
progress reporting and cancellation end-to-end through the real job machinery.
"""

from __future__ import annotations

from app.jobs.context import JobContext, JobFn

SELFTEST_KIND = "system.selftest"


def make_selftest(steps: int, step_seconds: float) -> JobFn:
    def run(ctx: JobContext) -> dict[str, int]:
        ctx.report(0.0, f"Diagnostic self-test: 0/{steps} steps")
        for done in range(1, steps + 1):
            ctx.check_cancelled()
            ctx.sleep(step_seconds)
            ctx.report(done / steps, f"Diagnostic self-test: {done}/{steps} steps")
        return {"steps_completed": steps}

    return run
