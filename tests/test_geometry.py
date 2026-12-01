"""Tests for the haversine geometry module."""

from __future__ import annotations

from pathlib import Path

from skrg_ops.config import Config, Gate, Threshold, load_config
from skrg_ops.geometry import (
    distances_from_config,
    gate_to_threshold,
    haversine,
    runway_length,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_haversine_one_degree_latitude() -> None:
    # One degree of latitude is approximately 111 km anywhere on Earth.
    distance = haversine(0.0, 0.0, 1.0, 0.0)
    assert abs(distance - 111_195.0) < 50.0


def test_haversine_zero_distance() -> None:
    assert haversine(6.1645, -75.4231, 6.1645, -75.4231) == 0.0


def test_haversine_skrg_threshold_pair() -> None:
    # Hand-checked distance between the two SKRG runway thresholds in config.yaml
    # (real 2026-plan coordinates for ends 01 and 19).
    distance = haversine(6.14933, -75.42310, 6.18033, -75.42317)
    assert abs(distance - 3447.05) < 1.0


def test_runway_length_is_symmetric() -> None:
    a = Threshold(name="01", lat=6.14933, lon=-75.42310)
    b = Threshold(name="19", lat=6.18033, lon=-75.42317)
    assert runway_length(a, b) == runway_length(b, a)


def test_gate_to_threshold_matches_haversine() -> None:
    gate = Gate(name="G1", lat=6.17106, lon=-75.42706)
    threshold = Threshold(name="01", lat=6.14933, lon=-75.42310)
    assert gate_to_threshold(gate, threshold) == haversine(
        gate.lat, gate.lon, threshold.lat, threshold.lon
    )


def test_distances_from_config_keys() -> None:
    config: Config = load_config(REPO_ROOT / "config.yaml")
    distances = distances_from_config(config)

    assert "runway_length" in distances
    assert "threshold_01_to_19" in distances
    assert "gate_G1_to_threshold_01" in distances
    assert "gate_G1_to_threshold_19" in distances

    # runway_length equals the threshold-to-threshold distance.
    assert distances["runway_length"] == distances["threshold_01_to_19"]
    # Real SKRG runway length from the 2026-plan thresholds (~3.45 km), which is
    # within the valid range for the single physical runway 01/19.
    assert abs(distances["runway_length"] - 3447.05) < 1.0
    assert 3400.0 <= distances["runway_length"] <= 3520.0
    assert all(value >= 0.0 for value in distances.values())
