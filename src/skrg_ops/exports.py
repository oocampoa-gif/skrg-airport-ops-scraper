"""Per-variable CSV exporters for the derived observation samples.

Each source of randomness (see :data:`skrg_ops.samples.VARIABLES`) is written to
its own one-column-per-value CSV so each generated R script (see
:mod:`skrg_ops.rscript`) has a clean single-column input. Files are named
``observations_<variable>.csv``. Numeric variables get a single ``value``
column; the categorical variable additionally gets a ``category`` column.

Stdlib only (:mod:`csv`). Zero-observation variables (the documented stubs and
the go-around assumption) still get a header-only CSV, so the file set always
mirrors the registry and downstream R / Simul8 steps never hit a missing file.
"""

from __future__ import annotations

import csv
from collections.abc import Iterable, Mapping
from pathlib import Path

from .samples import VARIABLES, Observation

__all__ = [
    "observation_csv_name",
    "write_variable_csv",
    "export_observation_csvs",
]


def observation_csv_name(variable: str) -> str:
    """Return the per-variable CSV filename ``observations_<variable>.csv``."""
    return f"observations_{variable}.csv"


def write_variable_csv(
    variable: str,
    observations: Iterable[Observation],
    out_dir: str | Path,
) -> Path:
    """Write one CSV for *variable* under *out_dir*; return the written path.

    The categorical variable (``VariableSpec.numeric`` is ``False`` and its unit
    is a category) is written with ``value,category`` columns; every other
    variable is written with a single ``value`` column. The file is created even
    when *observations* is empty (header only), so the export set always matches
    the registry.
    """
    spec = VARIABLES.get(variable)
    if spec is None:
        raise KeyError(f"unknown variable {variable!r}")
    out_path = Path(out_dir) / observation_csv_name(variable)
    if out_path.parent and str(out_path.parent) not in ("", "."):
        out_path.parent.mkdir(parents=True, exist_ok=True)

    categorical = not spec.numeric and spec.unit == "category"
    with out_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        if categorical:
            writer.writerow(["value", "category"])
            for obs in observations:
                writer.writerow([obs.value if obs.value is not None else "", obs.category or ""])
        else:
            writer.writerow(["value"])
            for obs in observations:
                writer.writerow([obs.value if obs.value is not None else ""])
    return out_path


def export_observation_csvs(
    observations_by_variable: Mapping[str, list[Observation]],
    out_dir: str | Path,
) -> list[Path]:
    """Write one CSV per REGISTRY variable under *out_dir*; return the paths.

    Iterates the :data:`skrg_ops.samples.VARIABLES` registry (not just the keys
    present in *observations_by_variable*) so every variable gets a file, even
    the zero-observation stubs and the go-around assumption.
    """
    paths: list[Path] = []
    for variable in VARIABLES:
        observations = observations_by_variable.get(variable, [])
        paths.append(write_variable_csv(variable, observations, out_dir))
    return paths
