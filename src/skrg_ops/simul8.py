"""Build the Simul8 export bundle: per-variable CSVs + a mapping document.

Simul8 needs, for each stochastic input, (a) the empirical sample to load and
(b) a decision on which distribution drives which part of the model. This module
writes the per-variable observation CSVs (via :mod:`skrg_ops.exports`) and
generates a markdown document mapping, for every variable in the
:data:`skrg_ops.samples.VARIABLES` registry:

    variable -> candidate distribution(s) -> where it is used in Simul8

and ties each input to the simulation's measures of performance (retraso
promedio, tiempos de espera de cola, utilizacion de pista, longitud de cola,
operaciones por hora). Where the user has run the generated R (see
:mod:`skrg_ops.rscript`) and obtained fitted parameters, the document explains
the format to paste them into Simul8 (distribution name + parameter slots).

Stdlib only.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from .exports import export_observation_csvs, observation_csv_name
from .rscript import candidate_distributions
from .samples import (
    VAR_AIRCRAFT_CATEGORY,
    VAR_GO_AROUND,
    VAR_INTERARRIVAL,
    VAR_INTERDEPARTURE,
    VAR_OCCUPANCY_LANDING,
    VAR_OCCUPANCY_TAKEOFF,
    VAR_TAXI_IN,
    VAR_TAXI_OUT,
    VARIABLES,
    Observation,
)

__all__ = [
    "SIMUL8_USAGE",
    "PERFORMANCE_MEASURES",
    "generate_simul8_mapping_markdown",
    "write_simul8_bundle",
]

# Where each variable plugs into the Simul8 model.
SIMUL8_USAGE: dict[str, str] = {
    VAR_INTERARRIVAL: (
        "llegadas: tiempo entre llegadas (inter-arrival) en el Work Entry Point "
        "de aterrizajes"
    ),
    VAR_INTERDEPARTURE: (
        "llegadas: tiempo entre solicitudes de despegue en el Work Entry Point "
        "de despegues"
    ),
    VAR_OCCUPANCY_LANDING: (
        "servicio de pista: tiempo de servicio (runway occupancy) de la "
        "actividad de aterrizaje"
    ),
    VAR_OCCUPANCY_TAKEOFF: (
        "servicio de pista: tiempo de servicio (runway occupancy) de la "
        "actividad de despegue"
    ),
    VAR_TAXI_IN: "rodaje: tiempo de servicio de la actividad de rodaje de entrada (taxi-in)",
    VAR_TAXI_OUT: "rodaje: tiempo de servicio de la actividad de rodaje de salida (taxi-out)",
    VAR_AIRCRAFT_CATEGORY: (
        "tipo de avion: Label/atributo del item que modula la separacion y el "
        "tiempo de servicio por categoria"
    ),
    VAR_GO_AROUND: (
        "go-around: rama de probabilidad (suposicion etiquetada) que reencola el "
        "aterrizaje como motor y al aire"
    ),
}

# Measures of performance each input feeds (ties inputs to the rubric metrics).
PERFORMANCE_MEASURES: dict[str, str] = {
    VAR_INTERARRIVAL: (
        "operaciones por hora, longitud de cola de aterrizaje, tiempos de espera "
        "de cola aterrizaje"
    ),
    VAR_INTERDEPARTURE: (
        "operaciones por hora, longitud de cola de despegue, tiempos de espera "
        "de cola despegue"
    ),
    VAR_OCCUPANCY_LANDING: "utilizacion de pista, tiempos de espera de cola aterrizaje",
    VAR_OCCUPANCY_TAKEOFF: "utilizacion de pista, tiempos de espera de cola despegue",
    VAR_TAXI_IN: "retraso promedio, tiempos de espera de cola aterrizaje",
    VAR_TAXI_OUT: "retraso promedio, tiempos de espera de cola despegue",
    VAR_AIRCRAFT_CATEGORY: "utilizacion de pista, tiempos de espera de cola (via separacion)",
    VAR_GO_AROUND: "retraso promedio, longitud de cola, utilizacion de pista",
}


def _distribution_cell(variable: str) -> str:
    candidates = candidate_distributions(variable)
    if candidates:
        return "candidatas: " + ", ".join(candidates)
    return f"no ajustable ({VARIABLES[variable].distribution_hint})"


def generate_simul8_mapping_markdown(
    fitted_params: Mapping[str, str] | None = None,
) -> str:
    """Return the variable -> distribution -> Simul8-usage mapping as markdown.

    One row per registry variable, with the candidate distributions pulled from
    :func:`skrg_ops.rscript.candidate_distributions` (which reads the registry
    hint), the Simul8 usage from :data:`SIMUL8_USAGE`, the source CSV name and
    the measures of performance the input feeds. When *fitted_params* maps a
    variable name to a parameter string (obtained by running the generated R),
    that string is shown in the Parametros ajustados column; otherwise a
    placeholder reminds the user to run R first.
    """
    fitted = dict(fitted_params or {})
    columns = [
        "Variable",
        "CSV",
        "Distribucion",
        "Uso en Simul8",
        "Medidas de desempeno",
        "Parametros ajustados",
    ]
    lines = [
        "# Mapeo de variables a Simul8",
        "",
        (
            "Para cada fuente de aleatoriedad: la distribucion candidata, donde se "
            "usa en el modelo de Simul8 y las medidas de desempeno que alimenta. "
            "Cargue cada CSV de observaciones en la distribucion correspondiente."
        ),
        "",
        "| " + " | ".join(columns) + " |",
        "| " + " | ".join("---" for _ in columns) + " |",
    ]
    for variable in VARIABLES:
        usage = SIMUL8_USAGE.get(variable, "")
        measures = PERFORMANCE_MEASURES.get(variable, "")
        params = fitted.get(variable, "pendiente: ejecutar el script R de ajuste")
        lines.append(
            "| "
            + " | ".join(
                [
                    variable,
                    observation_csv_name(variable),
                    _distribution_cell(variable),
                    usage,
                    measures,
                    params,
                ]
            )
            + " |"
        )
    lines.extend(
        [
            "",
            "## Como pegar los parametros ajustados en Simul8",
            "",
            (
                "Tras ejecutar el script R de ajuste (library(fitdistrplus), "
                "fitdist, gofstat) elija la distribucion con mejor bondad de "
                "ajuste (Kolmogorov-Smirnov, chi-cuadrado, Anderson-Darling) y "
                "copie sus parametros en la casilla de distribucion de Simul8:"
            ),
            "",
            "- Exponential -> media = 1 / rate",
            "- Gamma -> shape, scale (= 1 / rate)",
            "- Lognormal -> meanlog, sdlog",
            "- Weibull -> shape, scale",
            "- Normal -> mean, sd",
        ]
    )
    return "\n".join(lines) + "\n"


def write_simul8_bundle(
    observations_by_variable: Mapping[str, list[Observation]],
    out_dir: str | Path,
    fitted_params: Mapping[str, str] | None = None,
) -> list[Path]:
    """Write the per-variable CSVs + the mapping markdown under *out_dir*.

    Returns the list of written paths (the CSVs first, then
    ``simul8_mapping.md``). Reuses :func:`skrg_ops.exports.export_observation_csvs`
    so the CSV naming stays consistent with the R scripts.
    """
    out = Path(out_dir)
    paths = export_observation_csvs(observations_by_variable, out)
    mapping_path = out / "simul8_mapping.md"
    mapping_path.write_text(
        generate_simul8_mapping_markdown(fitted_params), encoding="utf-8"
    )
    paths.append(mapping_path)
    return paths
