"""Reviewer instructions shipped inside review and verification packages.

The base text is the specification's reviewer instruction, reproduced
verbatim (``BASE_INSTRUCTION``). Everything WorkForge adds (method catalogue,
response requirements) follows it in clearly separated sections.
"""

from __future__ import annotations

from collections.abc import Iterable

from app.models.reviews import MethodDescriptor

BASE_INSTRUCTION = (
    "You are conducting an independent review of an analytical project created in Ultimate WorkForge.\n\n"
    "Do not assume WorkForge is correct.\n\n"
    "Inspect the supplied material independently.\n\n"
    "Identify:\n\n"
    "- Logical inconsistencies.\n"
    "- Structural weaknesses.\n"
    "- Potential calculation errors.\n"
    "- Formula anomalies.\n"
    "- Missing constraints.\n"
    "- Hidden assumptions.\n"
    "- Contradictions.\n"
    "- Potential risks.\n"
    "- Alternative interpretations.\n"
    "- Improvements.\n\n"
    "Separate confirmed observations from hypotheses and recommendations.\n\n"
    "For every finding, provide:\n\n"
    "- A unique finding ID.\n"
    "- Category.\n"
    "- Severity.\n"
    "- Exact source location where possible.\n"
    "- Description of the claim.\n"
    "- Supporting evidence.\n"
    "- Reasoning.\n"
    "- Suggested verification method.\n"
    "- Whether the finding is independently verifiable from the supplied material.\n\n"
    "Do not invent evidence.\n\n"
    "Do not claim to have inspected information that was not supplied.\n\n"
    "Return findings using the WorkForge Review Protocol JSON schema.\n\n"
    "Also provide a readable Markdown report.\n\n"
    "Do not modify the original source data."
)

FOLLOWUP_INSTRUCTION = (
    "You previously reviewed an analytical project created in Ultimate WorkForge. WorkForge has now "
    "checked your findings with its own deterministic methods. The attached verification response lists, "
    "for each finding, your original claim (verbatim), the exact proposition WorkForge tested, the method "
    "and parameters used, the evidence, the resulting status and its limitations.\n\n"
    "Do not assume WorkForge's verification is correct, and do not assume your earlier findings were correct.\n\n"
    "For each verification result:\n\n"
    "- State whether you agree, disagree or partially agree, using a verification_feedback entry with the "
    "original finding_id, the verification_id, agreement (agree, disagree, partially_agree or no_opinion) "
    "and a comment explaining why.\n"
    "- If the tested proposition does not capture your claim, explain the difference precisely.\n"
    "- If a result is NOT_VERIFIABLE, say what data or method would make it verifiable.\n\n"
    "If you identify new issues, add them as new findings with new, unique finding IDs.\n\n"
    "Do not invent evidence.\n\n"
    "Do not claim to have inspected information that was not supplied.\n\n"
    "Return your response using the WorkForge Review Protocol JSON schema.\n\n"
    "Also provide a readable Markdown report.\n\n"
    "Do not modify the original source data."
)

REQUIRED_FIELDS_TEXT = (
    "The response document must contain: `protocol` (\"WRP\"), `protocol_version` (\"{version}\"), "
    "`document_type` (\"review_response\"), `review_id` (\"{review_id}\"), `project_id` (\"{project_id}\"), "
    "`round` ({round}), `reviewer` (an object with at least `provider`, e.g. \"Claude\", \"ChatGPT\", "
    "\"Gemini\" or \"Human\"), and `findings` (an array, may be empty).\n\n"
    "Every finding requires `finding_id` (unique within the response; letters, digits, `_ . : -`, starting "
    "with a letter or digit) and `claim`. Please also provide `category`, `severity` (one of critical, high, "
    "medium, low, info), `finding_type` (confirmed_observation, hypothesis or recommendation), `location` "
    "(source_id, file, sheet, cell, range, table, column, row as applicable), `evidence`, `reasoning`, "
    "`suggested_verification`, `confidence` (high, medium or low), `independently_verifiable` and "
    "`requires_human_review`."
)


SCHEDULING_TEXT = "\n".join([
    "## Scheduling models",
    "",
    "The package's `scheduling` section describes scheduling models: shifts, demand, rules, the fairness policy "
    "and employees **by id only** (names are withheld), plus the latest run and change-impact analysis. Refer to "
    "people only by employee id.",
    "",
    "To propose a change to a schedule, write a finding with `finding_type` \"recommendation\", category "
    "\"scheduling_recommendation\", and `suggested_verification` "
    "`{\"method\": \"schedule_scenario\", \"parameters\": {\"model_id\": ..., \"problem_fingerprint\": ..., "
    "\"changes\": [...], \"claim\": \"feasible\" or \"fairer\"}}`, copying `model_id` and "
    "`problem_fingerprint` from `scheduling.models[]` and using only the change kinds in "
    "`scheduling.scenario_change_kinds`. WorkForge solves the current model and your scenario with the same "
    "deterministic options and reports measured results; it does not apply your proposal to the model. Cite "
    "WorkForge findings you build on in `related_finding_ids` (their `WF-...` ids).",
])


RESULTS_TEXT = "\n".join([
    "## Stored results and the case",
    "",
    "The package's `results` section lists stored WorkForge analyses with their provenance and metrics; their "
    "findings appear in `findings` with `WF-RESULT-...` ids. A result marked `stale` was computed from input files "
    "that have changed since. To dispute or confirm a metric, write a finding with `suggested_verification` "
    "`{\"method\": \"result_metric_check\", \"parameters\": {\"result_id\": ..., \"metric_key\": ..., "
    "\"expected\": ..., \"comparison\": \"eq\"}}` and state the unit when you give one; values in different "
    "units are not compared. When a `case` section is present, it names the case version this package was built "
    "for and whether each pinned item is unchanged.",
])

OPTIMIZATION_TEXT = "\n".join([
    "## Optimization models",
    "",
    "The package's `optimization` section contains saved optimization models (variables, constraints, objectives). "
    "To propose a change, write a finding with `finding_type` \"recommendation\", category "
    "\"optimization_recommendation\", and `suggested_verification` `{\"method\": \"optimization_scenario\", "
    "\"parameters\": {\"model_id\": ..., \"model_fingerprint\": ..., \"changes\": [...], \"claim\": "
    "\"feasible\" or \"better\"}}`, copying `model_id` and `model_fingerprint` from `optimization.models[]` and "
    "using only the change kinds in `optimization.scenario_change_kinds` with names from the model. WorkForge "
    "solves the current model and your scenario with the same deterministic settings and reports measured "
    "results; it never changes the saved model. A user may save your proposal as a new model.",
])


def _param_names(method: MethodDescriptor) -> list[str]:
    props = method.parameters_schema.get("properties") if isinstance(method.parameters_schema, dict) else None
    return sorted(props) if isinstance(props, dict) else []


def method_catalogue_text(methods: Iterable[MethodDescriptor]) -> str:
    lines = [
        "## WorkForge verification methods",
        "",
        "WorkForge can check claims only with the deterministic methods listed below. When a claim can be "
        "checked by one of them, put the method and its parameters in the finding's `suggested_verification`, "
        "for example `{\"method\": \"<method_id>\", \"parameters\": {...}}`. Other methods are treated as "
        "free-text hints and the claim will be assessed manually.",
        "",
    ]
    any_method = False
    for m in sorted(methods, key=lambda m: m.method_id):
        any_method = True
        params = ", ".join(_param_names(m)) or "(none)"
        status = "" if m.status == "available" else f" [{m.status}]"
        lines.append(f"- `{m.method_id}` (v{m.version}){status}: {m.title}. Parameters: {params}.")
    if not any_method:
        lines.append("- (No verification methods are currently available.)")
    return "\n".join(lines)


def _response_section(response_schema_file: str, example_file: str, review_id: str, project_id: str,
                      round: int, version: str) -> str:
    return "\n".join([
        "## How to respond",
        "",
        REQUIRED_FIELDS_TEXT.format(version=version, review_id=review_id, project_id=project_id, round=round),
        "",
        f"Return one JSON file that conforms to the JSON Schema in `{response_schema_file}` "
        f"(a complete example is in `{example_file}`). Return the readable Markdown report as a separate "
        "`.md` file, or in the JSON field `markdown_report`.",
        "",
        "WorkForge never executes anything contained in your response. Your findings are treated as claims "
        "to be verified, not as facts, and nothing in your response is applied automatically.",
    ])


def build_reviewer_instructions(round: int, methods: list[MethodDescriptor], response_schema_file: str,
                                example_file: str, *, review_id: str = "<review_id from the package>",
                                project_id: str = "<project_id from the package>",
                                version: str = "1.0", scheduling: bool = False, results: bool = False,
                                optimization: bool = False) -> str:
    return "\n\n".join([
        "# Reviewer instructions",
        BASE_INSTRUCTION,
        method_catalogue_text(methods),
        *([SCHEDULING_TEXT] if scheduling else []),
        *([RESULTS_TEXT] if results else []),
        *([OPTIMIZATION_TEXT] if optimization else []),
        _response_section(response_schema_file, example_file, review_id, project_id, round, version),
    ])


def build_followup_instructions(round: int, methods: list[MethodDescriptor], response_schema_file: str,
                                example_file: str, *, review_id: str = "<review_id from the package>",
                                project_id: str = "<project_id from the package>",
                                version: str = "1.0") -> str:
    return "\n\n".join([
        "# Reviewer instructions (verification follow-up)",
        FOLLOWUP_INSTRUCTION,
        method_catalogue_text(methods),
        _response_section(response_schema_file, example_file, review_id, project_id, round, version),
    ])
