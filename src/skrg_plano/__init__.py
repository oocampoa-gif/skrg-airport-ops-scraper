"""skrg_plano: offline viewer data layer for the 2026 SKRG/MDE airport plan.

This is the SECOND subproject in the repository and is kept fully decoupled
from :mod:`skrg_ops`. It runs on the Python standard library alone: it loads
and validates ``plano/mde_2026.geojson`` (R1), computes per-feature areas and
lengths (R4), and parses ``docs/ficha_tecnica_2026.md`` into indicator values
(R6). The presentation layer (:mod:`skrg_plano.render`) renders a self-contained
offline HTML viewer from those inputs (R2-R6). There are NO hand-written
coordinates anywhere: all geometry comes from the GeoJSON and all figures from
the ficha.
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
    "render_viewer",
]


def __getattr__(name: str) -> object:
    # Lazy re-export so importing the package does not eagerly pull in the
    # presentation layer unless the renderer is actually used.
    if name == "render_viewer":
        from .render import render_viewer

        return render_viewer
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
