"""Simulation Lab (engine 6): parametric Monte Carlo with sensitivity and scenarios, staffing simulation on
solved schedules, and discrete-event queue simulation. Pure functions; seeded and reproducible."""

from app.engines.simulation.parametric import empirical_variables, run_parametric, validate_parametric
from app.engines.simulation.queue import run_queue, validate_queue
from app.engines.simulation.staffing import run_staffing, validate_staffing

ENGINE_VERSION = "1.0"

__all__ = ["ENGINE_VERSION", "empirical_variables", "run_parametric", "run_queue", "run_staffing",
           "validate_parametric", "validate_queue", "validate_staffing"]
