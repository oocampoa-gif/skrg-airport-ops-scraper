"""Tests for samples.py: variable registry, per-variable derivation, sample size.

Runs fully offline against committed fixtures (the FEAT-002 flight samples and
the FEAT-001 demo track) and hand-computed statistics. No network, stdlib only.
"""

from __future__ import annotations

import json
import math
import statistics
from pathlib import Path

from skrg_ops.config import (
    AirportConfig,
    BoundingBox,
    Config,
    Gate,
    RunwayConfig,
    SamplingConfig,
    SeparationConfig,
    SimulationConfig,
    TaxiTimeConfig,
    Threshold,
)
from skrg_ops.historical import parse_flights, parse_track
from skrg_ops.opensky import StateVector, parse_states
from skrg_ops.samples import (
    GO_AROUND_JUSTIFICATION,
    N_REQUIRED_UNDETERMINED,
    NUMERIC_VARIABLES,
    SOURCE_ASSUMPTION,
    SOURCE_DERIVED_ADSB,
    SOURCE_HISTORICAL,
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
    build_sample_size_report,
    category_label,
    derive_aircraft_category,
    derive_interarrival_landing,
    derive_interdeparture_request,
    derive_runway_occupancy,
    derive_taxi_in,
    derive_taxi_in_from_tracks,
    derive_taxi_out,
    descriptive_stats,
    go_around_observations,
    sample_size_for,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _config() -> Config:
    return Config(
        airport=AirportConfig(icao="SKRG", lat=6.1645, lon=-75.4231, elevation_m=2142.0),
        bounding_box=BoundingBox(lamin=5.95, lamax=6.40, lomin=-75.65, lomax=-75.20),
        runway=RunwayConfig(
            name="01/19",
            thresholds={
                "01": Threshold(name="01", lat=6.1545, lon=-75.4280),
                "19": Threshold(name="19", lat=6.1745, lon=-75.4182),
            },
            gates=[Gate(name="G1", lat=6.1660, lon=-75.4245)],
        ),
        separation=SeparationConfig(min_temporal_seconds=60.0, min_geometric_m=3000.0),
        simulation=SimulationConfig(
            num_runways=[1, 2],
            taxi_time_s=TaxiTimeConfig(default=300.0, min=120.0, max=600.0),
        ),
        sampling=SamplingConfig(confidence=0.95, error=10.0),
    )


def _load_flights(name: str, op_type: str):
    payload = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return parse_flights(payload, op_type)


def _load_states(name: str) -> list[StateVector]:
    payload = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return parse_states(payload)


def _load_track(name: str):
    payload = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return parse_track(payload)


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------
def test_registry_is_single_source_of_truth() -> None:
    expected = {
        VAR_INTERARRIVAL,
        VAR_INTERDEPARTURE,
        VAR_OCCUPANCY_LANDING,
        VAR_OCCUPANCY_TAKEOFF,
        VAR_TAXI_IN,
        VAR_TAXI_OUT,
        VAR_AIRCRAFT_CATEGORY,
        VAR_GO_AROUND,
    }
    assert set(VARIABLES) == expected
    for spec in VARIABLES.values():
        assert spec.description
        assert spec.unit
        assert spec.source in (SOURCE_HISTORICAL, SOURCE_DERIVED_ADSB, SOURCE_ASSUMPTION)
        assert spec.distribution_hint

    # Numeric variables exclude the categorical and the assumption.
    assert VAR_AIRCRAFT_CATEGORY not in NUMERIC_VARIABLES
    assert VAR_GO_AROUND not in NUMERIC_VARIABLES
    assert VAR_INTERARRIVAL in NUMERIC_VARIABLES


# ---------------------------------------------------------------------------
# Inter-arrival / inter-departure derivation
# ---------------------------------------------------------------------------
def test_interarrival_landing_successive_differences() -> None:
    arrivals = _load_flights("opensky_flights_arrival_sample.json", "arrival")
    observations = derive_interarrival_landing(arrivals)
    # lastSeen are 1700004800 and 1700014600 -> one gap.
    assert [o.value for o in observations] == [1700014600 - 1700004800]
    assert all(o.variable == VAR_INTERARRIVAL for o in observations)
    assert all(o.source == SOURCE_HISTORICAL for o in observations)


def test_interdeparture_request_successive_differences() -> None:
    departures = _load_flights("opensky_flights_departure_sample.json", "departure")
    observations = derive_interdeparture_request(departures)
    # firstSeen are 1700000000, 1700010000, 1700020000 -> two gaps of 10000.
    assert [o.value for o in observations] == [10000.0, 10000.0]
    assert all(o.variable == VAR_INTERDEPARTURE for o in observations)


def test_interarrival_requires_two_points_else_zero() -> None:
    departures = _load_flights("opensky_flights_departure_sample.json", "departure")
    # No arrivals among departures -> zero inter-arrival observations.
    assert derive_interarrival_landing(departures) == []


# ---------------------------------------------------------------------------
# Taxi-out reuses metrics
# ---------------------------------------------------------------------------
def test_taxi_out_reuses_metrics_and_matches_demo_track() -> None:
    states = _load_states("opensky_demo_track.json")
    observations = derive_taxi_out(states, _config())
    values = sorted(o.value for o in observations if o.value is not None)
    # Demo-track departures: AVA201 160s, AVA202 100s, AVA203 100s.
    assert values == [100.0, 100.0, 160.0]
    assert all(o.variable == VAR_TAXI_OUT for o in observations)
    assert all(o.source == SOURCE_DERIVED_ADSB for o in observations)


# ---------------------------------------------------------------------------
# Variables with no derivable data emit zero observations (never fabricated)
# ---------------------------------------------------------------------------
def test_taxi_in_snapshot_path_and_occupancy_emit_zero_and_are_tagged() -> None:
    states = _load_states("opensky_demo_track.json")
    config = _config()
    # The instantaneous snapshot path still cannot measure taxi-in -> zero.
    assert derive_taxi_in(states, config) == []
    assert derive_runway_occupancy(states, config, "arrival") == []
    assert derive_runway_occupancy(states, config, "departure") == []
    # The registry (not fabricated data) flags these as derived_adsb.
    assert VARIABLES[VAR_TAXI_IN].source == SOURCE_DERIVED_ADSB
    assert VARIABLES[VAR_OCCUPANCY_LANDING].source == SOURCE_DERIVED_ADSB
    assert VARIABLES[VAR_OCCUPANCY_TAKEOFF].source == SOURCE_DERIVED_ADSB


# ---------------------------------------------------------------------------
# Taxi-in IS derived from /tracks/all trajectories (fifth real-data source)
# ---------------------------------------------------------------------------
def test_taxi_in_from_tracks_measures_touchdown_to_stand() -> None:
    track = _load_track("opensky_tracks_arrival_sample.json")
    config = _config()
    observations = derive_taxi_in_from_tracks([track], config)
    # Touchdown is the first airborne->ground flip at t=1700050200; the test
    # config gate G1 sits at ~6.1660/-75.4245, reached on the ground roll at
    # t=1700050380 -> taxi-in 180 s (the first on-ground waypoint within radius).
    assert [o.value for o in observations] == [180.0]
    obs = observations[0]
    assert obs.variable == VAR_TAXI_IN
    assert obs.unit == "seconds"
    assert obs.source == SOURCE_DERIVED_ADSB
    assert obs.flight_id == track.icao24
    assert obs.ts == 1700050200


def test_taxi_in_from_tracks_needs_a_touchdown() -> None:
    # The departure-shaped track (ends airborne, no airborne->ground flip) yields
    # nothing: taxi-in is never fabricated for a track without a landing.
    track = _load_track("opensky_tracks_sample.json")
    assert derive_taxi_in_from_tracks([track], _config()) == []


def test_taxi_in_from_tracks_needs_a_gate_in_range() -> None:
    # With no configured gate the stand instant is unknown -> zero observations.
    config = _config()
    no_gate = Config(
        airport=config.airport,
        bounding_box=config.bounding_box,
        runway=RunwayConfig(
            name=config.runway.name,
            thresholds=config.runway.thresholds,
            gates=[],
        ),
        separation=config.separation,
        simulation=config.simulation,
        sampling=config.sampling,
    )
    track = _load_track("opensky_tracks_arrival_sample.json")
    assert derive_taxi_in_from_tracks([track], no_gate) == []


def test_aircraft_category_zero_when_absent_in_demo_track() -> None:
    # The 17-field demo-track fixture carries no category field -> None -> zero.
    states = _load_states("opensky_demo_track.json")
    assert derive_aircraft_category(states) == []


def test_aircraft_category_uses_opensky_category_when_present() -> None:
    states = [
        StateVector(
            icao24="abc123",
            callsign="AVA1",
            origin_country="Colombia",
            time_position=1,
            last_contact=1,
            longitude=-75.4,
            latitude=6.1,
            baro_altitude=None,
            on_ground=True,
            velocity=0.0,
            true_track=None,
            vertical_rate=None,
            geo_altitude=None,
            squawk=None,
            spi=False,
            position_source=0,
            category=4,
        ),
        # Second sample of the same aircraft: first seen wins, no duplicate.
        StateVector(
            icao24="abc123",
            callsign="AVA1",
            origin_country="Colombia",
            time_position=2,
            last_contact=2,
            longitude=-75.4,
            latitude=6.1,
            baro_altitude=None,
            on_ground=True,
            velocity=0.0,
            true_track=None,
            vertical_rate=None,
            geo_altitude=None,
            squawk=None,
            spi=False,
            position_source=0,
            category=4,
        ),
        # category 0 -> no usable type -> skipped.
        StateVector(
            icao24="def456",
            callsign="LAN2",
            origin_country="Chile",
            time_position=3,
            last_contact=3,
            longitude=-75.4,
            latitude=6.1,
            baro_altitude=None,
            on_ground=True,
            velocity=0.0,
            true_track=None,
            vertical_rate=None,
            geo_altitude=None,
            squawk=None,
            spi=False,
            position_source=0,
            category=0,
        ),
    ]
    observations = derive_aircraft_category(states)
    assert [o.flight_id for o in observations] == ["abc123"]
    assert observations[0].category == "Large"
    assert observations[0].value is None
    assert observations[0].variable == VAR_AIRCRAFT_CATEGORY


def test_category_label_mapping() -> None:
    assert category_label(2) == "Light"
    assert category_label(6) == "Heavy"
    assert category_label(0) is None
    assert category_label(1) is None
    assert category_label(None) is None


# ---------------------------------------------------------------------------
# Go-around is only a declared assumption with zero observations
# ---------------------------------------------------------------------------
def test_go_around_is_assumption_only() -> None:
    assert go_around_observations() == []
    spec = VARIABLES[VAR_GO_AROUND]
    assert spec.source == SOURCE_ASSUMPTION
    assert spec.numeric is False
    assert GO_AROUND_JUSTIFICATION  # justification string present


# ---------------------------------------------------------------------------
# Sample size and descriptive stats
# ---------------------------------------------------------------------------
def test_sample_size_for_hand_computed() -> None:
    # s=60, E=10, 95% -> ceil((1.96*60/10)^2) = ceil(138.2976) = 139.
    assert sample_size_for(60.0, 10.0, 0.95) == 139
    assert sample_size_for(60.0, 10.0, 0.95) == math.ceil((1.96 * 60 / 10) ** 2)


def test_sample_size_z_per_confidence() -> None:
    assert sample_size_for(60.0, 10.0, 0.90) == math.ceil((1.645 * 60 / 10) ** 2)
    assert sample_size_for(60.0, 10.0, 0.99) == math.ceil((2.576 * 60 / 10) ** 2)


def test_descriptive_stats_matches_statistics_module() -> None:
    values = [10.0, 20.0, 30.0, 40.0, 50.0]
    stats = descriptive_stats(values)
    assert stats.n == 5
    assert stats.mean == statistics.fmean(values)
    assert stats.stddev == statistics.stdev(values)
    assert stats.median == statistics.median(values)
    q1, _med, q3 = statistics.quantiles(values, n=4)
    assert stats.q1 == q1
    assert stats.q3 == q3
    assert stats.min == 10.0
    assert stats.max == 50.0


def test_descriptive_stats_thin_sample() -> None:
    assert descriptive_stats([]).n == 0
    one = descriptive_stats([5.0])
    assert one.n == 1
    assert one.stddev is None
    assert one.q1 is None


def test_build_sample_size_report_sufficiency() -> None:
    # Build a sample with low spread so the required n is small and satisfied.
    values = [100.0, 101.0, 100.0, 99.0, 100.0, 101.0]
    obs = {
        VAR_INTERARRIVAL: [
            Observation(VAR_INTERARRIVAL, v, "seconds", SOURCE_HISTORICAL) for v in values
        ]
    }
    reports = build_sample_size_report(obs, confidence=0.95, error=10.0)
    by_var = {r.variable: r for r in reports}

    inter = by_var[VAR_INTERARRIVAL]
    stddev = statistics.stdev(values)
    assert inter.n_required == sample_size_for(stddev, 10.0, 0.95)
    assert inter.n_collected == len(values)
    assert inter.sufficient is (len(values) >= inter.n_required)

    # Only numeric variables get a report; category/go-around excluded.
    assert set(by_var) == set(NUMERIC_VARIABLES)
    assert VAR_AIRCRAFT_CATEGORY not in by_var
    assert VAR_GO_AROUND not in by_var


def test_build_sample_size_report_empty_sample_fails_closed() -> None:
    # Zero-observation stubs (runway occupancy, taxi-in before track extraction)
    # must NOT read as sufficient: required-n is undetermined and the variable is
    # reported NOT sufficient. This is the fix for the "0 / 0 (suficiente)" defect.
    reports = build_sample_size_report({}, confidence=0.95, error=10.0)
    for report in reports:
        assert report.n_collected == 0
        assert report.n_required == N_REQUIRED_UNDETERMINED
        assert report.undetermined is True
        assert report.sufficient is False


def test_build_sample_size_report_single_observation_fails_closed() -> None:
    # A single observation has no computable stdev; required-n stays undetermined
    # and the variable is NOT sufficient (fail closed), never trivially satisfied.
    obs = {
        VAR_INTERARRIVAL: [Observation(VAR_INTERARRIVAL, 42.0, "seconds", SOURCE_HISTORICAL)]
    }
    reports = build_sample_size_report(obs, confidence=0.95, error=10.0)
    inter = next(r for r in reports if r.variable == VAR_INTERARRIVAL)
    assert inter.n_collected == 1
    assert inter.n_required == N_REQUIRED_UNDETERMINED
    assert inter.sufficient is False


def test_build_sample_size_report_zero_variance_fails_closed() -> None:
    # A pre-sample with two or more observations but a degenerate (zero) stddev
    # (all values coincide) must NOT read as sufficient. Without the guard
    # sample_size_for returns n_required=0 and n_collected >= 0 is trivially
    # true, re-opening the "required 0 (sufficient)" fail-open at the zero-
    # variance boundary. Required-n stays undetermined and sufficient is False.
    values = [10000.0, 10000.0]
    assert statistics.stdev(values) == 0.0
    obs = {
        VAR_INTERARRIVAL: [
            Observation(VAR_INTERARRIVAL, v, "seconds", SOURCE_HISTORICAL) for v in values
        ]
    }
    reports = build_sample_size_report(obs, confidence=0.95, error=10.0)
    inter = next(r for r in reports if r.variable == VAR_INTERARRIVAL)
    assert inter.n_collected == 2
    assert inter.n_required == N_REQUIRED_UNDETERMINED
    assert inter.undetermined is True
    assert inter.sufficient is False
