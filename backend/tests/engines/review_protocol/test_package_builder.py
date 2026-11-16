from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile

import pytest

from app.engines.review_protocol import schemas
from app.engines.review_protocol.importer import parse_review
from app.engines.review_protocol.package_builder import (
    anonymize_extract,
    build_review_package,
    make_finding_id,
)
from app.engines.review_protocol.renderers import build_package_zip, cell, render_package_markdown
from app.engines.review_protocol.reviewer_instructions import BASE_INSTRUCTION, build_reviewer_instructions
from app.models.reviews import ExportMode

from .fixtures import METHODS, SECRET_NAME, SECRET_NAME_2, context

KEY = b"k" * 32


@pytest.mark.parametrize("mode", list(ExportMode))
def test_package_validates_for_every_mode(mode):
    pkg = build_review_package(context(mode, anonymize_columns=["Name"], anonymize_key=KEY))
    schemas.validator("review_package").validate(pkg)
    assert pkg["export_profile"]["mode"] == mode.value
    assert "does not guarantee privacy" in pkg["export_profile"]["privacy_notice"] or \
        mode not in (ExportMode.anonymized,)
    assert len({f["finding_id"] for f in pkg["findings"]}) == len(pkg["findings"])
    assert any("does not recalculate Excel formulas" in x for x in pkg["limitations"])
    assert SECRET_NAME_2 not in json.dumps(pkg) or mode in (ExportMode.full_file, ExportMode.selected_worksheets,
                                                            ExportMode.selected_tables)


def test_findings_only_has_no_formulas_or_data():
    pkg = build_review_package(context(ExportMode.findings_only))
    for key in ("formula_inventory", "data_extracts", "workbook_structure", "rules", "data_schemas"):
        assert key not in pkg
    assert "=SUM(" not in json.dumps(pkg)


def test_metadata_only_has_formulas_but_no_data():
    pkg = build_review_package(context(ExportMode.metadata_only))
    assert "data_extracts" not in pkg
    assert len(pkg["formula_inventory"]) == 21
    rule = next(f for f in pkg["findings"] if f["engine"] == "rule_engine" and f["finding_class"] == "confirmed")
    assert all("value" not in e for e in rule["evidence"] if isinstance(e, dict))
    assert "50" not in json.dumps(rule["evidence"])


def test_full_file_includes_extracts_and_values():
    pkg = build_review_package(context(ExportMode.full_file))
    assert pkg["data_extracts"][0]["rows"][0][0] == SECRET_NAME
    assert pkg["export_profile"]["anonymization"] == {"applied": False}


def test_selected_worksheets_filters_formulas():
    pkg = build_review_package(context(ExportMode.selected_worksheets, include_sheets=["Other"]))
    assert pkg["formula_inventory"] == []
    assert not any(f.get("location", {}).get("sheet") == "Personschema" and f["engine"] == "workbook_xray"
                   and f["category"] == "formula_inconsistency" for f in pkg["findings"])


def test_selected_tables_filters_extracts():
    pkg = build_review_package(context(ExportMode.selected_tables, include_tables=["nope"]))
    assert pkg["data_extracts"] == []


def test_anonymisation_values_absent_and_deterministic():
    p1 = build_review_package(context(ExportMode.anonymized, anonymize_columns=["Name"], anonymize_key=KEY))
    p2 = build_review_package(context(ExportMode.anonymized, anonymize_columns=["Name"], anonymize_key=KEY))
    p3 = build_review_package(context(ExportMode.anonymized, anonymize_columns=["Name"], anonymize_key=b"x" * 32))
    text = json.dumps(p1, ensure_ascii=False)
    assert SECRET_NAME not in text and SECRET_NAME.lower() not in text and SECRET_NAME_2 not in text
    assert KEY.decode() not in text
    rows1 = p1["data_extracts"][0]["rows"]
    assert rows1 == p2["data_extracts"][0]["rows"]
    assert rows1 != p3["data_extracts"][0]["rows"]
    assert rows1[0][0] == rows1[2][0] and rows1[0][0] != rows1[1][0]
    assert re.fullmatch(r"ANON-[0-9a-f]{10}", rows1[0][0])
    assert rows1[0][1] == 38 and rows1[2][1] is None
    assert p1["data_extracts"][0]["anonymized_columns"] == ["Name"]
    assert p1["export_profile"]["anonymization"]["applied"] is True


def test_anonymize_extract_helper():
    rows = [{"a": "x", "b": 1}, {"a": "x", "b": 2}, {"a": None, "b": 3}]
    out = anonymize_extract(rows, ["a"], KEY)
    assert out[0]["a"] == out[1]["a"] != "x" and out[2]["a"] is None and out[0]["b"] == 1
    assert anonymize_extract(rows, ["a"], b"other")[0]["a"] != out[0]["a"]
    assert rows[0]["a"] == "x"  # input not mutated
    lists = anonymize_extract([["x", 1]], ["a"], KEY, header=["a", "b"])
    assert lists[0][0] == out[0]["a"]


def test_xray_inconsistency_becomes_potential_problem():
    pkg = build_review_package(context(ExportMode.metadata_only))
    inc = [f for f in pkg["findings"] if f["category"] == "formula_inconsistency"]
    assert len(inc) == 1
    f = inc[0]
    assert f["finding_class"] == "potential_problem"
    assert f["location"]["sheet"] == "Personschema" and f["location"]["cell"] == "G24"
    assert f["finding_id"].startswith("WF-XR-INC-SRC-1-Personschema-G24-")
    by_cat = {x["category"]: x["finding_class"] for x in pkg["findings"]}
    assert by_cat["broken_reference"] == "confirmed"
    assert by_cat["circular_reference"] == "confirmed"
    assert by_cat["macros_present"] == "confirmed"
    assert by_cat["header_repaired"] == "heuristic"
    assert by_cat["hidden_sheet_referenced"] == "heuristic"
    assert by_cat["category_inconsistency"] == "heuristic"
    assert by_cat["missing_values"] == "confirmed"
    rules = {x["claim"].split("'")[1]: x["finding_class"] for x in pkg["findings"] if x["engine"] == "rule_engine"}
    assert rules == {"Max 40 hours": "confirmed", "Prefer weekdays": "potential_problem"}
    assert "formula_values_cached" not in by_cat  # info diagnostics are skipped


def test_finding_ids_are_deterministic_and_valid():
    a = build_review_package(context(ExportMode.metadata_only))
    b = build_review_package(context(ExportMode.metadata_only))
    assert [f["finding_id"] for f in a["findings"]] == [f["finding_id"] for f in b["findings"]]
    fid = make_finding_id("WF-XR-INC", "src", "Sheet with spaces & åäö!", "A1" * 200)
    assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:\-]{0,127}", fid)


def test_reviewer_instructions_contain_verbatim_text_and_methods():
    text = build_reviewer_instructions(1, METHODS, "schemas/r.json", "schemas/e.json")
    assert BASE_INSTRUCTION in text
    assert "formula_pattern_comparison" in text and "cell, sheet" in text and "suggested_verification" in text
    assert "schemas/r.json" in text and "Markdown" in text
    pkg = build_review_package(context(ExportMode.metadata_only))
    assert BASE_INSTRUCTION in pkg["reviewer_instructions"]
    assert pkg["questions"] == [{"question_id": "Q001", "text": "Is G24 intended | different?"}]


def test_markdown_escapes_pipes():
    assert cell("a|b\nc") == "a\\|b c"
    pkg = build_review_package(context(ExportMode.metadata_only))
    md = render_package_markdown(pkg)
    assert "Schedule \\| Q4" in md and "Duplicate \\| check" in md
    assert BASE_INSTRUCTION in md
    for line in md.splitlines():
        if line.startswith("| ") and "Schedule" in line:
            assert "Schedule | Q4" not in line


def test_markdown_does_not_leak_beyond_package():
    pkg = build_review_package(context(ExportMode.anonymized, anonymize_columns=["Name"], anonymize_key=KEY))
    md = render_package_markdown(pkg)
    assert SECRET_NAME not in md and SECRET_NAME_2 not in md


def test_zip_members_manifest_and_example():
    pkg = build_review_package(context(ExportMode.metadata_only))
    md = render_package_markdown(pkg)
    raw = build_package_zip(pkg, md)
    assert raw == build_package_zip(pkg, md)  # deterministic
    zf = zipfile.ZipFile(io.BytesIO(raw))
    names = zf.namelist()
    assert names == ["review_package.json", "review_package.md", "REVIEWER_INSTRUCTIONS.md",
                     "schemas/review_response.schema.json", "schemas/common.schema.json",
                     "schemas/review_response.example.json", "manifest.json"]
    manifest = json.loads(zf.read("manifest.json"))
    assert [m["path"] for m in manifest["members"]] == names[:-1]
    for m in manifest["members"]:
        assert hashlib.sha256(zf.read(m["path"])).hexdigest() == m["sha256"]
    embedded = json.loads(zf.read("review_package.json"))
    schemas.validator("review_package").validate(embedded)
    att = {a["path"]: a["sha256"] for a in embedded["attachments"]}
    assert set(att) == set(names[1:-1])
    assert all(hashlib.sha256(zf.read(p)).hexdigest() == h for p, h in att.items())
    example = json.loads(zf.read("schemas/review_response.example.json"))
    schemas.validator("review_response").validate(example)
    assert example["review_id"] == pkg["review_id"] and example["project_id"] == pkg["project_id"]
    assert example["x_workforge_example"] is True
    assert example["reviewer"]["provider"] == "WorkForge example (not a review)"
    # Apart from the marker, the generated example imports cleanly.
    unmarked = {k: v for k, v in example.items() if k != "x_workforge_example"}
    parsed = parse_review(json.dumps(unmarked).encode(), "example.json")
    assert parsed.rejected == [] and parsed.warnings == [] and len(parsed.findings) == 3


def test_large_package_builds():
    from app.models.xray import FormulaCell
    ctx = context(ExportMode.metadata_only)
    xr = ctx.xrays["SRC-1"]
    xr.formulas = [FormulaCell(sheet="S", cell=f"A{i}", row=i, column=1, formula="=1", normalized="=1",
                               references=[], functions=[], is_volatile=False, has_dynamic_reference=False,
                               has_error_literal=False) for i in range(1, 5001)]
    pkg = build_review_package(ctx)
    assert len(pkg["formula_inventory"]) == 5000


SPEC_TEXT = """You are conducting an independent review of an analytical project created in Ultimate WorkForge.

Do not assume WorkForge is correct.

Inspect the supplied material independently.

Identify:

- Logical inconsistencies.
- Structural weaknesses.
- Potential calculation errors.
- Formula anomalies.
- Missing constraints.
- Hidden assumptions.
- Contradictions.
- Potential risks.
- Alternative interpretations.
- Improvements.

Separate confirmed observations from hypotheses and recommendations.

For every finding, provide:

- A unique finding ID.
- Category.
- Severity.
- Exact source location where possible.
- Description of the claim.
- Supporting evidence.
- Reasoning.
- Suggested verification method.
- Whether the finding is independently verifiable from the supplied material.

Do not invent evidence.

Do not claim to have inspected information that was not supplied.

Return findings using the WorkForge Review Protocol JSON schema.

Also provide a readable Markdown report.

Do not modify the original source data."""


def test_instruction_matches_spec_literal():
    assert BASE_INSTRUCTION == SPEC_TEXT
    assert SPEC_TEXT in build_review_package(context(ExportMode.metadata_only))["reviewer_instructions"]


@pytest.mark.parametrize("mode", [ExportMode.full_file, ExportMode.selected_worksheets, ExportMode.selected_tables,
                                  ExportMode.anonymized])
def test_anonymize_columns_redacts_in_every_data_mode(mode):
    pkg = build_review_package(context(mode, anonymize_columns=["Name"], anonymize_key=KEY))
    text = json.dumps(pkg, ensure_ascii=False)
    assert SECRET_NAME not in text and SECRET_NAME.lower() not in text and SECRET_NAME_2 not in text
    assert pkg["export_profile"]["anonymization"]["applied"] is True
    assert "does not guarantee privacy" in pkg["export_profile"]["privacy_notice"]


def test_full_file_rule_violation_values_are_pseudonymised_consistently():
    pkg = build_review_package(context(ExportMode.full_file, anonymize_columns=["Name"], anonymize_key=KEY))
    rule = next(f for f in pkg["findings"] if f["engine"] == "rule_engine" and f["finding_class"] == "confirmed")
    v = next(e for e in rule["evidence"] if isinstance(e, dict))["value"]["values"]
    assert v["Hours"] == 50 and v["Name"] == pkg["data_extracts"][0]["rows"][0][0]


def test_anonymized_mode_without_matching_column_refuses():
    from app.core.errors import ValidationFailed
    with pytest.raises(ValidationFailed) as exc:
        build_review_package(context(ExportMode.anonymized, anonymize_columns=["Nope"]))
    assert exc.value.code == "anonymization_not_applied"


@pytest.mark.parametrize("mode,field", [(ExportMode.selected_worksheets, "include_sheets"),
                                        (ExportMode.selected_tables, "include_tables")])
def test_selected_modes_require_selection(mode, field):
    from app.core.errors import ValidationFailed
    with pytest.raises(ValidationFailed) as exc:
        build_review_package(context(mode, **{field: []}))
    assert exc.value.code == "selection_required"


def test_selected_worksheets_filters_extracts_by_sheet():
    pkg = build_review_package(context(ExportMode.selected_worksheets, include_sheets=["Other"]))
    assert pkg["data_extracts"] == []
    pkg = build_review_package(context(ExportMode.selected_worksheets))
    assert len(pkg["data_extracts"]) == 1


def test_long_engine_text_is_clipped_not_crashing():
    ctx = context(ExportMode.metadata_only)
    ctx.xrays["SRC-1"].broken_references[0].detail = "d" * 20000
    pkg = build_review_package(ctx)
    schemas.validator("review_package").validate(pkg)


def _export_zip() -> tuple[dict, bytes]:
    pkg = build_review_package(context(ExportMode.metadata_only))
    return pkg, build_package_zip(pkg, render_package_markdown(pkg))


def test_reimporting_own_package_zip_is_not_a_review():
    from app.core.errors import ValidationFailed
    _, raw = _export_zip()
    with pytest.raises(ValidationFailed) as exc:
        parse_review(raw, "export.zip")
    assert exc.value.code == "no_review_document"
    reasons = {i["member"]: i["reason"] for i in exc.value.details["ignored"]}
    assert {"review_package.json", "manifest.json", "schemas/review_response.example.json",
            "schemas/review_response.schema.json", "schemas/common.schema.json"} <= set(reasons)


def test_reimporting_own_verification_zip_is_not_a_review():
    from app.core.errors import ValidationFailed

    from .test_verification_response import build
    from app.engines.review_protocol.verification_response import (
        build_verification_zip,
        render_verification_markdown,
    )
    doc = build()
    with pytest.raises(ValidationFailed) as exc:
        parse_review(build_verification_zip(doc, render_verification_markdown(doc)), "v.zip")
    assert exc.value.code == "no_review_document"


def test_zip_with_package_members_and_real_response_picks_the_response():
    pkg, raw = _export_zip()
    src = zipfile.ZipFile(io.BytesIO(raw))
    real = json.loads((schemas.version_dir("1.0") / "examples" / "spec_part9_response.json").read_text("utf-8"))
    real.update(review_id=pkg["review_id"], project_id=pkg["project_id"])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for name in src.namelist():
            out.writestr(name, src.read(name))
        out.writestr("my_review.json", json.dumps(real))
        out.writestr("my_review.md", "# My review")
    parsed = parse_review(buf.getvalue(), "returned.zip")
    assert parsed.source_member == "my_review.json"
    assert parsed.reviewer["provider"] == "Claude" and len(parsed.findings) == 1
    assert any(i["member"] == "schemas/review_response.example.json" for i in parsed.ignored_members)


def test_standalone_example_json_is_rejected():
    from app.core.errors import ValidationFailed
    _, raw = _export_zip()
    example = zipfile.ZipFile(io.BytesIO(raw)).read("schemas/review_response.example.json")
    with pytest.raises(ValidationFailed) as exc:
        parse_review(example, "review_response.example.json")
    assert exc.value.code == "example_document_not_a_review"


def test_marked_example_elsewhere_in_zip_is_rejected():
    from app.core.errors import ValidationFailed

    from .test_zip_reader import make_zip
    _, raw = _export_zip()
    example = zipfile.ZipFile(io.BytesIO(raw)).read("schemas/review_response.example.json")
    with pytest.raises(ValidationFailed) as exc:
        parse_review(make_zip({"answer.json": example}), "x.zip")
    assert exc.value.code == "example_document_not_a_review"
