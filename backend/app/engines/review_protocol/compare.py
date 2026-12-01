"""Compare two imported reviews (alternative analyses, e.g. two Claude conversations about the same export).

Deterministic and explainable; WorkForge does not judge which reviewer is right. Findings are paired greedily in
this order of evidence strength:

1. ``same_location``: identical normalised location (file/sheet/table/column/cell/range/row/employee/day keys)
   and the same category (or no category on either side);
2. ``same_method``: the same suggested verification method with identical parameters;
3. ``similar_wording``: claim word overlap (Jaccard over words of 3+ letters) of at least 0.5 *and* the same
   category. This is a heuristic and is labelled as such.

Each pair is classified from the independent verification results, never from the reviewers' own wording:
``conflict`` when one finding was CONFIRMED and the other CONTRADICTED; ``agreement`` when both were CONFIRMED (or
both CONTRADICTED); ``severity_differs`` when the reviewers' severities are two or more levels apart; otherwise
``unresolved`` (at least one side not verified yet).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any, Literal

from pydantic import Field

from app.models.common import ApiModel
from app.models.reviews import Finding, VerificationStatus

MatchBasis = Literal["same_location", "same_method", "similar_wording"]
PairStatus = Literal["agreement", "conflict", "severity_differs", "unresolved"]
WORDING_THRESHOLD = 0.5
_LOCATION_KEYS = ("file_id", "file", "sheet", "table_id", "table", "column", "columns", "cell", "range", "row",
                  "rows", "employee_id", "day", "shift", "metric")
_SEVERITY = {"informational": 0, "info": 0, "low": 1, "medium": 2, "moderate": 2, "high": 3, "critical": 4}
_WORD_RE = re.compile(r"[^\W\d_]{3,}", re.UNICODE)


class FindingRef(ApiModel):
    key: str = Field(description="Finding.id")
    finding_id: str
    claim: str
    category: str | None
    severity: str | None
    status: VerificationStatus


class FindingPair(ApiModel):
    a: FindingRef
    b: FindingRef
    basis: MatchBasis
    similarity: float | None = Field(default=None, description="similar_wording only: word overlap 0..1")
    status: PairStatus
    explanation: str


class ReviewComparison(ApiModel):
    import_a: str
    import_b: str
    provider_a: str | None
    provider_b: str | None
    pairs: list[FindingPair]
    only_in_a: list[FindingRef]
    only_in_b: list[FindingRef]
    counts: dict[str, int]
    limitations: list[str]


def _ref(f: Finding) -> FindingRef:
    return FindingRef(key=f.id, finding_id=f.finding_id, claim=f.claim, category=f.category, severity=f.severity,
                      status=f.current_status)


def _norm(v: Any) -> Any:
    if isinstance(v, str):
        return v.strip().lower()
    if isinstance(v, list):
        return tuple(_norm(x) for x in v)
    if isinstance(v, dict):
        return tuple(sorted((k, _norm(x)) for k, x in v.items()))
    return v


def location_key(f: Finding) -> tuple[Any, ...] | None:
    items = tuple((k, _norm(f.location[k])) for k in _LOCATION_KEYS if f.location.get(k) not in (None, "", []))
    return items or None


def _same_category(a: Finding, b: Finding) -> bool:
    return (a.category or "").strip().lower() == (b.category or "").strip().lower()


def _words(text: str) -> set[str]:
    return {w.lower() for w in _WORD_RE.findall(text)}


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def _classify(a: Finding, b: Finding) -> tuple[PairStatus, str]:
    sa, sb = a.current_status, b.current_status
    decided = {VerificationStatus.CONFIRMED, VerificationStatus.CONTRADICTED}
    if {sa, sb} == decided:
        return "conflict", ("Independent verification confirmed one finding and contradicted the other: the reviewers "
                            "disagree and WorkForge's own check sides with the confirmed one.")
    if sa == sb and sa in decided:
        return "agreement", f"Both findings were independently {sa.value.lower()}."
    la, lb = _SEVERITY.get((a.severity or "").lower()), _SEVERITY.get((b.severity or "").lower())
    if la is not None and lb is not None and abs(la - lb) >= 2:
        return "severity_differs", (f"The reviewers rate the same issue differently ({a.severity} vs {b.severity}); "
                                    "verification has not settled it.")
    return "unresolved", "At least one of the two findings has not been verified (or could not be verified)."


def compare_reviews(import_a: str, import_b: str, a: Sequence[Finding], b: Sequence[Finding]) -> ReviewComparison:
    left, right = list(a), list(b)
    used_a: set[str] = set()
    used_b: set[str] = set()
    pairs: list[FindingPair] = []

    def add(fa: Finding, fb: Finding, basis: MatchBasis, sim: float | None = None) -> None:
        status, why = _classify(fa, fb)
        pairs.append(FindingPair(a=_ref(fa), b=_ref(fb), basis=basis, similarity=sim, status=status, explanation=why))
        used_a.add(fa.id)
        used_b.add(fb.id)

    for fa in left:  # 1. same location
        ka = location_key(fa)
        if ka is None:
            continue
        for fb in right:
            if fb.id not in used_b and location_key(fb) == ka and _same_category(fa, fb):
                add(fa, fb, "same_location")
                break
    for fa in left:  # 2. same method and parameters
        if fa.id in used_a or not fa.suggested_method:
            continue
        for fb in right:
            if fb.id not in used_b and fb.suggested_method == fa.suggested_method \
                    and _norm(fb.suggested_parameters) == _norm(fa.suggested_parameters):
                add(fa, fb, "same_method")
                break
    candidates = []  # 3. similar wording, best pairs first
    for fa in left:
        if fa.id in used_a:
            continue
        wa = _words(fa.claim)
        for fb in right:
            if fb.id in used_b or not _same_category(fa, fb):
                continue
            sim = _jaccard(wa, _words(fb.claim))
            if sim >= WORDING_THRESHOLD:
                candidates.append((sim, fa, fb))
    for sim, fa, fb in sorted(candidates, key=lambda t: -t[0]):
        if fa.id not in used_a and fb.id not in used_b:
            add(fa, fb, "similar_wording", round(sim, 3))

    only_a = [_ref(f) for f in left if f.id not in used_a]
    only_b = [_ref(f) for f in right if f.id not in used_b]
    counts = {"pairs": len(pairs), "only_in_a": len(only_a), "only_in_b": len(only_b)}
    for s in ("agreement", "conflict", "severity_differs", "unresolved"):
        counts[s] = sum(1 for p in pairs if p.status == s)
    return ReviewComparison(
        import_a=import_a, import_b=import_b,
        provider_a=left[0].reviewer_provider if left else None, provider_b=right[0].reviewer_provider if right else None,
        pairs=pairs, only_in_a=only_a, only_in_b=only_b, counts=counts,
        limitations=[
            "Pairing is rule-based (location, method, word overlap); two findings about the same issue described "
            "differently and located differently are listed as unpaired.",
            "'similar_wording' pairs are a heuristic and should be checked by reading both claims.",
            "Agreement or conflict is decided only by WorkForge's independent verification results, never by the "
            "reviewers' own confidence; unverified findings stay 'unresolved'.",
        ])
