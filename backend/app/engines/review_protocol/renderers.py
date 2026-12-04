"""Markdown rendering and deterministic ZIP assembly for review packages.

The Markdown report is rendered only from the package dict, so it can never
contain more data than the JSON package. Table cells escape backslashes, pipes
and newlines.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import zipfile
from typing import Any

from app.engines.review_protocol import schemas
from app.engines.review_protocol.importer import EXAMPLE_MARKER
from app.engines.review_protocol.package_builder import validate_package

EXAMPLE_NAME = "review_response.full_example.json"
EXAMPLE_PROVIDER = "WorkForge example (not a review)"
_FIXED_DATE = (1980, 1, 1, 0, 0, 0)
_CLASS_ORDER = ("confirmed", "proven", "potential_problem", "heuristic", "assumption", "recommendation")
_CLASS_TITLES = {
    "confirmed": "Confirmed findings", "proven": "Proven results", "potential_problem": "Potential problems",
    "heuristic": "Heuristic observations", "assumption": "Unverified assumptions",
    "recommendation": "Recommendations",
}
_MEDIA = {".json": "application/json", ".md": "text/markdown"}


def cell(value: Any, limit: int = 300) -> str:
    """Escape a value for a GFM table cell."""
    if value is None:
        return ""
    s = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    s = s.replace("\\", "\\\\").replace("|", "\\|").replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    return s if len(s) <= limit else s[: limit - 1] + "\u2026"


def quote(text: str) -> str:
    """Render untrusted multi-line text as a Markdown blockquote."""
    return "\n".join("> " + line for line in (text or "").splitlines()) or "> "


def table(headers: list[str], rows: list[list[Any]]) -> str:
    out = ["| " + " | ".join(cell(h) for h in headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(cell(v) for v in r) + " |" for r in rows]
    return "\n".join(out)


def _loc(loc: dict[str, Any] | None) -> str:
    if not loc:
        return ""
    parts = []
    if loc.get("file"):
        parts.append(str(loc["file"]))
    if loc.get("sheet") and loc.get("cell"):
        parts.append(f"{loc['sheet']}!{loc['cell']}")
    elif loc.get("sheet"):
        parts.append(str(loc["sheet"]))
    for k in ("range", "table", "column", "row", "rule_id"):
        if loc.get(k) is not None and not (k == "range" and loc.get("cell")):
            parts.append(f"{k}={loc[k]}")
    return ", ".join(parts)


def render_package_markdown(package: dict[str, Any]) -> str:
    p = package
    ep = p["export_profile"]
    lines = [f"# WorkForge review package {p['review_id']}", ""]
    lines += [table(["Field", "Value"], [
        ["Project", f"{p.get('project_name', '')} ({p['project_id']})"],
        ["Round", p["round"]], ["Created", p["created_at"]], ["WorkForge version", p["workforge_version"]],
        ["Protocol", f"{p['protocol']} {p['protocol_version']}"], ["Findings", len(p["findings"])],
    ]), ""]

    counts: dict[str, int] = {}
    for f in p["findings"]:
        counts[f["finding_class"]] = counts.get(f["finding_class"], 0) + 1
    lines += ["## Summary", ""]
    if counts:
        lines += [table(["Class", "Count"], [[_CLASS_TITLES[c], counts[c]] for c in _CLASS_ORDER if c in counts]), ""]
    else:
        lines += ["WorkForge reported no findings.", ""]

    lines += ["## Export profile and privacy", "", f"Mode: **{ep['mode']}**", "", ep["privacy_notice"], ""]
    if ep["included"]:
        lines += ["Included:", ""] + [f"- {cell(x)}" for x in ep["included"]] + [""]
    if ep["excluded"]:
        lines += ["Excluded:", ""] + [f"- {cell(x)}" for x in ep["excluded"]] + [""]
    an = ep["anonymization"]
    lines += [f"Anonymisation applied: {'yes' if an['applied'] else 'no'}", ""]

    lines += ["## Sources", "", table(["Source", "File", "Size (bytes)", "SHA-256", "Sheets"], [
        [s["source_id"], s["file_name"], s["size_bytes"], s["sha256"],
         ", ".join(sh["name"] for sh in s.get("sheets", []))] for s in p["sources"]]), ""]

    if "case" in p:
        c = p["case"]
        lines += ["## Case", "", f"Case {cell(c.get('name', ''))} ({c['case_id']}), version {c['version']}, content "
                  f"hash {c['content_hash']}", "",
                  table(["Kind", "Reference", "Label", "Pinned fingerprint", "Status now", "In this package"],
                        [[r["kind"], r["ref"], r.get("label", ""), r.get("pinned_fingerprint"), r["status"],
                          "yes" if r.get("included") else "no"] for r in c["refs"]]), ""]
    if "results" in p:
        lines += ["## Stored results", ""]
        for r in p["results"]:
            lines += [f"### {cell(r['title'])} ({r['result_id']})", "",
                      f"{r['module']} / {r['kind']}, {r.get('engine', '')} {r.get('engine_version', '')}, created "
                      f"{r['created_at']}" + (" — **stale: an input file changed since**" if r.get("stale") else ""),
                      ""]
            if r["metrics"]:
                lines += [table(["Key", "Label", "Value", "Unit", "Basis"],
                                [[m["key"], m["label"], m["value"], m.get("unit"), m["basis"]]
                                 for m in r["metrics"]]), ""]
            if r.get("metrics_withheld"):
                lines += [f"{r['metrics_withheld']} text metric value(s) withheld in this mode.", ""]
    if "optimization" in p:
        lines += ["## Optimization models", "",
                  table(["Model", "Name", "Version", "Fingerprint", "Variables", "Constraints", "Objectives"],
                        [[m["model_id"], m.get("name", ""), m["version"], m["model_fingerprint"],
                          len(m["model"].get("variables", [])), len(m["model"].get("constraints", [])),
                          len(m["model"].get("objectives", []))] for m in p["optimization"]["models"]]),
                  "", "Full models are in `review_package.json` (field `optimization`).", ""]

    lines += ["## Findings", ""]
    for cls in _CLASS_ORDER:
        group = [f for f in p["findings"] if f["finding_class"] == cls]
        if not group:
            continue
        lines += [f"### {_CLASS_TITLES[cls]} ({len(group)})", "",
                  table(["ID", "Severity", "Category", "Location", "Claim", "Method"],
                        [[f["finding_id"], f["severity"], f["category"], _loc(f.get("location")), f["claim"],
                          f.get("method", "")] for f in group]), ""]

    if "formula_inventory" in p:
        lines += ["## Formula inventory", "",
                  f"{len(p['formula_inventory'])} formulas are listed in `review_package.json` "
                  "(field `formula_inventory`).", ""]
    if "data_extracts" in p:
        lines += ["## Data extracts", "", table(["Source", "Table", "Columns", "Rows included", "Total rows",
                                                 "Anonymised columns"],
                                                [[e.get("source_id"), e.get("table_id"),
                                                  ", ".join(map(str, e.get("columns", []))), len(e.get("rows", [])),
                                                  e.get("row_count_total"), ", ".join(e.get("anonymized_columns", []))]
                                                 for e in p["data_extracts"]]),
                  "", "Rows are in `review_package.json` (field `data_extracts`).", ""]

    lines += ["## Methodology", ""]
    for m in p["methodology"]:
        lines += [f"### {cell(m['title'])}", "", m["description"], ""]
    lines += ["## Limitations", ""] + [f"- {x}" for x in p["limitations"]] + [""]

    lines += ["## Questions for the reviewer", ""]
    lines += ([f"- **{q['question_id']}**: {q['text']}" for q in p["questions"]] or ["(none)"]) + [""]

    lines += ["## Verification method catalogue", ""]
    if p["verification_methods"]:
        lines += [table(["Method", "Version", "Status", "Title", "Parameters"],
                        [[m["method_id"], m["version"], m["status"], m["title"],
                          ", ".join(sorted((m["parameters_schema"].get("properties") or {}).keys()))]
                         for m in p["verification_methods"]]), ""]
    else:
        lines += ["(none)", ""]

    rf = p["response_format"]
    lines += ["## How to respond", "",
              f"Return a `{rf['document_type']}` JSON document ({rf['protocol']} {rf['protocol_version']}) that "
              f"conforms to `{rf['schema_file']}`; see `{rf.get('example_file', '')}` for a complete example. "
              "Provide your readable Markdown report as a separate `.md` file.", ""]
    lines += ["## Full reviewer instructions", "", p["reviewer_instructions"], ""]
    return "\n".join(lines)


# ---------------------------------------------------------------- zip
def dump_json(obj: Any) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def example_response(review_id: str, project_id: str, round: int) -> dict[str, Any]:
    path = schemas.version_dir(schemas.LATEST_VERSION) / "examples" / EXAMPLE_NAME
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc.update(review_id=review_id, project_id=project_id, round=max(1, min(round, 1000)))
    # Marker only in the per-package generated copy (the shared example file stays importable).
    # The importer rejects marked documents with 'example_document_not_a_review'.
    doc["reviewer"] = {**doc["reviewer"], "provider": EXAMPLE_PROVIDER}
    doc[EXAMPLE_MARKER] = True
    return doc


def schema_bytes(filename: str) -> bytes:
    return (schemas.version_dir(schemas.LATEST_VERSION) / filename).read_bytes()


def _media(path: str) -> str:
    return next((m for ext, m in _MEDIA.items() if path.endswith(ext)), "application/octet-stream")


def write_zip(members: list[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in members:
            info = zipfile.ZipInfo(name, date_time=_FIXED_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o644 << 16
            zf.writestr(info, data)
    return buf.getvalue()


def manifest(document_type: str, members: list[tuple[str, bytes]]) -> dict[str, Any]:
    return {"protocol": "WRP", "protocol_version": schemas.LATEST_VERSION, "document_type": "package_manifest",
            "package_document_type": document_type,
            "members": [{"path": n, "sha256": hashlib.sha256(d).hexdigest(), "size_bytes": len(d),
                         "media_type": _media(n)} for n, d in members]}


def schema_members(review_id: str, project_id: str, round: int) -> list[tuple[str, bytes]]:
    return [
        ("schemas/review_response.schema.json", schema_bytes("review_response.schema.json")),
        ("schemas/common.schema.json", schema_bytes("common.schema.json")),
        ("schemas/review_response.example.json", dump_json(example_response(review_id, project_id, round))),
    ]


def build_package_zip(package: dict[str, Any], markdown: str) -> bytes:
    """Members (fixed order): review_package.json, review_package.md, REVIEWER_INSTRUCTIONS.md,
    schemas/review_response.schema.json, schemas/common.schema.json,
    schemas/review_response.example.json, manifest.json.

    ``attachments`` in review_package.json lists every other member except the manifest;
    manifest.json lists every member except itself.
    """
    others = [
        ("review_package.md", markdown.encode("utf-8")),
        ("REVIEWER_INSTRUCTIONS.md", (package["reviewer_instructions"] + "\n").encode("utf-8")),
        *schema_members(package["review_id"], package["project_id"], package["round"]),
    ]
    pkg = copy.deepcopy(package)
    pkg["attachments"] = [{"path": n, "media_type": _media(n), "sha256": hashlib.sha256(d).hexdigest()}
                          for n, d in others]
    validate_package(pkg)
    members = [("review_package.json", dump_json(pkg)), *others]
    members.append(("manifest.json", dump_json(manifest("review_package", members))))
    return write_zip(members)
