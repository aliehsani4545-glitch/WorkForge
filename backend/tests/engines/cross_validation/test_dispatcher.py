from __future__ import annotations

from datetime import datetime, timedelta

import polars as pl
from hypothesis import given, settings, strategies as st
from jsonschema import Draft202012Validator

from app.engines.cross_validation import CATALOGUE, verify
from app.engines.cross_validation.methods.intervals import overlaps, sweep_overlaps
from app.engines.review_protocol.schemas import _registry, load_schema
from app.models.reviews import VerificationStatus as S

from .conftest import DATA_ID, check_outcome
from .fakes import make_finding

HOURS_LOC = {"file": "staffing.xlsx", "table": "Hours"}


# ---------------------------------------------------------------- CLAIM 004: no applicable method
def test_claim_without_method_lists_candidates(ctx):
    f = make_finding(category="workload_distribution",
                     claim="The schedule is organizationally inappropriate for the team.")
    out = check_outcome(verify(f, ctx))
    assert out.status == S.NOT_VERIFIABLE and out.method_id is None and out.tested_proposition is None
    assert "workload_distribution" in out.additional_requirements[1]
    assert any("must be assigned" in r for r in out.additional_requirements)
    assert out.calculation_details["candidate_methods"] == ["workload_distribution"]


def test_claim_unknown_category_lists_all_available(ctx):
    out = check_outcome(verify(make_finding(category="organisational_culture"), ctx))
    assert out.status == S.NOT_VERIFIABLE
    assert "formula_pattern_comparison" in out.additional_requirements[1]
    assert out.calculation_details["candidate_methods"] == []


def test_claim_requires_human_review(ctx):
    f = make_finding(category="risk", claim="The schedule is organizationally inappropriate.",
                     requires_human_review=True)
    out = check_outcome(verify(f, ctx))
    assert out.status == S.REQUIRES_HUMAN_REVIEW
    assert out.status_reason.startswith("The reviewer marked this as requiring human judgement")


def test_candidate_matching_is_case_insensitive(ctx):
    out = verify(make_finding(category="Data_Quality"), ctx)
    assert set(out.calculation_details["candidate_methods"]) >= {"duplicate_records", "missing_values"}


# ---------------------------------------------------------------- selection
def test_unknown_explicit_method(ctx):
    out = check_outcome(verify(make_finding(suggested_method="missing_values"), ctx, method_id="telepathy"))
    assert out.status == S.NOT_VERIFIABLE and "not in the WorkForge verification catalogue" in out.status_reason
    assert out.method_id is None and out.calculation_details["requested_method_id"] == "telepathy"


def test_reviewer_method_used_when_catalogued(ctx):
    f = make_finding(location={**HOURS_LOC, "column": "Hours"}, suggested_method="missing_values")
    out = check_outcome(verify(f, ctx))
    assert out.method_id == "missing_values" and out.status == S.CONTRADICTED
    assert out.calculation_details["method_selected_by"] == "reviewer_suggestion"


def test_reviewer_method_ignored_when_not_catalogued(ctx):
    f = make_finding(category="data_quality", location=HOURS_LOC, suggested_method="run_python_script",
                     suggested_parameters={"code": "__import__('os').system('x')"})
    out = check_outcome(verify(f, ctx))
    assert out.status == S.NOT_VERIFIABLE and out.method_id is None
    assert "run_python_script" in out.status_reason and "not in the WorkForge catalogue" in out.status_reason
    assert out.calculation_details["reviewer_suggested_method_ignored"]


def test_reviewer_method_ignored_but_human_review_flag(ctx):
    f = make_finding(suggested_method="gut_feeling", requires_human_review=True)
    assert verify(f, ctx).status == S.REQUIRES_HUMAN_REVIEW


def test_explicit_method_overrides_suggestion(ctx):
    f = make_finding(location={**HOURS_LOC, "column": "Hours"}, suggested_method="missing_values",
                     suggested_parameters={"min_fraction": 0.5, "entity_column": "Employee"})
    out = check_outcome(verify(f, ctx, method_id="duplicate_records"))
    assert out.method_id == "duplicate_records" and out.calculation_details["method_selected_by"] == "explicit"
    assert out.calculation_details["ignored_reviewer_parameters"] == ["entity_column", "min_fraction"]


# ---------------------------------------------------------------- parameters
def test_parameter_precedence_and_provenance(ctx):
    ctx.add_table(DATA_ID, "Other", pl.DataFrame({"Employee": ["a", "b"], "Hours": [1.0, 2.0]}))
    f = make_finding(location=HOURS_LOC, suggested_method="workload_distribution",
                     suggested_parameters={"table_id": "Ignored", "entity_column": "Employee",
                                           "value_column": "Hours", "cv_threshold": 0.9})
    out = check_outcome(verify(f, ctx, parameters={"cv_threshold": 0.1}))
    assert out.parameters == {"table_id": "Hours", "entity_column": "Employee", "value_column": "Hours",
                              "cv_threshold": 0.1, "file_id": DATA_ID, "aggregate": "sum"}
    assert out.calculation_details["parameter_sources"] == {
        "table_id": "location", "entity_column": "reviewer_suggestion", "value_column": "reviewer_suggestion",
        "cv_threshold": "explicit", "file_id": "location", "aggregate": "default"}
    assert out.status == S.CONFIRMED
    out = check_outcome(verify(f, ctx, parameters={"table_id": "Other"}))
    assert out.parameters["table_id"] == "Other"
    assert out.calculation_details["parameter_sources"]["table_id"] == "explicit"


def test_location_does_not_inject_unaccepted_params(ctx):
    f = make_finding(location={**HOURS_LOC, "sheet": "S", "cell": "A1", "column": "Hours"},
                     suggested_method="duplicate_records")
    out = check_outcome(verify(f, ctx))
    assert set(out.parameters) == {"file_id", "table_id", "key_columns"}


def test_missing_params_named(ctx):
    f = make_finding(location={"file": "staffing.xlsx"}, suggested_method="workload_distribution")
    out = check_outcome(verify(f, ctx))
    assert out.status == S.NOT_VERIFIABLE and out.method_id == "workload_distribution"
    reqs = " ".join(out.additional_requirements)
    for name in ("table_id", "entity_column", "value_column"):
        assert f"Missing parameter '{name}'" in reqs
    assert "file_id" not in reqs


def test_invalid_and_unknown_explicit_params_named(ctx):
    f = make_finding(location=HOURS_LOC)
    out = check_outcome(verify(f, ctx, method_id="workload_distribution",
                               parameters={"entity_column": "Employee", "value_column": "Hours",
                                           "aggregate": "median", "cv_threshold": -1, "shell": "rm -rf /"}))
    assert out.status == S.NOT_VERIFIABLE
    reqs = out.additional_requirements
    assert any("Invalid parameter 'aggregate'" in r for r in reqs)
    assert any("Invalid parameter 'cv_threshold'" in r for r in reqs)
    assert any("Unknown parameter 'shell'" in r for r in reqs)


def test_ambiguous_file_name(ctx):
    ctx.add_file("fil_dup1", "report.xlsx")
    ctx.add_file("fil_dup2", "report.xlsx")
    f = make_finding(location={"file": "report.xlsx", "table": "Hours", "column": "Hours"},
                     suggested_method="missing_values")
    out = check_outcome(verify(f, ctx))
    assert out.status == S.NOT_VERIFIABLE and "ambiguous" in out.status_reason
    assert "fil_dup1" in out.status_reason and "fil_dup2" in out.status_reason
    # explicit file_id resolves the ambiguity, explicit wins
    ctx.add_table("fil_dup2", "Hours", pl.DataFrame({"Hours": [1.0, None]}))
    out = check_outcome(verify(f, ctx, parameters={"file_id": "fil_dup2"}))
    assert out.status == S.CONFIRMED and out.parameters["file_id"] == "fil_dup2"


def test_file_not_found_and_sha_mismatch(ctx):
    f = make_finding(location={"file": "missing.xlsx", "table": "Hours", "column": "Hours"},
                     suggested_method="missing_values")
    out = check_outcome(verify(f, ctx))
    assert out.status == S.NOT_VERIFIABLE and "does not match any project file" in out.status_reason
    f = make_finding(location={"file": "staffing.xlsx", "sha256": "0" * 64, "table": "Hours", "column": "Hours"},
                     suggested_method="missing_values")
    assert verify(f, ctx).status == S.NOT_VERIFIABLE
    out = check_outcome(verify(make_finding(location=HOURS_LOC), ctx, method_id="missing_values",
                               parameters={"file_id": "fil_nope", "column": "Hours"}))
    assert out.status == S.NOT_VERIFIABLE and "fil_nope" in out.status_reason


def test_source_id_location(ctx):
    f = make_finding(location={"source_id": "SRC-WB", "sheet": "Personschema", "cell": "G24"},
                     suggested_method="formula_pattern_comparison")
    assert check_outcome(verify(f, ctx)).status == S.CONFIRMED


def test_malicious_strings_are_data(ctx):
    evil = "__import__('os').system('echo pwned')"
    f = make_finding(location={**HOURS_LOC, "column": evil}, suggested_method="missing_values",
                     claim="'; DROP TABLE findings; --", reasoning="{{7*7}}")
    out = check_outcome(verify(f, ctx))
    assert out.status == S.NOT_VERIFIABLE and out.status_reason.startswith("unknown_column")
    assert evil in out.status_reason
    out = check_outcome(verify(make_finding(location=HOURS_LOC), ctx, method_id="missing_values",
                               parameters={"column": "Hours", "table_id": "../../etc/passwd"}))
    assert out.status == S.NOT_VERIFIABLE and out.status_reason.startswith("table_not_found")
    out = check_outcome(verify(make_finding(location={"file": "schedule.xlsx", "sheet": "Personschema"}), ctx,
                               method_id="formula_pattern_comparison", parameters={"cell": "A1;rm"}))
    assert out.status == S.NOT_VERIFIABLE and "Invalid parameter 'cell'" in out.status_reason


def test_engine_exception_never_crashes(ctx):
    def boom(*_a, **_k):
        raise RuntimeError("disk on fire")

    ctx.load_table = boom  # type: ignore[method-assign]
    out = check_outcome(verify(make_finding(location={**HOURS_LOC, "column": "Hours"}), ctx,
                               method_id="missing_values"))
    assert out.status == S.NOT_VERIFIABLE and out.status_reason.startswith("verification_error")

    def boom_resolve(*_a, **_k):
        raise RuntimeError("resolver down")

    ctx.resolve_file = boom_resolve  # type: ignore[method-assign]
    out = check_outcome(verify(make_finding(location=HOURS_LOC), ctx, method_id="missing_values"))
    assert out.status == S.NOT_VERIFIABLE and out.status_reason.startswith("verification_error")


def test_nan_never_leaks(ctx):
    ctx.add_table(DATA_ID, "NaN", pl.DataFrame({"E": ["a", "b"], "V": [float("nan"), 1.0]}))
    out = check_outcome(verify(make_finding(location={"file": "staffing.xlsx", "table": "NaN"}), ctx,
                               method_id="workload_distribution", parameters={"entity_column": "E",
                                                                             "value_column": "V"}))
    assert out.status == S.NOT_VERIFIABLE


# ---------------------------------------------------------------- catalogue
def test_catalogue_descriptors_validate_against_wrp_schema():
    common_id = load_schema("review_response")["$id"].rsplit("/", 1)[0] + "/common.schema.json"
    validator = Draft202012Validator({"$ref": f"{common_id}#/$defs/method_descriptor"}, registry=_registry("1.0"))
    for m in CATALOGUE:
        data = m.model_dump(mode="json")
        errors = list(validator.iter_errors(data))
        assert not errors, (m.method_id, [e.message for e in errors])
        Draft202012Validator.check_schema(m.parameters_schema)
        assert m.parameters_schema["additionalProperties"] is False
        assert set(m.parameters_schema["required"]) <= set(m.parameters_schema["properties"])
        assert m.status == "available" and m.version == "1.0"
    ids = [m.method_id for m in CATALOGUE]
    # 9 -> 11: result_metric_check and optimization_scenario were added (docs/MODULE_COMPLETION.md section 4).
    assert len(ids) == len(set(ids)) == 11


# ---------------------------------------------------------------- properties
BASE = datetime(2026, 1, 1)
interval = st.tuples(st.integers(0, 60), st.integers(0, 20)).map(
    lambda t: (BASE + timedelta(minutes=t[0]), BASE + timedelta(minutes=t[0] + t[1])))


@settings(max_examples=300, deadline=None)
@given(st.lists(interval, max_size=25), st.booleans())
def test_sweep_equals_brute_force(items, touching):
    data = [(i, s, e) for i, (s, e) in enumerate(items)]
    brute = sorted((a[0], b[0]) for k, a in enumerate(data) for b in data[k + 1:]
                   if overlaps(a[1], a[2], b[1], b[2], touching))
    assert sweep_overlaps(data, touching) == brute


@settings(max_examples=40, deadline=None)
@given(st.lists(st.tuples(st.sampled_from("ABC"), interval), min_size=1, max_size=20), st.booleans())
def test_interval_method_equals_brute_force(ctx_factory_rows, touching):
    from .fakes import FakeContext

    ctx = FakeContext()
    ctx.add_file("f", "t.csv")
    ctx.add_table("f", "data", pl.DataFrame({
        "G": [g for g, _ in ctx_factory_rows], "S": [iv[0] for _, iv in ctx_factory_rows],
        "E": [iv[1] for _, iv in ctx_factory_rows]}))
    out = check_outcome(verify(make_finding(location={"file": "t.csv", "table": "data"}), ctx,
                               method_id="interval_overlap",
                               parameters={"start_column": "S", "end_column": "E", "group_column": "G",
                                           "allow_touching": touching}))
    rows = ctx_factory_rows
    brute = [(i, j) for i in range(len(rows)) for j in range(i + 1, len(rows))
             if rows[i][0] == rows[j][0] and overlaps(*rows[i][1], *rows[j][1], touching)]
    assert out.calculation_details["overlapping_pair_count"] == len(brute)
    assert out.status == (S.CONFIRMED if brute else S.CONTRADICTED)
    if brute:
        assert [(p["a"]["row"], p["b"]["row"]) for p in out.evidence[0].values] == brute


def test_finalise_downgrades_unsupported_decisions():
    from app.engines.cross_validation.dispatcher import _finalise
    from app.engines.cross_validation.outcome import VerificationOutcome

    out = _finalise(VerificationOutcome(method_id="x", method_version="1.0", tested_proposition="p",
                                        status=S.CONFIRMED, status_reason="r", criteria=None,
                                        calculation_details={"v": float("nan")}))
    assert out.status == S.REQUIRES_HUMAN_REVIEW and "Downgraded" in out.status_reason
    assert out.calculation_details == {"v": None}
    nv = _finalise(VerificationOutcome(method_id=None, method_version=None, tested_proposition=None,
                                       status=S.NOT_VERIFIABLE, status_reason=" "))
    assert nv.status_reason.strip() and nv.additional_requirements
