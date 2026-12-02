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


def source_label(source: str) -> str:
    """Return the Fuente/Metodo label for a registry *source* tag."""
    return _SOURCE_LABELS.get(source, source)


def _rows(
    reports: Iterable[SampleSizeReport],
) -> list[list[str]]:
    report_by_variable: dict[str, SampleSizeReport] = {r.variable: r for r in reports}
    rows: list[list[str]] = []
    for variable, spec in VARIABLES.items():
        rows.append(_row_for(variable, spec, report_by_variable.get(variable)))
    return rows


def _row_for(
    variable: str,
    spec: VariableSpec,
    report: SampleSizeReport | None,
) -> list[str]:
    fuente = source_label(spec.source)
    if spec.source == SOURCE_ASSUMPTION:
        sample = "-"
        estado = _STATUS_ASSUMPTION
    elif report is None:
        # Numeric-but-unreported should not happen, categorical lands here.
        sample = "-"
        estado = _STATUS_ASSUMPTION if not spec.numeric else _STATUS_INSUFFICIENT
    else:
        sample = f"{report.n_collected} / {report.n_required}"
        estado = _STATUS_SUFFICIENT if report.sufficient else _STATUS_INSUFFICIENT
    return [variable, spec.description, fuente, spec.unit, sample, estado]


def generate_summary_markdown(
    reports: Iterable[SampleSizeReport],
    include_justification: bool = True,
) -> str:
    """Return the data summary as a GitHub-flavoured markdown table.

    One row per registry variable. When *include_justification* is true a note
    with :data:`skrg_ops.samples.GO_AROUND_JUSTIFICATION` is appended so the
    go-around assumption is justified inline in the deliverable.
    """
    rows = _rows(reports)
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


def generate_summary_csv(reports: Iterable[SampleSizeReport]) -> str:
    """Return the data summary as CSV text (same rows as the markdown table)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(SUMMARY_COLUMNS)
    for row in _rows(reports):
        writer.writerow(row)
    return buffer.getvalue()
