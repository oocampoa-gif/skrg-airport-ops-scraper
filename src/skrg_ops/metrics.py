"""Derive operational indicators from OpenSky ADS-B state vectors.

This module is **pure and deterministic**: it imports only the standard library
(:mod:`math`, :mod:`dataclasses`, :mod:`typing`) plus the package's own
:mod:`skrg_ops.geometry` (itself stdlib-only) and the record dataclasses from
:mod:`skrg_ops.config` / :mod:`skrg_ops.storage`. It performs no network or
disk I/O, so every function can be unit-tested against synthetic or fixture
trajectories.

The indicators produced here feed the runway simulation:

* **taxi-out time** - seconds from first movement at the stand to the START of
  the takeoff roll at the runway threshold (departures only). This matches the
  user's definition ("desde que la aeronave empieza a moverse en el stand/puerta
  hasta el inicio de la carrera de despegue en cabecera"): the interval ends
  when the roll begins, NOT at liftoff, so it excludes the takeoff roll itself.
* **temporal separation** - seconds between consecutive runway events of the
  same operation type (takeoff for departures, touchdown for arrivals).
* **runway utilization** - fraction of an observed window the runway is busy,
  plus operations-per-hour, computed per ``num_runways`` scenario so the
  simulation can compare 1 vs 2 runways.
* **wait times** - seconds an operation waited beyond the minimum separation
  before its runway event.
* **geometric separation** - great-circle distance (meters) between the
  positions of consecutive same-type operations at their runway events, flagged
  against ``config.separation.min_geometric_m``, so both temporal AND geometric
  separation are produced as artifacts.

Detection heuristics
--------------------
The detector groups state vectors by ``icao24`` and orders them in time. For a
single aircraft it looks at the ``on_ground`` flag and ``velocity`` (OpenSky
groundspeed, m/s):

* **Departure** - the aircraft is seen ``on_ground`` and roughly stationary
  (``velocity`` at/under :data:`DEFAULT_MOVEMENT_SPEED_MS`), then starts moving.
  ``movement_start`` is the first timestamp where ``velocity`` exceeds that
  threshold while still ``on_ground``. The departure runway event
  (``takeoff_or_touchdown_ts``) is the START OF THE TAKEOFF ROLL: the first
  ``on_ground`` sample whose groundspeed crosses
  :data:`DEFAULT_ROLL_START_SPEED_MS` (acceleration well above any taxi speed
  but before liftoff). If no on-ground roll-start sample is observed, the
  detector falls back to the last on-ground sample before the
  ``on_ground True -> False`` transition (the roll began between it and the
  airborne sample), and finally to the airborne sample itself.
* **Arrival** - the aircraft is seen airborne (``on_ground`` False) and then
  ``on_ground`` flips ``False`` -> ``True``; that timestamp is the touchdown.

These are intentionally simple, documented heuristics suited to the sparse,
noisy ADS-B samples OpenSky returns. Thresholds come from the arguments, which
default to the module constants below.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import NamedTuple

from .config import Config
from .geometry import haversine
from .opensky import StateVector
from .storage import Operation, Separation

__all__ = [
    "DEFAULT_MOVEMENT_SPEED_MS",
    "DEFAULT_ROLL_START_SPEED_MS",
    "DEFAULT_TAKEOFF_SPEED_MS",
    "DEFAULT_TAKEOFF_CLIMB_MS",
    "DEFAULT_RUNWAY_OCCUPANCY_SECONDS",
    "DEPARTURE",
    "ARRIVAL",
    "UtilizationScenario",
    "WaitTime",
    "group_by_aircraft",
    "detect_operations",
    "taxi_out_seconds",
    "temporal_separations",
    "runway_utilization",
    "wait_times",
    "geometric_separation",
    "geometric_separations",
    "is_separation_violation",
    "is_geometric_violation",
]

# Groundspeed (m/s) at or below which an aircraft on the ground is treated as
# stationary at the stand. ~1 m/s (3.6 km/h) is below any real taxi speed.
DEFAULT_MOVEMENT_SPEED_MS = 1.0

# Groundspeed (m/s) that, while still on the ground, marks the START of the
# takeoff roll. Normal taxi speed is well under ~15 m/s (~30 kt); 30 m/s
# (~58 kt) is clearly past taxi and before rotation/liftoff, so the first
# on-ground sample at or above it is the roll start ("inicio de la carrera de
# despegue en cabecera"). This is the departure runway event.
DEFAULT_ROLL_START_SPEED_MS = 30.0

# Groundspeed (m/s) indicating a clear takeoff-roll speed. Used only as a last
# resort when neither an on-ground roll-start sample nor an on_ground
# True->False transition is observed.
DEFAULT_TAKEOFF_SPEED_MS = 60.0

# Climb rate (m/s) that indicates the aircraft has become airborne. Fallback
# signal for the takeoff instant alongside groundspeed.
DEFAULT_TAKEOFF_CLIMB_MS = 2.5

# Default seconds the single runway is occupied by one operation (approach +
# landing roll or lineup + takeoff roll). A planning assumption for utilization
# when per-operation occupancy is not otherwise known.
DEFAULT_RUNWAY_OCCUPANCY_SECONDS = 60.0

DEPARTURE = "departure"
ARRIVAL = "arrival"


class UtilizationScenario(NamedTuple):
    """Runway utilization for a given number of parallel runways."""

    num_runways: int
    occupied_fraction: float
    operations_per_hour: float


@dataclass(frozen=True)
class WaitTime:
    """Wait (queueing) time for one operation before its runway event.

    ``wait_seconds`` is the shortfall below the minimum separation that the
    operation had to absorb: ``max(0, min_separation - actual_gap)`` where
    ``actual_gap`` is the time since the previous same-type runway event. The
    first operation of each type has no predecessor, so its wait is ``0.0``.
    """

    icao24: str
    op_type: str
    runway_event_ts: int
    wait_seconds: float


def group_by_aircraft(states: list[StateVector]) -> dict[str, list[StateVector]]:
    """Group *states* by ``icao24`` and order each group by time.

    Ordering uses ``time_position`` when present, falling back to
    ``last_contact`` (and ``0`` when both are missing), so detection sees each
    aircraft's samples chronologically regardless of input order.
    """
    groups: dict[str, list[StateVector]] = defaultdict(list)
    for state in states:
        groups[state.icao24].append(state)
    for group in groups.values():
        group.sort(key=_sample_time)
    return dict(groups)


def _sample_time(state: StateVector) -> int:
    if state.time_position is not None:
        return state.time_position
    if state.last_contact is not None:
        return state.last_contact
    return 0


def _nearest_runway_end(state: StateVector, config: Config) -> str | None:
    """Return the name of the runway end closest to *state*'s position."""
    if state.latitude is None or state.longitude is None:
        return None
    best_name: str | None = None
    best_distance = float("inf")
    for name, threshold in config.runway.thresholds.items():
        distance = haversine(state.latitude, state.longitude, threshold.lat, threshold.lon)
        if distance < best_distance:
            best_distance = distance
            best_name = name
    return best_name


def _detect_departure(
    samples: list[StateVector],
    config: Config,
    movement_speed_ms: float,
    roll_start_speed_ms: float,
    takeoff_speed_ms: float,
    takeoff_climb_ms: float,
) -> Operation | None:
    """Detect a single departure within one aircraft's ordered *samples*.

    The runway event (``takeoff_or_touchdown_ts``) is the START OF THE TAKEOFF
    ROLL, per the user's taxi-out definition, not liftoff. It is found as the
    first on-ground sample whose groundspeed crosses *roll_start_speed_ms*. If
    no such on-ground sample exists, the detector falls back to the last
    on-ground sample before the airborne transition, then to the airborne
    sample itself (or a clear takeoff groundspeed / climb when no transition is
    seen at all).
    """
    starts_on_ground = any(s.on_ground for s in samples[:1]) or (
        samples[0].on_ground if samples else False
    )
    if not starts_on_ground:
        return None

    movement_start_ts: int | None = None
    for state in samples:
        if not state.on_ground:
            break
        speed = state.velocity or 0.0
        if speed > movement_speed_ms:
            movement_start_ts = _sample_time(state)
            break

    roll_start_ts: int | None = None
    roll_start_state: StateVector | None = None

    # Preferred signal: the first on-ground sample whose groundspeed has climbed
    # to the roll-start threshold. That is the moment the takeoff roll begins.
    for state in samples:
        if not state.on_ground:
            break
        speed = state.velocity or 0.0
        if speed >= roll_start_speed_ms:
            roll_start_ts = _sample_time(state)
            roll_start_state = state
            break

    if roll_start_ts is None:
        # Fallback: no on-ground sample reached the roll-start threshold (sparse
        # samples). Locate the on_ground True->False transition; if the last
        # on-ground sample before it is already rolling (speed >= roll-start
        # threshold) use that, otherwise use the airborne (liftoff) sample as
        # the closest observable bound on the roll start.
        previous_state = samples[0]
        for state in samples[1:]:
            if previous_state.on_ground and not state.on_ground:
                if (previous_state.velocity or 0.0) >= roll_start_speed_ms:
                    roll_start_ts = _sample_time(previous_state)
                    roll_start_state = previous_state
                else:
                    roll_start_ts = _sample_time(state)
                    roll_start_state = state
                break
            previous_state = state

    if roll_start_ts is None:
        # Last resort: no transition observed either; use a clear takeoff-roll
        # groundspeed or a positive climb rate as the signal.
        for state in samples:
            speed = state.velocity or 0.0
            climb = state.vertical_rate or 0.0
            if speed >= takeoff_speed_ms or climb >= takeoff_climb_ms:
                roll_start_ts = _sample_time(state)
                roll_start_state = state
                break

    if movement_start_ts is None and roll_start_ts is None:
        return None

    runway = (
        _nearest_runway_end(roll_start_state, config) if roll_start_state is not None else None
    )
    taxi_out = taxi_out_seconds(movement_start_ts, roll_start_ts)
    operation = Operation(
        icao24=samples[0].icao24,
        callsign=samples[0].callsign,
        op_type=DEPARTURE,
        movement_start_ts=movement_start_ts,
        takeoff_or_touchdown_ts=roll_start_ts,
        taxi_out_s=taxi_out,
        runway=runway,
    )
    _attach_event_position(operation, roll_start_state)
    return operation


def _detect_arrival(
    samples: list[StateVector],
    config: Config,
) -> Operation | None:
    """Detect a single arrival within one aircraft's ordered *samples*."""
    touchdown_ts: int | None = None
    touchdown_state: StateVector | None = None
    previous_on_ground = samples[0].on_ground
    for state in samples[1:]:
        if not previous_on_ground and state.on_ground:
            touchdown_ts = _sample_time(state)
            touchdown_state = state
            break
        previous_on_ground = state.on_ground

    if touchdown_ts is None:
        return None

    runway = _nearest_runway_end(touchdown_state, config) if touchdown_state is not None else None
    operation = Operation(
        icao24=samples[0].icao24,
        callsign=samples[0].callsign,
        op_type=ARRIVAL,
        movement_start_ts=None,
        takeoff_or_touchdown_ts=touchdown_ts,
        taxi_out_s=None,
        runway=runway,
    )
    _attach_event_position(operation, touchdown_state)
    return operation


def _attach_event_position(operation: Operation, state: StateVector | None) -> None:
    """Record the runway-event latitude/longitude on *operation* for later use.

    ``storage.Operation`` is a frozen dataclass without position fields, so the
    event coordinates are attached as private attributes (``_event_lat`` /
    ``_event_lon``). :func:`geometric_separations` reads them to compute
    aircraft-to-aircraft geometric separation between consecutive operations.
    """
    if state is None or state.latitude is None or state.longitude is None:
        return
    object.__setattr__(operation, "_event_lat", state.latitude)
    object.__setattr__(operation, "_event_lon", state.longitude)


def detect_operations(
    states: list[StateVector],
    config: Config,
    movement_speed_ms: float = DEFAULT_MOVEMENT_SPEED_MS,
    roll_start_speed_ms: float = DEFAULT_ROLL_START_SPEED_MS,
    takeoff_speed_ms: float = DEFAULT_TAKEOFF_SPEED_MS,
    takeoff_climb_ms: float = DEFAULT_TAKEOFF_CLIMB_MS,
) -> list[Operation]:
    """Detect runway operations (departures and arrivals) from *states*.

    *states* is a flat list of :class:`~skrg_ops.opensky.StateVector` samples
    for one or more aircraft. They are grouped by ``icao24`` and ordered in
    time, then each aircraft is classified using the heuristics documented in
    the module docstring. At most one operation is returned per aircraft (the
    first clearly detected departure, else arrival).

    Returned operations are sorted by their runway-event timestamp (takeoff or
    touchdown), with operations missing that timestamp placed last.
    """
    operations: list[Operation] = []
    for samples in group_by_aircraft(states).values():
        if not samples:
            continue
        departure = _detect_departure(
            samples,
            config,
            movement_speed_ms,
            roll_start_speed_ms,
            takeoff_speed_ms,
            takeoff_climb_ms,
        )
        if departure is not None:
            operations.append(departure)
            continue
        arrival = _detect_arrival(samples, config)
        if arrival is not None:
            operations.append(arrival)

    operations.sort(key=lambda op: _event_sort_key(op.takeoff_or_touchdown_ts))
    return operations


def _event_sort_key(ts: int | None) -> tuple[int, int]:
    """Sort key putting ``None`` event timestamps last, others ascending."""
    if ts is None:
        return (1, 0)
    return (0, ts)


def taxi_out_seconds(movement_start_ts: int | None, takeoff_ts: int | None) -> float | None:
    """Return taxi-out seconds (``takeoff_ts - movement_start_ts``).

    Returns ``None`` when either timestamp is missing or the result would be
    negative (which indicates the inputs are inconsistent).
    """
    if movement_start_ts is None or takeoff_ts is None:
        return None
    delta = float(takeoff_ts - movement_start_ts)
    if delta < 0:
        return None
    return delta


def temporal_separations(
    operations: list[Operation],
    min_temporal_seconds: float,
) -> list[Separation]:
    """Compute temporal separations between consecutive same-type operations.

    Operations are grouped by ``op_type`` and sorted by their runway-event
    timestamp (takeoff for departures, touchdown for arrivals). For each
    consecutive pair the gap in seconds is recorded. Operations without a
    runway-event timestamp or without a storage row id (``_op_id``) are skipped.

    ``min_temporal_seconds`` is the configured minimum; a gap strictly below it
    is a violation. :class:`~skrg_ops.storage.Separation` does not carry a
    violation flag, so callers test ``delta_seconds < min_temporal_seconds``.
    """
    separations: list[Separation] = []
    by_type: dict[str, list[Operation]] = defaultdict(list)
    for op in operations:
        if op.takeoff_or_touchdown_ts is None:
            continue
        by_type[op.op_type].append(op)

    for op_type, ops in by_type.items():
        ordered = sorted(ops, key=lambda op: op.takeoff_or_touchdown_ts or 0)
        for prev_op, next_op in zip(ordered, ordered[1:], strict=False):
            prev_ts = prev_op.takeoff_or_touchdown_ts
            next_ts = next_op.takeoff_or_touchdown_ts
            if prev_ts is None or next_ts is None:
                continue
            delta = float(next_ts - prev_ts)
            separations.append(
                Separation(
                    prev_op_id=_operation_row_id(prev_op),
                    next_op_id=_operation_row_id(next_op),
                    delta_seconds=delta,
                    op_type=op_type,
                )
            )
    return separations


def is_separation_violation(separation: Separation, min_temporal_seconds: float) -> bool:
    """Return ``True`` when a temporal *separation* is below the configured minimum."""
    if separation.delta_seconds is None:
        return False
    return separation.delta_seconds < min_temporal_seconds


def _operation_row_id(op: Operation) -> int:
    """Return a storage row id attached to *op*, or ``0`` when unknown.

    ``storage.Operation`` has no id field (ids are assigned on insert), so
    callers may attach one as ``op._op_id``. In-memory, pre-insert operations
    report ``0``.
    """
    return int(getattr(op, "_op_id", 0) or 0)


def runway_utilization(
    operations: list[Operation],
    window_seconds: float,
    num_runways: list[int],
    runway_occupancy_seconds: float = DEFAULT_RUNWAY_OCCUPANCY_SECONDS,
) -> dict[int, UtilizationScenario]:
    """Runway utilization per ``num_runways`` scenario over an observed window.

    Each operation occupies a runway for ``runway_occupancy_seconds``. For a
    single runway the occupied fraction is
    ``(ops * occupancy) / window_seconds``. With *r* parallel runways the demand
    is spread across them, so the per-runway occupied fraction is divided by
    *r* (capped at 1.0). ``operations_per_hour`` is the overall throughput and
    does not depend on *r*.

    Returns a dict keyed by the runway count, so the simulation can compare the
    "1 vs 2 runways" scenarios from ``config.simulation.num_runways``.
    """
    if window_seconds <= 0:
        raise ValueError("window_seconds must be positive")

    num_ops = sum(1 for op in operations if op.takeoff_or_touchdown_ts is not None)
    total_occupancy = num_ops * runway_occupancy_seconds
    operations_per_hour = num_ops / window_seconds * 3600.0

    scenarios: dict[int, UtilizationScenario] = {}
    for runways in num_runways:
        if runways <= 0:
            raise ValueError("num_runways entries must be positive")
        fraction = total_occupancy / window_seconds / runways
        fraction = min(fraction, 1.0)
        scenarios[runways] = UtilizationScenario(
            num_runways=runways,
            occupied_fraction=fraction,
            operations_per_hour=operations_per_hour,
        )
    return scenarios


def wait_times(
    operations: list[Operation],
    min_temporal_seconds: float,
) -> list[WaitTime]:
    """Wait time per operation: seconds waited beyond the minimum separation.

    Operations are grouped by type and sorted by runway-event time. For each
    operation the gap to the previous same-type event is compared to
    ``min_temporal_seconds``; the wait is ``max(0, min_temporal_seconds - gap)``,
    i.e. the extra delay a controller must impose to respect separation. The
    first operation of each type waits ``0.0``.
    """
    results: list[WaitTime] = []
    by_type: dict[str, list[Operation]] = defaultdict(list)
    for op in operations:
        if op.takeoff_or_touchdown_ts is None:
            continue
        by_type[op.op_type].append(op)

    for op_type, ops in by_type.items():
        ordered = sorted(ops, key=lambda op: op.takeoff_or_touchdown_ts or 0)
        previous_ts: int | None = None
        for op in ordered:
            event_ts = op.takeoff_or_touchdown_ts
            if event_ts is None:
                continue
            if previous_ts is None:
                wait = 0.0
            else:
                gap = float(event_ts - previous_ts)
                wait = max(0.0, min_temporal_seconds - gap)
            results.append(
                WaitTime(
                    icao24=op.icao24,
                    op_type=op_type,
                    runway_event_ts=event_ts,
                    wait_seconds=wait,
                )
            )
            previous_ts = event_ts
    return results


def geometric_separation(state_a: StateVector, state_b: StateVector) -> float | None:
    """Great-circle distance (meters) between two state vectors' positions.

    Returns ``None`` when either state lacks a latitude/longitude fix. Use this
    on consecutive airborne positions (or a position versus a runway threshold)
    to obtain geometric separation alongside the temporal separation.
    """
    if (
        state_a.latitude is None
        or state_a.longitude is None
        or state_b.latitude is None
        or state_b.longitude is None
    ):
        return None
    return haversine(state_a.latitude, state_a.longitude, state_b.latitude, state_b.longitude)


def geometric_separations(
    operations: list[Operation],
    min_geometric_m: float,
) -> list[Separation]:
    """Geometric separation (meters) between consecutive same-type operations.

    Mirrors :func:`temporal_separations` but measures the great-circle distance
    between the runway-event positions (takeoff-roll start or touchdown) of
    consecutive operations of the same type, using the positions
    :func:`detect_operations` attached to each operation. The distance is stored
    in :attr:`~skrg_ops.storage.Separation.delta_meters` and the row is marked
    with ``kind = "geometric"`` so it can be persisted and exported alongside
    the temporal rows.

    Operations without an attached runway-event position are skipped. A distance
    strictly below *min_geometric_m* is a violation (see
    :func:`is_geometric_violation`).
    """
    separations: list[Separation] = []
    by_type: dict[str, list[Operation]] = defaultdict(list)
    for op in operations:
        if op.takeoff_or_touchdown_ts is None:
            continue
        if _event_position(op) is None:
            continue
        by_type[op.op_type].append(op)

    for op_type, ops in by_type.items():
        ordered = sorted(ops, key=lambda op: op.takeoff_or_touchdown_ts or 0)
        for prev_op, next_op in zip(ordered, ordered[1:], strict=False):
            prev_pos = _event_position(prev_op)
            next_pos = _event_position(next_op)
            if prev_pos is None or next_pos is None:
                continue
            distance = haversine(prev_pos[0], prev_pos[1], next_pos[0], next_pos[1])
            separations.append(
                Separation(
                    prev_op_id=_operation_row_id(prev_op),
                    next_op_id=_operation_row_id(next_op),
                    delta_seconds=None,
                    delta_meters=distance,
                    op_type=op_type,
                    kind="geometric",
                )
            )
    return separations


def is_geometric_violation(separation: Separation, min_geometric_m: float) -> bool:
    """Return ``True`` when a geometric *separation* is below the configured minimum."""
    if separation.delta_meters is None:
        return False
    return separation.delta_meters < min_geometric_m


def _event_position(op: Operation) -> tuple[float, float] | None:
    """Return the runway-event (lat, lon) attached to *op*, or ``None``."""
    lat = getattr(op, "_event_lat", None)
    lon = getattr(op, "_event_lon", None)
    if lat is None or lon is None:
        return None
    return (float(lat), float(lon))
