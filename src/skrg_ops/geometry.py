"""Runway and gate geometry derived from lat/lon coordinates.

All distances are great-circle distances computed with the haversine formula and
returned in meters. These pure functions let a user paste coordinates from
Google Maps into ``config.yaml`` and get derived distances (runway length,
threshold-to-threshold, gate-to-threshold) without doing any arithmetic.
"""

from __future__ import annotations

from math import asin, cos, radians, sin, sqrt

from .config import Config, Gate, Threshold

__all__ = [
    "EARTH_RADIUS_M",
    "haversine",
    "runway_length",
    "gate_to_threshold",
    "distances_from_config",
]

EARTH_RADIUS_M = 6_371_000.0
"""Mean Earth radius in meters used for haversine distances."""


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in meters between two WGS84 points.

    Arguments are decimal degrees. Result is in meters.
    """
    phi1 = radians(lat1)
    phi2 = radians(lat2)
    d_phi = radians(lat2 - lat1)
    d_lambda = radians(lon2 - lon1)
    a = sin(d_phi / 2) ** 2 + cos(phi1) * cos(phi2) * sin(d_lambda / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(sqrt(a))


def runway_length(threshold_a: Threshold, threshold_b: Threshold) -> float:
    """Distance in meters between two runway thresholds (the runway length)."""
    return haversine(threshold_a.lat, threshold_a.lon, threshold_b.lat, threshold_b.lon)


def gate_to_threshold(gate: Gate, threshold: Threshold) -> float:
    """Straight-line distance in meters from a gate to a runway threshold."""
    return haversine(gate.lat, gate.lon, threshold.lat, threshold.lon)


def distances_from_config(config: Config) -> dict[str, float]:
    """Return derived distances (meters) for the runway and gates in *config*.

    Keys:
        ``runway_length``: distance between the two runway thresholds (only when
            exactly two thresholds are configured).
        ``threshold_<A>_to_<B>``: distance between each unordered threshold pair.
        ``gate_<gate>_to_threshold_<end>``: distance from each gate to each
            runway end.
    """
    distances: dict[str, float] = {}
    thresholds = config.runway.thresholds
    names = list(thresholds)

    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a = thresholds[names[i]]
            b = thresholds[names[j]]
            distances[f"threshold_{a.name}_to_{b.name}"] = runway_length(a, b)

    if len(names) == 2:
        distances["runway_length"] = runway_length(thresholds[names[0]], thresholds[names[1]])

    for gate in config.runway.gates:
        for name, threshold in thresholds.items():
            key = f"gate_{gate.name}_to_threshold_{name}"
            distances[key] = gate_to_threshold(gate, threshold)

    return distances
