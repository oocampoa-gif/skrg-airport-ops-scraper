"""Build the data summary table (markdown + CSV) for the 20-pt rubric item.

For every source of randomness in the :data:`skrg_ops.samples.VARIABLES`
registry this module produces one row listing the variable, its description,
its source/method (OpenSky historico / derivado ADS-B / suposicion), its unit,
the collected-vs-required sample size and a status (suficiente / insuficiente /
suposicion). Go-around and any other ``assumption``-tagged variable are flagged
as a "suposicion a justificar" so the deliverable is explicit about what is
measured versus assumed.

The sample-size numbers come from the FEAT-003
:class:`~skrg_ops.samples.SampleSizeReport` list; variables without a report
(categorical / assumption, which the sample-size calculation excludes) show a
dash. Stdlib only (:mod:`csv`, :mod:`io`).
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable

from .samples import (
    GO_AROUND_JUSTIFICATION,
    SOURCE_ASSUMPTION,
    SOURCE_DERIVED_ADSB,
    SOURCE_HISTORICAL,
    VARIABLES,
    Observation,
    SampleSizeReport,
    VariableSpec,
)

__all__ = [
    "SUMMARY_COLUMNS",
    "source_label",
    "generate_summary_markdown",
    "generate_summary_csv",
]

SUMMARY_COLUMNS = [
    "Variable",
    "Descripcion",
    "Fuente/Metodo",
    "Unidad",
    "Tamano de muestra (n recogido / n requerido)",
    "Estado",
]

# Human-readable Fuente/Metodo label per registry source tag.
_SOURCE_LABELS: dict[str, str] = {
    SOURCE_HISTORICAL: "OpenSky historico",
    SOURCE_DERIVED_ADSB: "derivado ADS-B",
    SOURCE_ASSUMPTION: "suposicion",
}

# Status wording.
_STATUS_SUFFICIENT = "suficiente"
_STATUS_INSUFFICIENT = "insuficiente"
_STATUS_ASSUMPTION = "suposicion a justificar"
# Measured categorical variable (e.g. aircraft_category) with real observations:
# it is NOT an assumption, it is an empirical categorical sample.
_STATUS_CATEGORICAL_MEASURED = "muestra categorica"
# Required-n display when the sample is too thin to compute it (n<2).
_SAMPLE_UNDETERMINED = "pendiente"


def source_label(source: str) -> str:
    """Return the Fuente/Metodo label for a registry *source* tag."""
    return _SOURCE_LABELS.get(source, source)


def _counts_by_variable(
    observations: Iterable[Observation] | None,
) -> dict[str, int]:
    """Count observations per variable from a flat iterable (empty when ``None``)."""
    counts: dict[str, int] = {}
    if observations is None:
        return counts
    for obs in observations:
        counts[obs.variable] = counts.get(obs.variable, 0) + 1
    return counts


def _rows(
    reports: Iterable[SampleSizeReport],
    observations: Iterable[Observation] | None = None,
) -> list[list[str]]:
    report_by_variable: dict[str, SampleSizeReport] = {r.variable: r for r in reports}
    counts = _counts_by_variable(observations)
    rows: list[list[str]] = []
    for variable, spec in VARIABLES.items():
        rows.append(
            _row_for(variable, spec, report_by_variable.get(variable), counts.get(variable, 0))
        )
    return rows


def _row_for(
    variable: str,
    spec: VariableSpec,
    report: SampleSizeReport | None,
    collected: int,
) -> list[str]:
    fuente = source_label(spec.source)
    if spec.source == SOURCE_ASSUMPTION:
        # A declared assumption (go-around): never measured, always flagged.
        sample = "-"
        estado = _STATUS_ASSUMPTION
    elif report is None:
        # Categorical measured variable (no numeric sample-size report). Show the
        # real collected count and reflect its real source: if it carries real
        # observations it is a measured categorical sample, NOT a suposicion.
        sample = f"{collected} / -"
        estado = _STATUS_CATEGORICAL_MEASURED if collected > 0 else _STATUS_INSUFFICIENT
    else:
        required = _SAMPLE_UNDETERMINED if report.undetermined else str(report.n_required)
        sample = f"{report.n_collected} / {required}"
        estado = _STATUS_SUFFICIENT if report.sufficient else _STATUS_INSUFFICIENT
    return [variable, spec.description, fuente, spec.unit, sample, estado]


def generate_summary_markdown(
    reports: Iterable[SampleSizeReport],
    include_justification: bool = True,
    observations: Iterable[Observation] | None = None,
) -> str:
    """Return the data summary as a GitHub-flavoured markdown table.

    One row per registry variable. *observations* (a flat iterable of
    :class:`~skrg_ops.samples.Observation`) supplies the collected count for
    categorical variables, which have no numeric sample-size report; pass it so
    ``aircraft_category`` shows how many category rows were observed and is
    labelled a measured categorical sample rather than a suposicion. When
    *include_justification* is true a note with
    :data:`skrg_ops.samples.GO_AROUND_JUSTIFICATION` is appended so the
    go-around assumption is justified inline in the deliverable.
    """
    rows = _rows(reports, observations)
    lines = ["# Resumen de variables de entrada (fuentes de aleatoriedad)", ""]
    lines.append("| " + " | ".join(SUMMARY_COLUMNS) + " |")
    lines.append("| " + " | ".join("---" for _ in SUMMARY_COLUMNS) + " |")
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")
    if include_justification:
        lines.extend(
            [
                "",
                "## Suposiciones a justificar",
                "",
                f"- **go_around_probability**: {GO_AROUND_JUSTIFICATION}",
            ]
        )
    return "\n".join(lines) + "\n"


def generate_summary_csv(
    reports: Iterable[SampleSizeReport],
    observations: Iterable[Observation] | None = None,
) -> str:
    """Return the data summary as CSV text (same rows as the markdown table).

    *observations* supplies the collected count for categorical variables, as in
    :func:`generate_summary_markdown`.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(SUMMARY_COLUMNS)
    for row in _rows(reports, observations):
        writer.writerow(row)
    return buffer.getvalue()
