"""skrg_plano: offline viewer data layer for the 2026 SKRG/MDE airport plan.

This is the SECOND subproject in the repository and is kept fully decoupled
from :mod:`skrg_ops`. It runs on the Python standard library alone: it loads
and validates ``plano/mde_2026.geojson`` (R1), computes per-feature areas and
lengths (R4), and parses ``docs/ficha_tecnica_2026.md`` into indicator values
(R6). This feature contains NO presentation/HTML code and NO hand-written
coordinates; all geometry comes from the GeoJSON and all figures from the
ficha.
"""

from __future__ import annotations

from .model import Plan, PlanFeature, PlanMetadata
from .schema import load_plan

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "Plan",
    "PlanFeature",
    "PlanMetadata",
    "load_plan",
]
