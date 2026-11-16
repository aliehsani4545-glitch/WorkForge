"""Engine 02 - Data Intelligence.

Pure computation over a :class:`~app.engines.datasets.LoadedTable`:
:func:`analyze_quality` (column profiles, missingness, duplicates, outliers,
correlations, category variants, findings) and :func:`compare_datasets`
(schema diff and distribution drift). See :mod:`.quality`, :mod:`.stats` and
:mod:`.drift` for the exact definitions.
"""

from .drift import compare_datasets, psi
from .quality import ENGINE_VERSION, analyze_quality, normalize_category

__all__ = ["ENGINE_VERSION", "analyze_quality", "compare_datasets", "normalize_category", "psi"]
