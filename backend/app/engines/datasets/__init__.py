"""Dataset loading: one table of a tabular file into a Polars DataFrame."""

from .loader import LoadedTable, frame_column_type, list_tables, load_table

__all__ = ["LoadedTable", "frame_column_type", "list_tables", "load_table"]
