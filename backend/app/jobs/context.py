"""What a running job sees: progress reporting and cooperative cancellation."""

from __future__ import annotations

import math
import threading
from collections.abc import Callable
from typing import Any


class JobCancelled(Exception):
    """Raised inside a job function to stop after a cancellation request."""


ProgressSink = Callable[[float | None, str | None], None]


class JobContext:
    """Handle passed to a job function.

    The job function must call :meth:`check_cancelled` (or :meth:`sleep`) at
    safe points. Cancellation is cooperative: a thread cannot be killed safely.
    A future subprocess runner can still enforce hard termination around the
    same interface.
    """

    def __init__(self, job_id: str, cancel_event: threading.Event, sink: ProgressSink) -> None:
        self.job_id = job_id
        self._cancel_event = cancel_event
        self._sink = sink

    @property
    def cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def check_cancelled(self) -> None:
        if self._cancel_event.is_set():
            raise JobCancelled()

    def report(self, progress: float | None = None, message: str | None = None) -> None:
        """Publish progress in [0, 1] and/or a message.

        ``None`` leaves the respective field unchanged. Out-of-range values are
        clamped, NaN is rejected, and progress never moves backwards (a lower
        value than the current one is ignored), so clients can rely on a
        monotonic progress bar.
        """
        if progress is not None:
            if not isinstance(progress, (int, float)) or math.isnan(progress):
                raise ValueError("progress must be a number in [0, 1]")
            progress = min(1.0, max(0.0, float(progress)))
        self._sink(progress, message)

    def sleep(self, seconds: float) -> None:
        """Sleep, waking immediately with JobCancelled if cancellation is requested."""
        if self._cancel_event.wait(max(0.0, seconds)):
            raise JobCancelled()


JobFn = Callable[[JobContext], Any]
