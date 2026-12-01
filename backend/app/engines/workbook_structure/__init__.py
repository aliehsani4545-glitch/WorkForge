"""Workbook Structure Intelligence: worksheets vs Excel tables vs detected regions, sheet and region
classification with evidence, formula families, dependency map, unknown-value propagation and risks."""

from app.engines.workbook_structure.engine import analyze_structure

__all__ = ["analyze_structure"]
