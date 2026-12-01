"""Suggest what a schedule cell value means. Suggestions only: the user decides every value.

The vocabulary is a small, explicit list (Swedish and English). Anything not recognised is
``unknown`` with confidence 0, and every suggestion below 0.9 confidence must be confirmed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CONFIRM_BELOW = 0.9

_TIME = r"(\d{1,2})(?:[:.](\d{2}))?"
_RANGE = re.compile(rf"^(?P<name>[^\d]*?)\s*{_TIME}\s*[-–—]\s*{_TIME}\s*$")
_RANGE4 = re.compile(r"^(?P<name>[^\d]*?)\s*(\d{2})(\d{2})\s*[-–—]\s*(\d{2})(\d{2})\s*$")

# exact (case-insensitive) words -> (kind, confidence, shift name)
_WORDS: dict[str, tuple[str, float, str | None]] = {}


def _add(kind: str, conf: float, words: str, name: str | None = None) -> None:
    for w in words.split("|"):
        _WORDS[w] = (kind, conf, name)


_add("absence", 0.85, "semester|sjuk|sjukdom|sjukskriven|vab|föräldraledig|föräldraledighet|tjänstledig|"
                      "permission|vacation|holiday|sick|sick leave|annual leave|parental leave|leave|frånvaro|absent")
_add("absence", 0.6, "sem|fl|tjl|föl|pl|al|sl|perm|abs|kompledig|komp|utb|utbildning|kurs|training")
_add("off", 0.7, "ledig|fri|ledigt|off|free|day off|rest|vila")
_add("off", 0.5, "l|x|-|–|0|f")
_add("shift", 0.6, "dag|day", "Day")
_add("shift", 0.6, "kväll|evening", "Evening")
_add("shift", 0.6, "natt|night", "Night")
_add("shift", 0.5, "morgon|early|tidig|fm", "Early")
_add("shift", 0.5, "sen|late|em", "Late")
_add("shift", 0.4, "d", "Day")
_add("shift", 0.4, "k|e", "Evening")
_add("shift", 0.4, "n", "Night")
_add("shift", 0.4, "a", "A")
_add("shift", 0.4, "b", "B")
_add("shift", 0.4, "c", "C")


@dataclass(frozen=True)
class Suggestion:
    kind: str
    confidence: float
    reason: str
    shift_name: str | None = None
    start: str | None = None
    end: str | None = None

    @property
    def needs_confirmation(self) -> bool:
        return self.kind == "unknown" or self.confidence < CONFIRM_BELOW


def _clock(h: str, m: str | None) -> str | None:
    hour, minute = int(h), int(m or 0)
    if hour == 24 and minute == 0:
        hour = 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return f"{hour:02d}:{minute:02d}"


def parse_time_range(value: str) -> tuple[str, str, str] | None:
    """``'07-15:30'`` / ``'D 07:00-15:30'`` / ``'0700-1530'`` -> (name, start, end)."""
    m = _RANGE4.match(value) or _RANGE.match(value)
    if not m:
        return None
    g = m.groups()
    start, end = _clock(g[1], g[2]), _clock(g[3], g[4])
    if start is None or end is None or start == end:
        return None
    return m.group("name").strip(" :-"), start, end


def suggest(value: str, person_labels: set[str]) -> Suggestion:
    text = value.strip()
    low = text.lower()
    if low in person_labels:
        return Suggestion("unknown", 0.0, "The value equals a person's label: the cells may name people, "
                                          "not shifts")
    rng = parse_time_range(text)
    if rng is not None:
        name, start, end = rng
        label = name or f"{start}-{end}"
        return Suggestion("shift", 0.9, f"Time range {start}-{end}", shift_name=label, start=start, end=end)
    if low in _WORDS:
        kind, conf, name = _WORDS[low]
        why = {"absence": "Recognised absence word", "off": "Recognised day-off word",
               "shift": "Recognised shift word (no times in the cell)"}[kind]
        if conf < 0.6:
            why += "; short codes are ambiguous"
        return Suggestion(kind, conf, why, shift_name=name if kind == "shift" else None)
    if re.fullmatch(r"\d+(?:[.,]\d+)?", text):
        return Suggestion("unknown", 0.0, "A number: possibly hours or a count, not a shift code")
    if len(text) > 24:
        return Suggestion("unknown", 0.0, "Long text: possibly a comment")
    return Suggestion("unknown", 0.0, "Not recognised: decide what this value means")
