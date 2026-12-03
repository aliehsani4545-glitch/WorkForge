"""Built-in example models with hand-checkable optima (used by the Lab, the tests and the e2e test)."""

from __future__ import annotations

from app.models.optimization import ExampleModel, OptimizationModel


def _production_lp() -> OptimizationModel:
    # Classic two-product LP (Hillier & Lieberman's Wyndor Glass): x = 2, y = 6, profit 36;
    # shadow prices 0, 1.5 and 1 for the three plant capacities.
    return OptimizationModel.model_validate({
        "name": "Production mix (LP)",
        "description": "Choose weekly batches of two products to maximise profit under three plant capacities.",
        "variables": [{"name": "doors", "label": "Doors (batches)", "kind": "continuous", "lower": 0},
                      {"name": "windows", "label": "Windows (batches)", "kind": "continuous", "lower": 0}],
        "constraints": [
            {"name": "plant1", "label": "Plant 1 hours", "group": "capacity", "terms": [{"var": "doors", "coef": 1}],
             "sense": "le", "rhs": 4},
            {"name": "plant2", "label": "Plant 2 hours", "group": "capacity", "terms": [{"var": "windows", "coef": 2}],
             "sense": "le", "rhs": 12},
            {"name": "plant3", "label": "Plant 3 hours", "group": "capacity",
             "terms": [{"var": "doors", "coef": 3}, {"var": "windows", "coef": 2}], "sense": "le", "rhs": 18}],
        "objectives": [{"name": "profit", "label": "Profit", "sense": "maximize",
                        "terms": [{"var": "doors", "coef": 3}, {"var": "windows", "coef": 5}]}],
    })


KNAPSACK = [("tent", 60, 10), ("stove", 100, 20), ("camera", 120, 30), ("books", 80, 15), ("radio", 30, 5)]


def _knapsack() -> OptimizationModel:
    # Optimum 270 (stove, books, tent and radio: exactly 50 kg); checked by brute force in the tests.
    return OptimizationModel.model_validate({
        "name": "Knapsack (MIP)",
        "description": "Pick items of maximum value within a 50 kg weight limit.",
        "sets": [{"name": "items", "members": [{"id": n} for n, _v, _w in KNAPSACK]}],
        "variables": [{"name": "take", "label": "Take", "kind": "binary", "index_sets": ["items"]}],
        "constraints": [{"name": "weight", "label": "Weight limit (kg)", "group": "capacity",
                         "terms": [{"var": f"take[{n}]", "coef": w} for n, _v, w in KNAPSACK], "sense": "le", "rhs": 50}],
        "objectives": [{"name": "value", "label": "Value", "sense": "maximize",
                        "terms": [{"var": f"take[{n}]", "coef": v} for n, v, _w in KNAPSACK]}],
    })


ASSIGN_COST = [[9, 2, 7], [6, 4, 3], [5, 8, 1]]


def _assignment() -> OptimizationModel:
    agents, tasks = ["A1", "A2", "A3"], ["T1", "T2", "T3"]
    cons = []
    for i, a in enumerate(agents):
        cons.append({"name": f"agent[{a}]", "group": "one task per agent", "sense": "eq", "rhs": 1,
                     "terms": [{"var": f"x[{a},{t}]", "coef": 1} for t in tasks]})
    for j, t in enumerate(tasks):
        cons.append({"name": f"task[{t}]", "group": "one agent per task", "sense": "eq", "rhs": 1,
                     "terms": [{"var": f"x[{a},{t}]", "coef": 1} for a in agents]})
    return OptimizationModel.model_validate({
        "name": "Assignment 3 x 3",
        "description": "Assign three agents to three tasks at minimum total cost (optimum 9: A1-T2, A2-T1, A3-T3).",
        "sets": [{"name": "agents", "members": [{"id": a} for a in agents]},
                 {"name": "tasks", "members": [{"id": t} for t in tasks]}],
        "variables": [{"name": "x", "label": "Assign", "kind": "binary", "index_sets": ["agents", "tasks"]}],
        "constraints": cons,
        "objectives": [{"name": "cost", "label": "Total cost", "sense": "minimize",
                        "terms": [{"var": f"x[{a},{t}]", "coef": ASSIGN_COST[i][j]}
                                  for i, a in enumerate(agents) for j, t in enumerate(tasks)]}],
    })


def _infeasible() -> OptimizationModel:
    return OptimizationModel.model_validate({
        "name": "Infeasible supply",
        "description": "Demand of 10 cannot be met by two suppliers capped at 3 and 4: the conflict set is "
                       "{demand, cap_a, cap_b}; 'budget' is not part of it.",
        "variables": [{"name": "a", "kind": "continuous"}, {"name": "b", "kind": "continuous"},
                      {"name": "c", "kind": "continuous"}],
        "constraints": [
            {"name": "demand", "terms": [{"var": "a", "coef": 1}, {"var": "b", "coef": 1}], "sense": "ge", "rhs": 10},
            {"name": "cap_a", "terms": [{"var": "a", "coef": 1}], "sense": "le", "rhs": 3},
            {"name": "cap_b", "terms": [{"var": "b", "coef": 1}], "sense": "le", "rhs": 4},
            {"name": "budget", "terms": [{"var": "c", "coef": 1}, {"var": "a", "coef": 2}], "sense": "le", "rhs": 100}],
        "objectives": [{"name": "cost", "sense": "minimize",
                        "terms": [{"var": "a", "coef": 2}, {"var": "b", "coef": 3}, {"var": "c", "coef": 1}]}],
    })


def _balance() -> OptimizationModel:
    # Six tasks (hours 7, 5, 4, 3, 3, 2 = 24) on two workers: lexicographic min max load (12), then fewest moves
    # away from the current plan (soft constraints keep tasks where they are, weight 1 each).
    hours = {"t1": 7, "t2": 5, "t3": 4, "t4": 3, "t5": 3, "t6": 2}
    workers = ["w1", "w2"]
    current = {"t1": "w1", "t2": "w1", "t3": "w1", "t4": "w2", "t5": "w2", "t6": "w2"}
    cons = [{"name": f"once[{t}]", "group": "each task once", "sense": "eq", "rhs": 1,
             "terms": [{"var": f"x[{t},{w}]", "coef": 1} for w in workers]} for t in hours]
    cons += [{"name": f"load[{w}]", "group": "max load", "sense": "le", "rhs": 0,
              "terms": [*({"var": f"x[{t},{w}]", "coef": h} for t, h in hours.items()), {"var": "peak", "coef": -1}]}
             for w in workers]
    cons += [{"name": f"keep[{t}]", "group": "keep current plan", "kind": "soft", "weight": 1, "sense": "ge", "rhs": 1,
              "terms": [{"var": f"x[{t},{current[t]}]", "coef": 1}]} for t in hours]
    return OptimizationModel.model_validate({
        "name": "Workload balance (lexicographic)",
        "description": "First minimise the peak load (optimum 12 hours), then the number of tasks moved away from the "
                       "current plan (soft constraints).",
        "sets": [{"name": "tasks", "members": [{"id": t} for t in hours]},
                 {"name": "workers", "members": [{"id": w} for w in workers]}],
        "variables": [{"name": "x", "label": "Assign", "kind": "binary", "index_sets": ["tasks", "workers"]},
                      {"name": "peak", "label": "Peak load (h)", "kind": "integer", "lower": 0, "upper": 24}],
        "constraints": cons,
        "objectives": [{"name": "peak_load", "label": "Peak load", "sense": "minimize",
                        "terms": [{"var": "peak", "coef": 1}], "priority": 0}],
        "multi_objective": "lexicographic", "penalty_priority": 1,
    })


def _csp() -> OptimizationModel:
    return OptimizationModel.model_validate({
        "name": "Meeting slots (CSP)",
        "description": "Give three meetings different slots 1-3 with A before B and C not in slot 1.",
        "variables": [{"name": "A", "kind": "integer", "lower": 1, "upper": 3},
                      {"name": "B", "kind": "integer", "lower": 1, "upper": 3},
                      {"name": "C", "kind": "integer", "lower": 1, "upper": 3}],
        "constraints": [
            {"name": "a_before_b", "terms": [{"var": "A", "coef": 1}, {"var": "B", "coef": -1}], "sense": "le", "rhs": -1},
            {"name": "c_not_first", "terms": [{"var": "C", "coef": 1}], "sense": "ge", "rhs": 2}],
        "all_different": [{"name": "distinct_slots", "vars": ["A", "B", "C"]}],
    })


def _tradeoff() -> OptimizationModel:
    return OptimizationModel.model_validate({
        "name": "Profit vs emissions (two objectives)",
        "description": "Produce x (profit 3, emissions 2 per unit) and y (profit 2, emissions 0.5); x + y <= 10, "
                       "x <= 6. Solve with a trade-off curve to see how much profit each emissions limit costs.",
        "variables": [{"name": "x", "kind": "continuous", "lower": 0, "upper": 6},
                      {"name": "y", "kind": "continuous", "lower": 0, "upper": 10}],
        "constraints": [{"name": "cap", "terms": [{"var": "x", "coef": 1}, {"var": "y", "coef": 1}], "sense": "le",
                         "rhs": 10}],
        "objectives": [{"name": "profit", "label": "Profit", "sense": "maximize",
                        "terms": [{"var": "x", "coef": 3}, {"var": "y", "coef": 2}]},
                       {"name": "emissions", "label": "Emissions", "sense": "minimize",
                        "terms": [{"var": "x", "coef": 2}, {"var": "y", "coef": 0.5}]}],
    })


def examples() -> list[ExampleModel]:
    return [
        ExampleModel(id="production_lp", title="Production mix (LP)", known_optimum=36.0, model=_production_lp(),
                     description="Linear program with shadow prices: profit 36 at 2 doors and 6 windows."),
        ExampleModel(id="knapsack", title="Knapsack (MIP)", known_optimum=270.0, model=_knapsack(),
                     description="Binary selection under a weight limit."),
        ExampleModel(id="assignment", title="Assignment 3 x 3", known_optimum=9.0, model=_assignment(),
                     description="Assignment problem with a unique optimum of 9."),
        ExampleModel(id="workload", title="Workload balance (lexicographic)", known_optimum=12.0, model=_balance(),
                     description="Two priority levels: peak load, then soft 'keep the current plan' constraints."),
        ExampleModel(id="csp", title="Meeting slots (CSP)", known_optimum=None, model=_csp(),
                     description="Constraint satisfaction with an all-different constraint."),
        ExampleModel(id="infeasible", title="Infeasible supply", known_optimum=None, model=_infeasible(),
                     description="Infeasible model; the diagnosis finds the conflicting constraints."),
        ExampleModel(id="tradeoff", title="Profit vs emissions (two objectives)", known_optimum=None,
                     model=_tradeoff(),
                     description="Two objectives: a weighted sum by default, or a trade-off curve between them."),
    ]


def example(example_id: str) -> ExampleModel | None:
    return next((e for e in examples() if e.id == example_id), None)
