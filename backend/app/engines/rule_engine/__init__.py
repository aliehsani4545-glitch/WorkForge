"""Engine 04 - Rule Engine core.

Pure functions: compile rule expression trees (:mod:`app.models.rules`) to
Polars expressions through a whitelist compiler, evaluate them on
DataFrames, explain them in plain language, and ship rule templates. No API
wiring and no storage here.

* :mod:`.compiler` - type system, literal coercion, operators, functions.
* :mod:`.evaluator` - evaluation and null (fail-closed) semantics.
* :mod:`.explain` - deterministic explanations.
* :mod:`.templates` - built-in templates.
"""

from .evaluator import NULL_SUFFIX, evaluate_rule, evaluate_rules, validate_rule
from .explain import explain_rule
from .templates import TEMPLATES, TEMPLATES_BY_ID

__all__ = [
    "NULL_SUFFIX",
    "TEMPLATES",
    "TEMPLATES_BY_ID",
    "evaluate_rule",
    "evaluate_rules",
    "explain_rule",
    "validate_rule",
]
