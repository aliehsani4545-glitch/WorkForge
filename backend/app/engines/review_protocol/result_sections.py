"""Package sections for stored analysis results, the pinned case version and saved optimization models.

Results: each selected result is listed with its provenance (engine, version, inputs with their current status)
and metrics; its findings are added to the package's findings as ``WF-RESULT-...``. Outside the row-level modes
(full_file, selected_worksheets, selected_tables) metric text values and finding statements are withheld, the
same rule the package applies to finding evidence: only numeric aggregates leave WorkForge.

Pseudonymisation: result text (titles, metric keys and labels, finding statements, evidence details) and case
reference labels are passed through two scrubbers before export:

* employee names of the project's scheduling models -> employee ids (every mode);
* values of the anonymised columns -> the same ``ANON-...`` pseudonyms the data extracts use (when
  ``anonymize_columns`` applies). The values come from the full tables, not only the extracted rows.

Finding-class mapping of result findings: fact / calculation -> ``confirmed``; assumption -> ``assumption``;
inference -> ``heuristic``; recommendation -> ``recommendation``; unverified -> ``potential_problem``;
limitation -> ``confirmed`` (category ``result_limitation``: a stated limit of the analysis).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from app.engines.optimization.scenario import CHANGE_KINDS
from app.models.results import AnalysisResult

from .scheduling_findings import Scrubber

_CLASS = {"fact": "confirmed", "calculation": "confirmed", "assumption": "assumption", "inference": "heuristic",
          "recommendation": "recommendation", "unverified": "potential_problem", "limitation": "confirmed"}
MIN_SCRUB_LENGTH = 2


@dataclass
class ResultEvidence:
    result: AnalysisResult
    input_status: dict[str, str] = field(default_factory=dict)  # file id -> present / changed / missing

    @property
    def stale(self) -> bool:
        return any(v != "present" for v in self.input_status.values())


def _metric(m: Any, row_mode: bool) -> dict[str, Any] | None:
    if not row_mode and isinstance(m.value, str):
        return None
    return {"key": m.key, "label": m.label, "value": m.value, "unit": m.unit, "basis": m.basis.value,
            "group": m.group}


def results_section(results: list[ResultEvidence], row_mode: bool, finding_ids: dict[str, list[str]]
                    ) -> list[dict[str, Any]]:
    out = []
    for ev in results:
        r = ev.result
        metrics = [x for x in (_metric(m, row_mode) for m in r.metrics) if x is not None]
        p = r.provenance
        out.append({
            "result_id": r.id, "module": r.module[:64], "kind": r.kind[:64], "title": r.title[:300],
            "status": r.status.value, "quality": r.quality, "created_at": r.created_at.isoformat(),
            "engine": p.engine[:64], "engine_version": p.engine_version[:40], "deterministic": p.deterministic,
            "input_fingerprint": p.input_fingerprint,
            "inputs": [{"kind": i.kind[:64], "ref": i.ref[:500], "fingerprint": i.fingerprint,
                        "current": ev.input_status.get(i.ref, "unknown") if i.kind == "file" else "unknown"}
                       for i in p.inputs[:100]],
            "stale": ev.stale, "metrics": metrics, "metrics_withheld": len(r.metrics) - len(metrics),
            "finding_ids": finding_ids.get(r.id, [])[:2000]})
    return out


def add_result_findings(findings: Any, results: list[ResultEvidence], row_mode: bool, mode: str,
                        make_id: Callable[..., str]) -> dict[str, list[str]]:
    """Add every result finding to the package findings; returns result id -> package finding ids."""
    ids: dict[str, list[str]] = {}
    for ev in results:
        r = ev.result
        for f in r.findings:
            where = f"Result {r.id} ('{r.title[:120]}'), finding {f.id}"
            claim = (f.statement if row_mode else
                     f"{f.finding_class.value.capitalize()} finding {f.id} of result {r.id}; its statement is "
                     f"withheld in {mode} mode because it may contain row-level values.")
            evidence: list[Any] = [{"description": where, "location": {"description": where[:1000]}}]
            for e in f.evidence[:50]:
                item: dict[str, Any] = {"description": f"{e.kind} {e.ref}"[:5000]}
                if row_mode and e.detail:
                    item["value"] = e.detail[:2000]
                evidence.append(item)
            before = len(findings.items)
            findings.add(finding_id=make_id("WF-RESULT", r.id, f.id), engine=r.module[:64],
                         category="result_limitation" if f.finding_class.value == "limitation"
                         else f"result_{r.kind}"[:64],
                         severity=f.severity.value, finding_class=_CLASS[f.finding_class.value], claim=claim,
                         evidence=evidence, location={"description": where[:1000]},
                         method=f"{r.provenance.engine} {r.provenance.engine_version}")
            ids.setdefault(r.id, []).append(findings.items[before]["finding_id"])
    return ids


def optimization_section(models: list[dict[str, Any]]) -> dict[str, Any]:
    return {"models": models, "scenario_change_kinds": CHANGE_KINDS}


def scrubber(pairs: Iterable[tuple[str, str]]) -> Scrubber | None:
    """A scrubber replacing each text with its replacement (longest first, whole words); None if nothing to do."""
    people = [SimpleNamespace(name=a, id=b) for a, b in dict(pairs).items() if len(a.strip()) >= MIN_SCRUB_LENGTH]
    return Scrubber(SimpleNamespace(employees=people)) if people else None  # type: ignore[arg-type]
