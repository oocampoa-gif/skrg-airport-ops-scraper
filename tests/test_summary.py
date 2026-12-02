"""Tests for summary.py: the data summary table (markdown + CSV)."""

from __future__ import annotations

import csv
import io

from skrg_ops.samples import (
    GO_AROUND_JUSTIFICATION,
    N_REQUIRED_UNDETERMINED,
    SOURCE_DERIVED_ADSB,
    UNIT_CATEGORY,
    VAR_AIRCRAFT_CATEGORY,
    VAR_GO_AROUND,
    VAR_INTERARRIVAL,
    VAR_OCCUPANCY_LANDING,
    VAR_TAXI_OUT,
    VARIABLES,
    Observation,
    SampleSizeReport,
)
from skrg_ops.summary import (
    SUMMARY_COLUMNS,
    generate_summary_csv,
    generate_summary_markdown,
    source_label,
)


def _reports() -> list[SampleSizeReport]:
    return [
        SampleSizeReport(
            variable=VAR_INTERARRIVAL,
            n_required=100,
            n_collected=120,
            sufficient=True,
            confidence=0.95,
            error=10.0,
        ),
        SampleSizeReport(
            variable=VAR_TAXI_OUT,
            n_required=47,
            n_collected=3,
            sufficient=False,
            confidence=0.95,
            error=10.0,
        ),
    ]


def test_markdown_lists_every_registry_variable() -> None:
    md = generate_summary_markdown(_reports())
    for variable in VARIABLES:
        assert variable in md
    # Header columns present.
    for column in SUMMARY_COLUMNS:
        assert column in md


def test_markdown_tags_sources_correctly() -> None:
    md = generate_summary_markdown(_reports())
    assert "OpenSky historico" in md
    assert "derivado ADS-B" in md
    assert source_label(VARIABLES[VAR_GO_AROUND].source) == "suposicion"


def test_go_around_flagged_as_suposicion() -> None:
    md = generate_summary_markdown(_reports())
    # Go-around line must carry the suposicion source and a justified status.
    go_line = next(line for line in md.splitlines() if line.startswith(f"| {VAR_GO_AROUND} "))
    assert "suposicion" in go_line
    assert "suposicion a justificar" in go_line
    # The justification text is appended inline.
    assert GO_AROUND_JUSTIFICATION in md


def test_status_reflects_sufficiency() -> None:
    md = generate_summary_markdown(_reports())
    inter_line = next(
        line for line in md.splitlines() if line.startswith(f"| {VAR_INTERARRIVAL} ")
    )
    taxi_line = next(line for line in md.splitlines() if line.startswith(f"| {VAR_TAXI_OUT} "))
    assert "suficiente" in inter_line
    assert "120 / 100" in inter_line
    assert "insuficiente" in taxi_line
    assert "3 / 47" in taxi_line


def test_empty_numeric_variable_reported_insuficiente_not_suficiente() -> None:
    # A zero-observation numeric stub (undetermined required-n) must read as NOT
    # sufficient, never "0 / 0 (suficiente)". This is the fix for issue 1/4.
    reports = [
        SampleSizeReport(
            variable=VAR_OCCUPANCY_LANDING,
            n_required=N_REQUIRED_UNDETERMINED,
            n_collected=0,
            sufficient=False,
            confidence=0.95,
            error=10.0,
        )
    ]
    md = generate_summary_markdown(reports)
    occ_line = next(
        line for line in md.splitlines() if line.startswith(f"| {VAR_OCCUPANCY_LANDING} ")
    )
    estado = occ_line.rstrip(" |").rsplit("|", 1)[-1].strip()
    assert estado == "insuficiente"  # not the "suficiente" status
    assert "0 / pendiente" in occ_line
    assert "0 / 0" not in occ_line


def test_aircraft_category_measured_shows_count_and_not_suposicion() -> None:
    # aircraft_category carries real derived category rows: it must show the
    # collected count and be labelled a measured categorical sample, keeping its
    # real Fuente "derivado ADS-B" (fix for issue 2/5), not "suposicion".
    observations = [
        Observation(
            VAR_AIRCRAFT_CATEGORY, None, UNIT_CATEGORY, SOURCE_DERIVED_ADSB, category="Large"
        ),
        Observation(
            VAR_AIRCRAFT_CATEGORY, None, UNIT_CATEGORY, SOURCE_DERIVED_ADSB, category="Heavy"
        ),
    ]
    md = generate_summary_markdown(_reports(), observations=observations)
    cat_line = next(
        line for line in md.splitlines() if line.startswith(f"| {VAR_AIRCRAFT_CATEGORY} ")
    )
    assert "derivado ADS-B" in cat_line
    assert "muestra categorica" in cat_line
    assert "suposicion a justificar" not in cat_line
    assert "2 / -" in cat_line  # collected count surfaced


def test_aircraft_category_without_observations_is_insuficiente() -> None:
    md = generate_summary_markdown(_reports())
    cat_line = next(
        line for line in md.splitlines() if line.startswith(f"| {VAR_AIRCRAFT_CATEGORY} ")
    )
    assert "insuficiente" in cat_line
    assert "0 / -" in cat_line


def test_csv_has_header_and_one_row_per_variable() -> None:
    text = generate_summary_csv(_reports())
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == SUMMARY_COLUMNS
    data_rows = rows[1:]
    assert len(data_rows) == len(VARIABLES)
    variables_in_csv = {row[0] for row in data_rows}
    assert variables_in_csv == set(VARIABLES)
    # Go-around row tagged suposicion in the CSV too.
    go_row = next(row for row in data_rows if row[0] == VAR_GO_AROUND)
    assert go_row[2] == "suposicion"
    assert "suposicion" in go_row[5]
