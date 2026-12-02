"""Engine 12: Model Studio. Reusable multi-engine workflows: structure, validation and execution order.

The engine calls (executors) are injected by ``app.storage.model_studio_store``; this package never touches
storage or other engines directly.
"""

from .catalogue import OPERATIONS, OperationSpec, get_operation
from .runner import RunOutcome, StepContext, StepOutcome, aggregate_status, initial_steps, run_workflow
from .templates import TEMPLATES, get_template
from .workflow import (BindingError, bind_parameters, expand_metric_key, resolve_params, set_path,
                       step_dependencies, validate_workflow)

ENGINE_VERSION = "1.0"

__all__ = ["ENGINE_VERSION", "OPERATIONS", "OperationSpec", "get_operation", "RunOutcome", "StepContext",
           "StepOutcome", "aggregate_status", "initial_steps", "run_workflow", "TEMPLATES", "get_template",
           "BindingError", "bind_parameters", "expand_metric_key", "resolve_params", "set_path", "step_dependencies",
           "validate_workflow"]
