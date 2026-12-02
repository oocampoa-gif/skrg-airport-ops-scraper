"""Tests for the SQLite/CSV storage layer, run offline against the fixture."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from skrg_ops.opensky import parse_states
from skrg_ops.samples import (
    SOURCE_DERIVED_ADSB,
    SOURCE_HISTORICAL,
    VAR_INTERARRIVAL,
    VAR_TAXI_OUT,
    Observation,
    SampleSizeReport,
)
from skrg_ops.storage import DelayRecord, Operation, Separation, Storage

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "opensky_states_sample.json"


def _parsed_vectors() -> list:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return parse_states(payload)


def test_create_schema_is_idempotent(tmp_path: Path) -> None:
    with Storage(tmp_path / "ops.db") as store:
        store.create_schema()
        store.create_schema()  # second call must not raise
        assert store.count("state_vectors") == 0


def test_state_vectors_round_trip(tmp_path: Path) -> None:
    with Storage(tmp_path / "ops.db") as store:
        store.create_schema()
        vectors = _parsed_vectors()
        inserted = store.insert_state_vectors(vectors, ingest_ts=1700000001)

        assert inserted == len(vectors)
        assert store.count("state_vectors") == len(vectors)

        rows = store.fetch_all("state_vectors")
        taxiing = next(row for row in rows if row["icao24"] == "0a1b2c")
        assert taxiing["callsign"] == "AVA123"
        assert taxiing["on_ground"] == 1
        assert taxiing["latitude"] == pytest.approx(6.1612)
        assert taxiing["ingest_ts"] == 1700000001


def test_operations_separations_delays_round_trip(tmp_path: Path) -> None:
    with Storage(tmp_path / "ops.db") as store:
        store.create_schema()

        op_ids = store.insert_operations(
            [
                Operation(
                    icao24="0a1b2c",
                    callsign="AVA123",
                    op_type="departure",
                    movement_start_ts=1700000000,
                    takeoff_or_touchdown_ts=1700000300,
                    taxi_out_s=300.0,
                    runway="01",
                ),
                Operation(
                    icao24="0a1b2d",
                    callsign="LAN456",
                    op_type="arrival",
                    movement_start_ts=None,
                    takeoff_or_touchdown_ts=1700000420,
                    taxi_out_s=None,
                    runway="19",
                ),
            ]
        )
        assert len(op_ids) == 2
        assert store.count("operations") == 2

        store.insert_separations(
            [
                Separation(
                    prev_op_id=op_ids[0],
                    next_op_id=op_ids[1],
                    delta_seconds=120.0,
                    op_type="mixed",
                ),
                Separation(
                    prev_op_id=op_ids[0],
                    next_op_id=op_ids[1],
                    delta_seconds=None,
                    delta_meters=4200.0,
                    op_type="mixed",
                    kind="geometric",
                ),
            ]
        )
        assert store.count("separations") == 2

        rows = store.fetch_all("separations")
        temporal = next(r for r in rows if r["kind"] == "temporal")
        geometric = next(r for r in rows if r["kind"] == "geometric")
        assert temporal["delta_seconds"] == 120.0
        assert temporal["delta_meters"] is None
        assert geometric["delta_meters"] == 4200.0
        assert geometric["delta_seconds"] is None

        store.insert_delays(
            [
                DelayRecord(
                    flight_id="AV9123",
                    scheduled_ts=1700000000,
                    actual_ts=1700000600,
                    delay_minutes=10.0,
                    source="sample",
                    status="arrived",
                )
            ]
        )
        assert store.count("delays") == 1


def test_parameterized_insert_handles_quote_in_callsign(tmp_path: Path) -> None:
    with Storage(tmp_path / "ops.db") as store:
        store.create_schema()
        store.insert_operations(
            [
                Operation(
                    icao24="0a1b2c",
                    callsign="O'BRIEN; DROP TABLE operations;--",
                    op_type="departure",
                    movement_start_ts=1,
                    takeoff_or_touchdown_ts=2,
                    taxi_out_s=1.0,
                    runway="01",
                )
            ]
        )
        # The table still exists and holds the row with the literal callsign.
        assert store.count("operations") == 1
        row = store.fetch_all("operations")[0]
        assert row["callsign"] == "O'BRIEN; DROP TABLE operations;--"


def test_export_csv_header_and_row_count(tmp_path: Path) -> None:
    csv_path = tmp_path / "state_vectors.csv"
    with Storage(tmp_path / "ops.db") as store:
        store.create_schema()
        vectors = _parsed_vectors()
        store.insert_state_vectors(vectors, ingest_ts=1700000001)
        exported = store.export_csv("state_vectors", csv_path)

    assert exported == len(vectors)

    with csv_path.open(encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        rows = list(reader)

    header = rows[0]
    assert header[0] == "id"
    assert "icao24" in header
    assert "ingest_ts" in header
    assert len(rows) == len(vectors) + 1  # header + data rows


def test_export_csv_rejects_unknown_table(tmp_path: Path) -> None:
    with Storage(tmp_path / "ops.db") as store:
        store.create_schema()
        with pytest.raises(ValueError):
            store.export_csv("not_a_table", tmp_path / "x.csv")


def test_observations_and_sample_size_round_trip(tmp_path: Path) -> None:
    with Storage(tmp_path / "ops.db") as store:
        store.create_schema()

        inserted = store.insert_observations(
            [
                Observation(
                    variable=VAR_INTERARRIVAL,
                    value=120.0,
                    unit="seconds",
                    source=SOURCE_HISTORICAL,
                ),
                Observation(
                    variable=VAR_TAXI_OUT,
                    value=None,
                    unit="category",
                    source=SOURCE_DERIVED_ADSB,
                    flight_id="abc123",
                    category="Large",
                    ts=1700000000,
                ),
            ]
        )
        assert inserted == 2
        assert store.count("observations") == 2

        rows = store.fetch_all("observations")
        cat_row = next(r for r in rows if r["category"] == "Large")
        assert cat_row["flight_id"] == "abc123"
        assert cat_row["value"] is None
        assert cat_row["ts"] == 1700000000

        n = store.insert_sample_size(
            [
                SampleSizeReport(
                    variable=VAR_INTERARRIVAL,
                    n_required=139,
                    n_collected=200,
                    sufficient=True,
                    confidence=0.95,
                    error=10.0,
                )
            ],
            computed_ts=1700000500,
        )
        assert n == 1
        assert store.count("sample_size") == 1
        row = store.fetch_all("sample_size")[0]
        assert row["n_required"] == 139
        assert row["sufficient"] == 1
        assert row["computed_ts"] == 1700000500
