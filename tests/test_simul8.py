"""Tests for simul8.py: the Simul8 mapping markdown + export bundle."""

from __future__ import annotations

from pathlib import Path

from skrg_ops.exports import observation_csv_name
from skrg_ops.samples import (
    SOURCE_HISTORICAL,
    UNIT_SECONDS,
    VAR_GO_AROUND,
    VAR_INTERARRIVAL,
    VAR_OCCUPANCY_LANDING,
    VARIABLES,
    Observation,
)
from skrg_ops.simul8 import (
    generate_simul8_mapping_markdown,
    write_simul8_bundle,
)


def test_mapping_names_every_variable_and_usage() -> None:
    md = generate_simul8_mapping_markdown()
    for variable in VARIABLES:
        assert variable in md
    # Each Simul8 usage keyword appears.
    assert "llegadas" in md
    assert "servicio de pista" in md
    assert "rodaje" in md
    assert "tipo de avion" in md
    assert "go-around" in md


def test_mapping_ties_to_performance_measures() -> None:
    md = generate_simul8_mapping_markdown()
    assert "retraso promedio" in md
    assert "tiempos de espera de cola" in md
    assert "utilizacion de pista" in md
    assert "longitud de cola" in md
    assert "operaciones por hora" in md


def test_mapping_lists_candidate_distributions() -> None:
    md = generate_simul8_mapping_markdown()
    inter_line = next(
        line for line in md.splitlines() if line.startswith(f"| {VAR_INTERARRIVAL} ")
    )
    assert "exp" in inter_line and "gamma" in inter_line
    occ_line = next(
        line for line in md.splitlines() if line.startswith(f"| {VAR_OCCUPANCY_LANDING} ")
    )
    assert "gamma" in occ_line and "lnorm" in occ_line and "weibull" in occ_line


def test_mapping_documents_fitted_params_when_provided() -> None:
    md = generate_simul8_mapping_markdown({VAR_INTERARRIVAL: "exp rate=0.01"})
    inter_line = next(
        line for line in md.splitlines() if line.startswith(f"| {VAR_INTERARRIVAL} ")
    )
    assert "exp rate=0.01" in inter_line
    # Without fitted params the default placeholder tells the user to run R.
    assert "ejecutar el script R" in md


def test_write_bundle_creates_per_variable_csvs_and_mapping(tmp_path: Path) -> None:
    observations = {
        VAR_INTERARRIVAL: [
            Observation(
                variable=VAR_INTERARRIVAL,
                value=120.0,
                unit=UNIT_SECONDS,
                source=SOURCE_HISTORICAL,
            )
        ],
    }
    paths = write_simul8_bundle(observations, tmp_path)

    # One CSV per registry variable, plus the mapping markdown.
    for variable in VARIABLES:
        csv_path = tmp_path / observation_csv_name(variable)
        assert csv_path.exists()
    mapping_path = tmp_path / "simul8_mapping.md"
    assert mapping_path in paths
    assert mapping_path.exists()

    # The populated variable's CSV carries the value; empties are header-only.
    inter_csv = (tmp_path / observation_csv_name(VAR_INTERARRIVAL)).read_text(encoding="utf-8")
    assert "value" in inter_csv.splitlines()[0]
    assert "120" in inter_csv
    empty_csv = (tmp_path / observation_csv_name(VAR_GO_AROUND)).read_text(encoding="utf-8")
    assert len(empty_csv.strip().splitlines()) == 1  # header only
