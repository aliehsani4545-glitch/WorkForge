"""Conversion of arbitrary cell values into strictly JSON-safe Python values.

The result of :func:`to_json_safe` survives ``json.dumps(value, allow_nan=False)``
without a ``default=`` hook. Rules:

* ``None``, ``bool``, ``int`` and ``str`` pass through.
* Finite floats pass through; NaN and +/-inf become ``None`` (the column profile
  still counts them as float values, see :mod:`.profiling`).
* ``datetime``/``date``/``time`` become ISO 8601 strings.
* ``timedelta`` becomes an ISO 8601 duration string (``PT<seconds>S``, with a
  leading ``-`` for negative durations).
* ``Decimal`` becomes a ``float`` when the float round-trips to the same decimal
  value, otherwise its exact string form (so no precision is silently lost).
* ``bytes``/``bytearray``/``memoryview`` become ``'<binary N bytes>'``.
* Lists/tuples and dicts are converted recursively (dict keys become strings).
* Anything else becomes ``str(value)``.
"""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any


def format_duration(td: timedelta) -> str:
    """Return an ISO 8601 duration string such as ``PT90.5S`` or ``-PT3600S``."""
    total = td.total_seconds()
    sign = "-" if total < 0 else ""
    total = abs(total)
    text = f"{int(total)}" if float(total).is_integer() else repr(total)
    return f"{sign}PT{text}S"


def to_json_safe(value: Any) -> Any:
    """Convert ``value`` to a JSON-serializable equivalent (see module docstring)."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return format_duration(value)
    if isinstance(value, Decimal):
        if not value.is_finite():
            return None
        as_float = float(value)
        if math.isfinite(as_float) and Decimal(repr(as_float)) == value:
            return as_float
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"<binary {len(bytes(value))} bytes>"
    if isinstance(value, dict):
        return {str(k): to_json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_json_safe(v) for v in value]
    # numpy scalars and other exotic objects
    item = getattr(value, "item", None)
    if callable(item):
        try:
            return to_json_safe(item())
        except Exception:  # pragma: no cover - defensive
            pass
    return str(value)
