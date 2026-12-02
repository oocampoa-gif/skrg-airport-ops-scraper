"""Derive the SKRG simulation's sources of randomness into per-variable samples.

A discrete-event simulation of SKRG runway operations needs an empirical sample
for every stochastic input. This module turns the data collected by FEAT-002
(historical ``/flights/*`` records) and the ADS-B metrics of
:mod:`skrg_ops.metrics` into clean, one-column-per-variable :class:`Observation`
samples, and computes the theoretical sample size from a pre-sample.

Design rules (see FEAT-003):

* The :data:`VARIABLES` registry is the SINGLE SOURCE OF TRUTH for the variable
  set. It records, per variable, a human description, the unit, the
  ``source``/method tag (``opensky_historical`` | ``derived_adsb`` |
  ``assumption``) and a candidate distribution-family hint for the later R
  goodness-of-fit step. FEAT-004 consumes this registry to build its summary
  table, R scripts and Simul8 mapping, so nothing here invents variables ad hoc.
* **Nothing is fabricated.** A variable that the available data cannot populate
  in a given run emits ZERO observations; its registry ``source`` tag flags
  what kind of data it needs. Go-around is NOT derived at all: it exists only as
  a declared ``assumption`` with a justification string, never as real rows.
* Stdlib only (:mod:`statistics`, :mod:`math`, :mod:`dataclasses`,
  :mod:`typing`). Distribution fitting happens later in R; the Python side does
  descriptive stats and the sample-size calculation ``n = (z * s / E)^2`` only.

This module reuses :mod:`skrg_ops.metrics` (``taxi_out_seconds``,
``detect_operations``, ``temporal_separations``) for the ADS-B-derived variables
rather than reimplementing that logic.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from .config import Config
from .geometry import haversine
from .historical import FlightTrack, HistoricalFlight
from .metrics import ARRIVAL, DEPARTURE, detect_operations
from .opensky import StateVector

__all__ = [
    "VAR_INTERARRIVAL",
    "VAR_INTERDEPARTURE",
    "VAR_OCCUPANCY_LANDING",
    "VAR_OCCUPANCY_TAKEOFF",
    "VAR_TAXI_IN",
    "VAR_TAXI_OUT",
    "VAR_AIRCRAFT_CATEGORY",
    "VAR_GO_AROUND",
    "SOURCE_HISTORICAL",
    "SOURCE_DERIVED_ADSB",
    "SOURCE_ASSUMPTION",
    "UNIT_SECONDS",
    "UNIT_CATEGORY",
    "UNIT_PROBABILITY",
    "VariableSpec",
    "VARIABLES",
    "NUMERIC_VARIABLES",
    "GO_AROUND_JUSTIFICATION",
    "Observation",
    "DescriptiveStats",
    "SampleSizeReport",
    "N_REQUIRED_UNDETERMINED",
    "CATEGORY_LABELS",
    "category_label",
    "derive_interarrival_landing",
    "derive_interdeparture_request",
    "derive_taxi_out",
    "derive_taxi_in",
    "derive_taxi_in_from_tracks",
    "DEFAULT_STAND_RADIUS_M",
    "derive_runway_occupancy",
    "derive_aircraft_category",
    "go_around_observations",
    "sample_size_for",
    "descriptive_stats",
    "build_sample_size_report",
]

# ---------------------------------------------------------------------------
# Canonical variable names (used as column / table keys everywhere downstream).
# ---------------------------------------------------------------------------
VAR_INTERARRIVAL = "interarrival_landing_s"
VAR_INTERDEPARTURE = "interdeparture_request_s"
VAR_OCCUPANCY_LANDING = "runway_occupancy_landing_s"
VAR_OCCUPANCY_TAKEOFF = "runway_occupancy_takeoff_s"
VAR_TAXI_IN = "taxi_in_s"
VAR_TAXI_OUT = "taxi_out_s"
VAR_AIRCRAFT_CATEGORY = "aircraft_category"
VAR_GO_AROUND = "go_around_probability"

# Source / method tags.
SOURCE_HISTORICAL = "opensky_historical"
SOURCE_DERIVED_ADSB = "derived_adsb"
SOURCE_ASSUMPTION = "assumption"

# Units.
UNIT_SECONDS = "seconds"
UNIT_CATEGORY = "category"
UNIT_PROBABILITY = "probability"


@dataclass(frozen=True)
class VariableSpec:
    """Metadata for one source of randomness, registered in :data:`VARIABLES`.

    ``source`` is one of :data:`SOURCE_HISTORICAL`, :data:`SOURCE_DERIVED_ADSB`
    or :data:`SOURCE_ASSUMPTION`. ``distribution_hint`` is a free-text hint for
    the later R goodness-of-fit step (e.g. ``"exponential/gamma"``); it is a
    candidate, not a decision. ``numeric`` marks the variables the sample-size
    calculation applies to (categorical / assumption variables are excluded).
    """

    name: str
    description: str
    unit: str
    source: str
    distribution_hint: str
    numeric: bool = True


VARIABLES: dict[str, VariableSpec] = {
    VAR_INTERARRIVAL: VariableSpec(
        name=VAR_INTERARRIVAL,
        description="Time between consecutive landings (successive arrival lastSeen).",
        unit=UNIT_SECONDS,
        source=SOURCE_HISTORICAL,
        distribution_hint="exponential/gamma",
    ),
    VAR_INTERDEPARTURE: VariableSpec(
        name=VAR_INTERDEPARTURE,
        description=(
            "Time between consecutive departure requests (successive departure "
            "firstSeen, which approximates the pushback/line-up request moment)."
        ),
        unit=UNIT_SECONDS,
        source=SOURCE_HISTORICAL,
        distribution_hint="exponential/gamma",
    ),
    VAR_OCCUPANCY_LANDING: VariableSpec(
        name=VAR_OCCUPANCY_LANDING,
        description="Runway occupancy time for a landing (ADS-B touchdown to runway vacated).",
        unit=UNIT_SECONDS,
        source=SOURCE_DERIVED_ADSB,
        distribution_hint="gamma/lognormal/weibull",
    ),
    VAR_OCCUPANCY_TAKEOFF: VariableSpec(
        name=VAR_OCCUPANCY_TAKEOFF,
        description="Runway occupancy time for a takeoff (ADS-B line-up to airborne).",
        unit=UNIT_SECONDS,
        source=SOURCE_DERIVED_ADSB,
        distribution_hint="gamma/lognormal/weibull",
    ),
    VAR_TAXI_IN: VariableSpec(
        name=VAR_TAXI_IN,
        description="Taxi-in time from ADS-B touchdown to arrival at the stand.",
        unit=UNIT_SECONDS,
        source=SOURCE_DERIVED_ADSB,
        distribution_hint="gamma/lognormal/weibull",
    ),
    VAR_TAXI_OUT: VariableSpec(
        name=VAR_TAXI_OUT,
        description=(
            "Taxi-out time from first movement at the stand to the start of the "
            "takeoff roll (reuses metrics.taxi_out_seconds / detect_operations)."
        ),
        unit=UNIT_SECONDS,
        source=SOURCE_DERIVED_ADSB,
        distribution_hint="gamma/lognormal/weibull",
    ),
    VAR_AIRCRAFT_CATEGORY: VariableSpec(
        name=VAR_AIRCRAFT_CATEGORY,
        description=(
            "Aircraft emitter category (OpenSky ADS-B category field; Light / "
            "Small / Large / Heavy ...), used as an empirical/categorical mix."
        ),
        unit=UNIT_CATEGORY,
        source=SOURCE_DERIVED_ADSB,
        distribution_hint="empirical/categorical",
        numeric=False,
    ),
    VAR_GO_AROUND: VariableSpec(
        name=VAR_GO_AROUND,
        description=(
            "Probability that an approach results in a go-around. NOT derivable "
            "from the historical/ADS-B data on hand; a declared assumption."
        ),
        unit=UNIT_PROBABILITY,
        source=SOURCE_ASSUMPTION,
        distribution_hint="assumption (Bernoulli p to be justified)",
        numeric=False,
    ),
}

NUMERIC_VARIABLES: tuple[str, ...] = tuple(
    name for name, spec in VARIABLES.items() if spec.numeric
)

GO_AROUND_JUSTIFICATION = (
    "La probabilidad de motor y al aire (go-around) no se puede derivar de forma "
    "fiable de los endpoints historicos /flights ni de las trazas ADS-B "
    "disponibles: OpenSky no marca el evento y las trazas son demasiado "
    "dispersas para inferirlo sin fabricar datos. Se registra como una "
    "SUPOSICION A JUSTIFICAR (p.ej. una tasa tipica de la literatura o del "
    "control de SKRG), nunca como observaciones reales."
)

# OpenSky ADS-B emitter category integer -> readable label (per the OpenSky API
# docs). 0 ("no information") and 1 ("no ADS-B category") carry no usable type.
CATEGORY_LABELS: dict[int, str] = {
    0: "No information",
    1: "No ADS-B category",
    2: "Light",
    3: "Small",
    4: "Large",
    5: "High Vortex Large",
    6: "Heavy",
    7: "High Performance",
    8: "Rotorcraft",
    9: "Glider",
    10: "Lighter-than-air",
    11: "Parachutist",
    12: "Ultralight",
    13: "Reserved",
    14: "UAV",
    15: "Space vehicle",
    16: "Surface emergency vehicle",
    17: "Surface service vehicle",
    18: "Point obstacle",
    19: "Cluster obstacle",
    20: "Line obstacle",
}


def category_label(category: int | None) -> str | None:
    """Map an OpenSky emitter category integer to a readable label.

    Returns ``None`` when *category* is ``None`` or a value conveying no usable
    type (0 = no information, 1 = no ADS-B category), so callers can fall back
    to a partially-inferred source instead of recording an empty label.
    """
    if category is None or category in (0, 1):
        return None
    return CATEGORY_LABELS.get(category, f"Category {category}")


@dataclass(frozen=True)
class Observation:
    """One derived observation of a single randomness variable.

    ``value`` is the numeric measurement (seconds for the time-based variables)
    or ``None`` for categorical rows, whose label is carried in ``category``.
    ``source`` mirrors the registry tag. ``flight_id`` is the icao24 (or
    icao24/callsign) the row came from when known; ``ts`` is an epoch second
    anchoring the observation in time when known.
    """

    variable: str
    value: float | None
    unit: str
    source: str
    flight_id: str | None = None
    ts: int | None = None
    category: str | None = None


@dataclass(frozen=True)
class DescriptiveStats:
    """Descriptive statistics for a numeric sample (stdlib ``statistics``)."""

    n: int
    mean: float | None
    stddev: float | None
    min: float | None
    q1: float | None
    median: float | None
    q3: float | None
    max: float | None


#: Sentinel for :attr:`SampleSizeReport.n_required` when the required sample
#: size cannot be computed yet (fewer than two observations so no stdev, or a
#: degenerate pre-sample whose stddev is not positive). It is NOT zero: zero
#: would read as "no data needed", which is the opposite of the truth for an
#: empty, single-observation, or zero-variance pre-sample.
N_REQUIRED_UNDETERMINED = -1


@dataclass(frozen=True)
class SampleSizeReport:
    """Required vs collected sample size for one numeric variable.

    ``n_required`` is :data:`N_REQUIRED_UNDETERMINED` (``-1``) when it cannot be
    computed meaningfully: either the pre-sample has fewer than two observations
    (no computable standard deviation) or its standard deviation is not positive
    (a degenerate, zero-variance pre-sample). In that case ``sufficient`` is
    ``False`` and :attr:`undetermined` is ``True`` - a thin, empty, or
    zero-variance pre-sample is reported as NOT sufficient (fail closed), never
    as trivially satisfied.
    """

    variable: str
    n_required: int
    n_collected: int
    sufficient: bool
    confidence: float
    error: float

    @property
    def undetermined(self) -> bool:
        """``True`` when the required sample size could not be computed.

        This covers both a thin pre-sample (fewer than two observations) and a
        degenerate pre-sample whose standard deviation is not positive.
        """
        return self.n_required == N_REQUIRED_UNDETERMINED


# ---------------------------------------------------------------------------
# Per-variable derivation functions.
# ---------------------------------------------------------------------------
def _successive_differences(values: Sequence[int]) -> list[float]:
    """Return positive successive differences of a sorted copy of *values*."""
    ordered = sorted(values)
    diffs: list[float] = []
    for prev, nxt in zip(ordered, ordered[1:], strict=False):
        delta = float(nxt - prev)
        if delta >= 0:
            diffs.append(delta)
    return diffs


def derive_interarrival_landing(flights: Iterable[HistoricalFlight]) -> list[Observation]:
    """Inter-arrival landing times from historical arrivals.

    Uses the OpenSky ``lastSeen`` field (``HistoricalFlight.last_seen``) of
    flights whose ``op_type`` is ``"arrival"`` as a proxy for the landing
    instant, and emits the successive differences of those sorted timestamps.
    Limitation: ``lastSeen`` is an estimate of arrival time, not a measured
    touchdown; it bounds the inter-arrival gap rather than measuring it exactly.
    Flights without ``last_seen`` are skipped. Fewer than two usable timestamps
    yields zero observations (never fabricated).
    """
    timestamps = [
        f.last_seen
        for f in flights
        if f.op_type == ARRIVAL and f.last_seen is not None
    ]
    diffs = _successive_differences(timestamps)
    return [
        Observation(
            variable=VAR_INTERARRIVAL,
            value=delta,
            unit=UNIT_SECONDS,
            source=SOURCE_HISTORICAL,
        )
        for delta in diffs
    ]


def derive_interdeparture_request(flights: Iterable[HistoricalFlight]) -> list[Observation]:
    """Inter-departure-request times from historical departures.

    Uses the OpenSky ``firstSeen`` field (``HistoricalFlight.first_seen``) of
    flights whose ``op_type`` is ``"departure"``; ``firstSeen`` approximates the
    pushback / line-up request moment available from historical data. Emits the
    successive differences of those sorted timestamps. Limitation: ``firstSeen``
    is the first ADS-B contact, which approximates but does not measure the
    controller request. Flights without ``first_seen`` are skipped; fewer than
    two usable timestamps yields zero observations.
    """
    timestamps = [
        f.first_seen
        for f in flights
        if f.op_type == DEPARTURE and f.first_seen is not None
    ]
    diffs = _successive_differences(timestamps)
    return [
        Observation(
            variable=VAR_INTERDEPARTURE,
            value=delta,
            unit=UNIT_SECONDS,
            source=SOURCE_HISTORICAL,
        )
        for delta in diffs
    ]


def derive_taxi_out(states: Sequence[StateVector], config: Config) -> list[Observation]:
    """Taxi-out observations, reusing :func:`skrg_ops.metrics.detect_operations`.

    Runs ``detect_operations`` on the ADS-B *states* and reads the
    ``taxi_out_s`` each detected departure carries (computed by
    :func:`skrg_ops.metrics.taxi_out_seconds` as roll-start minus first
    movement). Only departures with a non-``None`` taxi-out contribute a row, so
    when no departure is detectable the result is empty rather than fabricated.
    *config* is the :class:`skrg_ops.config.Config` ``detect_operations`` needs.
    """
    observations: list[Observation] = []
    for op in detect_operations(list(states), config):
        if op.op_type != DEPARTURE or op.taxi_out_s is None:
            continue
        observations.append(
            Observation(
                variable=VAR_TAXI_OUT,
                value=float(op.taxi_out_s),
                unit=UNIT_SECONDS,
                source=SOURCE_DERIVED_ADSB,
                flight_id=op.icao24,
                ts=op.takeoff_or_touchdown_ts,
            )
        )
    return observations


# Distance (meters) within which a surface waypoint is treated as "at a stand".
# SKRG gates sit a few hundred meters off the taxiways; 400 m comfortably covers
# the apron area without reaching the runway, so the first on-ground waypoint
# inside this radius of a configured gate marks arrival at the stand.
DEFAULT_STAND_RADIUS_M = 400.0


def derive_taxi_in(states: Sequence[StateVector], config: Config) -> list[Observation]:
    """Taxi-in observations from the instantaneous ADS-B snapshots: ZERO, by design.

    Taxi-in needs a measured touchdown AND a later "at stand" instant. The
    :class:`skrg_ops.storage.Operation` records produced by
    :func:`skrg_ops.metrics.detect_operations` carry a touchdown timestamp for
    arrivals but NO stand-arrival timestamp (the detector does not model the
    gate), so taxi-in cannot be measured from the instantaneous ``/states/all``
    pipeline without fabricating the stand instant. This function therefore
    emits ZERO observations; real taxi-in is derived instead from per-flight
    ``/tracks/all`` trajectories by :func:`derive_taxi_in_from_tracks`, which the
    deriver prefers whenever track data is available.

    Kept as an explicit, documented stub so the variable is listed as pending
    (not missing) when only snapshot states are on hand. *states* and *config*
    are accepted for a uniform call signature with the other ADS-B derivers.
    """
    _ = (states, config)
    return []


def _nearest_gate_distance_m(lat: float, lon: float, config: Config) -> float | None:
    """Return meters to the nearest configured gate, or ``None`` if none exist."""
    gates = config.runway.gates
    if not gates:
        return None
    return min(haversine(lat, lon, gate.lat, gate.lon) for gate in gates)


def derive_taxi_in_from_tracks(
    tracks: Iterable[FlightTrack],
    config: Config,
    stand_radius_m: float = DEFAULT_STAND_RADIUS_M,
) -> list[Observation]:
    """Taxi-in observations derived from per-flight ``/tracks/all`` trajectories.

    Taxi-in is the ground roll from touchdown to arrival at the stand. Each
    :class:`~skrg_ops.historical.FlightTrack` carries a time-ordered ``path`` of
    :class:`~skrg_ops.historical.Waypoint` samples with an ``on_ground`` flag and
    a position, which is exactly the paired-instant data the instantaneous
    snapshot pipeline lacks. The honest heuristic used here is:

    * **Touchdown** is the first waypoint whose ``on_ground`` flips from
      ``False`` (airborne) to ``True``, i.e. the measured landing instant. A
      track that never leaves the ground (a pure surface / departure track) has
      no such transition and contributes nothing.
    * **Arrival at the stand** is the first on-ground waypoint AT OR AFTER
      touchdown that lies within *stand_radius_m* of a configured gate
      (:data:`DEFAULT_STAND_RADIUS_M`). This reuses
      :func:`skrg_ops.geometry.haversine` via the configured gate positions
      rather than inventing a stand location. If no on-ground waypoint reaches a
      gate (the trajectory stops short, or no gates are configured), the track
      contributes nothing - the stand instant is never fabricated.

    The taxi-in value is ``stand_time - touchdown_time``; non-positive results
    (degenerate ordering) are dropped. Tracks without positions on the relevant
    waypoints are skipped. Nothing is fabricated: a track that does not clearly
    show touchdown followed by a stand arrival yields zero rows.
    """
    observations: list[Observation] = []
    for track in tracks:
        touchdown = _touchdown_waypoint_time(track)
        if touchdown is None:
            continue
        touchdown_ts, touchdown_index = touchdown
        stand_ts = _first_stand_waypoint_time(
            track, touchdown_index, config, stand_radius_m
        )
        if stand_ts is None:
            continue
        delta = float(stand_ts - touchdown_ts)
        if delta <= 0:
            continue
        observations.append(
            Observation(
                variable=VAR_TAXI_IN,
                value=delta,
                unit=UNIT_SECONDS,
                source=SOURCE_DERIVED_ADSB,
                flight_id=track.icao24,
                ts=touchdown_ts,
            )
        )
    return observations


def _touchdown_waypoint_time(track: FlightTrack) -> tuple[int, int] | None:
    """Return (touchdown epoch, path index) for the first airborne->ground flip."""
    path = track.path
    for index in range(1, len(path)):
        if not path[index - 1].on_ground and path[index].on_ground:
            return (path[index].time, index)
    return None


def _first_stand_waypoint_time(
    track: FlightTrack,
    touchdown_index: int,
    config: Config,
    stand_radius_m: float,
) -> int | None:
    """Return the epoch of the first on-ground waypoint at/near a gate after touchdown."""
    for waypoint in track.path[touchdown_index:]:
        if not waypoint.on_ground:
            continue
        if waypoint.latitude is None or waypoint.longitude is None:
            continue
        distance = _nearest_gate_distance_m(waypoint.latitude, waypoint.longitude, config)
        if distance is not None and distance <= stand_radius_m:
            return waypoint.time
    return None


def derive_runway_occupancy(
    states: Sequence[StateVector], config: Config, op_type: str
) -> list[Observation]:
    """Runway occupancy observations for landings or takeoffs.

    Runway occupancy is the interval between crossing the threshold and vacating
    the runway (landing) or between line-up and becoming airborne (takeoff). The
    current :func:`skrg_ops.metrics.detect_operations` records a SINGLE
    runway-event instant (touchdown, or start of takeoff roll) per operation, not
    the paired enter/exit instants an occupancy time needs, so occupancy cannot
    be measured without fabricating the second instant. This function emits ZERO
    observations for either *op_type* and relies on the registry
    ``derived_adsb`` tag to flag that per-flight track extraction (FEAT-002's
    ``/tracks/all``) is required to populate it. Kept as a documented stub.

    *states* and *config* are accepted for a uniform call signature; *op_type*
    must be ``"arrival"`` or ``"departure"``.
    """
    _ = (states, config)
    if op_type not in (ARRIVAL, DEPARTURE):
        raise ValueError(f"op_type must be {ARRIVAL!r} or {DEPARTURE!r}, got {op_type!r}")
    return []


def derive_aircraft_category(states: Iterable[StateVector]) -> list[Observation]:
    """Aircraft category observations from the OpenSky ADS-B emitter category.

    PREFERS the OpenSky ADS-B emitter ``category`` integer on each
    :class:`~skrg_ops.opensky.StateVector` (positional field 17), mapping it to
    a readable label via :func:`category_label`. One row is emitted per distinct
    ``icao24`` that carries a usable category (first seen wins), tagged
    ``derived_adsb``. State vectors whose category is ``None`` or 0/1 (no usable
    type) contribute nothing here; a later icao24/callsign type lookup (not
    available offline) would be the partially-inferred fallback. No category is
    fabricated.
    """
    observations: list[Observation] = []
    seen: set[str] = set()
    for state in states:
        if state.icao24 in seen:
            continue
        label = category_label(state.category)
        if label is None:
            continue
        seen.add(state.icao24)
        observations.append(
            Observation(
                variable=VAR_AIRCRAFT_CATEGORY,
                value=None,
                unit=UNIT_CATEGORY,
                source=SOURCE_DERIVED_ADSB,
                flight_id=state.icao24,
                category=label,
            )
        )
    return observations


def go_around_observations() -> list[Observation]:
    """Return the go-around observations: always EMPTY, by design.

    Go-around is never derived or fabricated. It lives in the registry as an
    :data:`SOURCE_ASSUMPTION` variable with the justification
    :data:`GO_AROUND_JUSTIFICATION`; FEAT-004 lists it as a "suposicion a
    justificar". This function exists so the pipeline can call it uniformly and
    always gets zero observations.
    """
    return []


# ---------------------------------------------------------------------------
# Sample-size calculation and descriptive statistics (stdlib only).
# ---------------------------------------------------------------------------
# Two-sided normal critical values z for common confidence levels.
_Z_VALUES: dict[float, float] = {
    0.90: 1.645,
    0.95: 1.96,
    0.99: 2.576,
}


def _z_for_confidence(confidence: float) -> float:
    try:
        return _Z_VALUES[round(confidence, 2)]
    except KeyError as exc:
        supported = ", ".join(str(level) for level in sorted(_Z_VALUES))
        raise ValueError(
            f"unsupported confidence level {confidence!r}; supported: {supported}"
        ) from exc


def sample_size_for(stddev: float, error: float, confidence: float) -> int:
    """Return the required sample size ``n = ceil((z * s / E)^2)``.

    *stddev* is the pre-sample standard deviation ``s``, *error* the absolute
    margin of error ``E`` (same unit as the variable), and *confidence* the
    two-sided confidence level (0.90, 0.95 or 0.99). Example: ``s=60``,
    ``E=10``, ``confidence=0.95`` -> ``ceil((1.96 * 60 / 10) ** 2) = 139``.
    """
    if error <= 0:
        raise ValueError("error (E) must be positive")
    if stddev < 0:
        raise ValueError("stddev (s) must be non-negative")
    z = _z_for_confidence(confidence)
    return math.ceil((z * stddev / error) ** 2)


def descriptive_stats(values: Sequence[float]) -> DescriptiveStats:
    """Return descriptive statistics for *values* using the ``statistics`` module.

    Quartiles use ``statistics.quantiles(values, n=4)`` (requires at least two
    values); the sample standard deviation uses ``statistics.stdev`` (requires
    at least two values). With fewer values the corresponding fields are
    ``None`` rather than raising, so callers can report a thin pre-sample.
    """
    data = [float(v) for v in values]
    n = len(data)
    if n == 0:
        return DescriptiveStats(
            n=0, mean=None, stddev=None, min=None, q1=None, median=None, q3=None, max=None
        )
    mean = statistics.fmean(data)
    median = statistics.median(data)
    minimum = min(data)
    maximum = max(data)
    if n >= 2:
        stddev: float | None = statistics.stdev(data)
        q1, _med, q3 = statistics.quantiles(data, n=4)
    else:
        stddev = None
        q1 = None
        q3 = None
    return DescriptiveStats(
        n=n,
        mean=mean,
        stddev=stddev,
        min=minimum,
        q1=q1,
        median=median,
        q3=q3,
        max=maximum,
    )


def build_sample_size_report(
    observations_by_variable: dict[str, list[Observation]],
    confidence: float,
    error: float,
) -> list[SampleSizeReport]:
    """Build one :class:`SampleSizeReport` per NUMERIC variable in the registry.

    For each numeric variable (``VariableSpec.numeric``) the required ``n`` is
    computed from the pre-sample standard deviation of its observations via
    :func:`sample_size_for`; ``n_collected`` is the count of numeric
    observations and ``sufficient`` is ``n_collected >= n_required``.

    The required ``n`` is UNDETERMINED - reported as
    ``n_required = N_REQUIRED_UNDETERMINED`` (``-1``) with ``sufficient = False`` -
    whenever it cannot be computed meaningfully:

    * fewer than two observations (no computable standard deviation), or
    * a pre-sample standard deviation that is not meaningfully positive
      (``stddev <= 0``, i.e. all observations coincide). Here ``sample_size_for``
      would return ``n_required = 0`` and ``n_collected >= 0`` would be trivially
      true, so a zero-variance pre-sample would be mis-reported as "suficiente"
      after only a couple of coincidentally-equal values.

    Both cases fail CLOSED - an empty zero-observation stub (runway occupancy),
    a single-observation pre-sample, or a degenerate zero-variance pre-sample is
    never reported as "suficiente", matching ``docs/pendientes.md`` which
    requires those gaps to be flagged ``insuficiente``. Categorical and
    assumption variables are excluded (they get no report).
    """
    reports: list[SampleSizeReport] = []
    for variable in NUMERIC_VARIABLES:
        observations = observations_by_variable.get(variable, [])
        values = [o.value for o in observations if o.value is not None]
        n_collected = len(values)
        stddev = statistics.stdev([float(v) for v in values]) if n_collected >= 2 else None
        if stddev is not None and stddev > 0.0:
            n_required = sample_size_for(stddev, error, confidence)
            sufficient = n_collected >= n_required
        else:
            # Required n cannot be computed meaningfully: either fewer than two
            # observations (no stddev) or a degenerate pre-sample whose stddev is
            # not positive (all values coincide). Both are undetermined and
            # treated as NOT sufficient, so a zero-variance pre-sample is never
            # reported as enough data.
            n_required = N_REQUIRED_UNDETERMINED
            sufficient = False
        reports.append(
            SampleSizeReport(
                variable=variable,
                n_required=n_required,
                n_collected=n_collected,
                sufficient=sufficient,
                confidence=confidence,
                error=error,
            )
        )
    return reports
