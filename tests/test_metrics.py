"""Tests for metrics derivation, run offline on synthetic trajectories.

Also reuses the committed OpenSky fixture to exercise detection on real-shaped
state vectors.
"""

from __future__ import annotations

import json
from pathlib import Path

from skrg_ops.config import (
    AirportConfig,
    BoundingBox,
    Config,
    Gate,
    RunwayConfig,
    SeparationConfig,
    SimulationConfig,
    TaxiTimeConfig,
    Threshold,
)
from skrg_ops.metrics import (
    ARRIVAL,
    DEPARTURE,
    detect_operations,
    geometric_separation,
    geometric_separations,
    is_geometric_violation,
    is_separation_violation,
    runway_utilization,
    taxi_out_seconds,
    temporal_separations,
    wait_times,
)
from skrg_ops.opensky import StateVector, parse_states
from skrg_ops.storage import Operation

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "opensky_states_sample.json"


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
    )


def _state(
    icao24: str,
    ts: int,
    *,
    on_ground: bool,
    velocity: float,
    lat: float = 6.1545,
    lon: float = -75.4280,
    vertical_rate: float = 0.0,
    callsign: str | None = None,
) -> StateVector:
    return StateVector(
        icao24=icao24,
        callsign=callsign,
        origin_country="Colombia",
        time_position=ts,
        last_contact=ts,
        longitude=lon,
        latitude=lat,
        baro_altitude=None,
        on_ground=on_ground,
        velocity=velocity,
        true_track=None,
        vertical_rate=vertical_rate,
        geo_altitude=None,
        squawk=None,
        spi=False,
        position_source=0,
    )


def _departure_trajectory(icao24: str, start_ts: int) -> list[StateVector]:
    """Stationary at stand, starts moving, taxis, then becomes airborne."""
    return [
        _state(icao24, start_ts, on_ground=True, velocity=0.0),
        _state(icao24, start_ts + 30, on_ground=True, velocity=5.0),  # movement start
        _state(icao24, start_ts + 120, on_ground=True, velocity=9.0),  # taxiing
        _state(icao24, start_ts + 200, on_ground=False, velocity=75.0, vertical_rate=8.0),
    ]


def test_detect_departure_with_taxi_out() -> None:
    states = _departure_trajectory("abc001", 1_000_000)
    ops = detect_operations(states, _config())

    assert len(ops) == 1
    op = ops[0]
    assert op.op_type == DEPARTURE
    assert op.movement_start_ts == 1_000_030
    assert op.takeoff_or_touchdown_ts == 1_000_200
    # taxi-out = takeoff (1_000_200) - movement start (1_000_030) = 170 s
    assert op.taxi_out_s == 170.0


def test_taxi_out_ends_at_start_of_takeoff_roll() -> None:
    """Taxi-out must end at the START of the takeoff roll (first on-ground
    sample crossing the roll-start speed), not at liftoff. Here movement starts
    at +30 and the roll starts at +150 (45 m/s while still on_ground); liftoff
    at +210 must NOT be the endpoint."""
    icao24 = "roll01"
    start = 3_000_000
    states = [
        _state(icao24, start, on_ground=True, velocity=0.0),
        _state(icao24, start + 30, on_ground=True, velocity=5.0),  # movement start
        _state(icao24, start + 90, on_ground=True, velocity=10.0),  # taxiing
        _state(icao24, start + 150, on_ground=True, velocity=45.0),  # ROLL START
        _state(icao24, start + 210, on_ground=False, velocity=80.0, vertical_rate=9.0),  # liftoff
    ]
    ops = detect_operations(states, _config())

    assert len(ops) == 1
    op = ops[0]
    assert op.op_type == DEPARTURE
    assert op.movement_start_ts == start + 30
    # Runway event is the roll start (+150), NOT liftoff (+210).
    assert op.takeoff_or_touchdown_ts == start + 150
    # taxi-out = roll start (150) - movement start (30) = 120 s.
    assert op.taxi_out_s == 120.0


def test_detect_arrival_with_touchdown() -> None:
    icao24 = "abc002"
    start = 2_000_000
    states = [
        _state(icao24, start, on_ground=False, velocity=90.0, lat=6.18, lon=-75.42),
        _state(icao24, start + 40, on_ground=False, velocity=70.0, lat=6.175, lon=-75.419),
        _state(icao24, start + 80, on_ground=True, velocity=40.0, lat=6.1745, lon=-75.4182),
    ]
    ops = detect_operations(states, _config())

    assert len(ops) == 1
    op = ops[0]
    assert op.op_type == ARRIVAL
    assert op.takeoff_or_touchdown_ts == start + 80
    assert op.taxi_out_s is None


def test_taxi_out_seconds_missing_inputs() -> None:
    assert taxi_out_seconds(None, 100) is None
    assert taxi_out_seconds(100, None) is None
    assert taxi_out_seconds(100, 90) is None  # negative -> None
    assert taxi_out_seconds(100, 260) == 160.0


def test_temporal_separation_90s_no_violation() -> None:
    config = _config()
    states = _departure_trajectory("dep001", 1_000_000)
    # Second departure takes off 90s after the first (takeoff at +200 each).
    states += _departure_trajectory("dep002", 1_000_090)
    ops = detect_operations(states, config)

    seps = temporal_separations(ops, config.separation.min_temporal_seconds)
    assert len(seps) == 1
    assert seps[0].delta_seconds == 90.0
    assert seps[0].op_type == DEPARTURE
    assert not is_separation_violation(seps[0], config.separation.min_temporal_seconds)


def test_temporal_separation_30s_violation() -> None:
    config = _config()
    states = _departure_trajectory("dep001", 1_000_000)
    states += _departure_trajectory("dep002", 1_000_030)
    ops = detect_operations(states, config)

    seps = temporal_separations(ops, config.separation.min_temporal_seconds)
    assert len(seps) == 1
    assert seps[0].delta_seconds == 30.0
    assert is_separation_violation(seps[0], config.separation.min_temporal_seconds)


def _op(icao24: str, event_ts: int, op_type: str = DEPARTURE) -> Operation:
    return Operation(
        icao24=icao24,
        callsign=None,
        op_type=op_type,
        movement_start_ts=None,
        takeoff_or_touchdown_ts=event_ts,
        taxi_out_s=None,
        runway="01",
    )


def test_runway_utilization_differs_between_scenarios() -> None:
    # 4 operations, each occupying the runway 60 s, over a 600 s window.
    ops = [_op(f"op{i}", 1_000_000 + i * 60) for i in range(4)]
    result = runway_utilization(
        ops, window_seconds=600.0, num_runways=[1, 2], runway_occupancy_seconds=60.0
    )

    assert set(result) == {1, 2}
    # 1 runway: 4 * 60 / 600 = 0.4 ; 2 runways: 0.4 / 2 = 0.2
    assert result[1].occupied_fraction == 0.4
    assert result[2].occupied_fraction == 0.2
    assert result[1].occupied_fraction != result[2].occupied_fraction
    # ops/hour is throughput, independent of runway count: 4 / 600 * 3600 = 24
    assert result[1].operations_per_hour == 24.0
    assert result[2].operations_per_hour == 24.0


def test_runway_utilization_caps_at_full() -> None:
    ops = [_op(f"op{i}", 1_000_000 + i * 10) for i in range(20)]
    result = runway_utilization(
        ops, window_seconds=100.0, num_runways=[1], runway_occupancy_seconds=60.0
    )
    assert result[1].occupied_fraction == 1.0


def test_wait_times() -> None:
    config = _config()
    # Departures 30s apart -> each gap is below the 60s minimum.
    ops = [_op("a", 1_000_000), _op("b", 1_000_030), _op("c", 1_000_060)]
    waits = wait_times(ops, config.separation.min_temporal_seconds)

    assert [w.wait_seconds for w in waits] == [0.0, 30.0, 30.0]
    assert waits[0].wait_seconds == 0.0  # first op never waits


def test_geometric_separation_positive_distance() -> None:
    a = _state("x", 1, on_ground=False, velocity=90.0, lat=6.16, lon=-75.42)
    b = _state("y", 1, on_ground=False, velocity=90.0, lat=6.20, lon=-75.45)
    distance = geometric_separation(a, b)

    assert distance is not None
    assert distance > 0.0


def test_geometric_separation_missing_position() -> None:
    a = _state("x", 1, on_ground=False, velocity=90.0)
    b = StateVector(
        icao24="y",
        callsign=None,
        origin_country=None,
        time_position=1,
        last_contact=1,
        longitude=None,
        latitude=None,
        baro_altitude=None,
        on_ground=False,
        velocity=90.0,
        true_track=None,
        vertical_rate=None,
        geo_altitude=None,
        squawk=None,
        spi=False,
        position_source=0,
    )
    assert geometric_separation(a, b) is None


def _roll_start_departure(icao24: str, start_ts: int, lat: float, lon: float) -> list[StateVector]:
    """Departure trajectory with an on-ground roll-start sample at *lat/lon*."""
    return [
        _state(icao24, start_ts, on_ground=True, velocity=0.0, lat=6.1660, lon=-75.4245),
        _state(icao24, start_ts + 30, on_ground=True, velocity=5.0, lat=6.1640, lon=-75.4250),
        _state(icao24, start_ts + 120, on_ground=True, velocity=40.0, lat=lat, lon=lon),  # roll
        _state(
            icao24,
            start_ts + 180,
            on_ground=False,
            velocity=80.0,
            vertical_rate=9.0,
            lat=lat,
            lon=lon,
        ),
    ]


def test_geometric_separations_between_consecutive_departures() -> None:
    config = _config()
    # Two departures whose roll-start positions are far apart (> min_geometric_m)
    # and two that are close (< min_geometric_m), to exercise the violation flag.
    states = _roll_start_departure("geo001", 1_000_000, lat=6.1545, lon=-75.4280)
    states += _roll_start_departure("geo002", 1_000_060, lat=6.1545, lon=-75.4281)  # ~11 m away
    ops = detect_operations(states, config)

    seps = geometric_separations(ops, config.separation.min_geometric_m)
    assert len(seps) == 1
    sep = seps[0]
    assert sep.kind == "geometric"
    assert sep.delta_seconds is None
    assert sep.delta_meters is not None and sep.delta_meters > 0.0
    # Positions are metres apart, well below the 3000 m minimum -> a violation.
    assert is_geometric_violation(sep, config.separation.min_geometric_m)


def test_geometric_separation_not_flagged_when_far_apart() -> None:
    config = _config()
    states = _roll_start_departure("geo003", 2_000_000, lat=6.1545, lon=-75.4280)
    states += _roll_start_departure("geo004", 2_000_060, lat=6.2200, lon=-75.4280)  # ~7 km north
    ops = detect_operations(states, config)

    seps = geometric_separations(ops, config.separation.min_geometric_m)
    assert len(seps) == 1
    assert seps[0].delta_meters is not None and seps[0].delta_meters > 3000.0
    assert not is_geometric_violation(seps[0], config.separation.min_geometric_m)


def test_detect_operations_on_fixture() -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    states = parse_states(payload)
    # The taxiing on_ground sample (0a1b2c) has a single sample; with no
    # further samples it cannot be classified. Detection must not raise and
    # returns only confidently classified operations (possibly none).
    ops = detect_operations(states, _config())
    assert isinstance(ops, list)
