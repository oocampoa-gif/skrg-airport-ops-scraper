"""R8 numeric geometry checks for the 2026 plan (skrg_plano).

Mirrors tests/test_geometry.py (which asserts the ~3447 m runway length from
config.yaml) but drives everything off the committed GeoJSON: the runway length
computed between the THR-01 and THR-19 coordinates is between 3400 and 3520 m,
and polygon areas are plausible positive values with a tolerance rather than a
pinned float.
"""

from __future__ import annotations

from pathlib import Path

from skrg_plano.geometry import (
    feature_area_m2,
    feature_length_m,
    feature_metric,
    haversine,
)
from skrg_plano.model import PlanFeature
from skrg_plano.schema import load_plan

REPO_ROOT = Path(__file__).resolve().parents[1]
GEOJSON = REPO_ROOT / "plano" / "mde_2026.geojson"


def _by_id(features: list[PlanFeature], feature_id: str) -> PlanFeature:
    for feature in features:
        if feature.id == feature_id:
            return feature
    raise AssertionError(f"feature {feature_id!r} not found in the plan")


def test_runway_length_between_thresholds_in_range() -> None:
    plan = load_plan(GEOJSON)
    thr01 = _by_id(plan.features, "THR-01")
    thr19 = _by_id(plan.features, "THR-19")
    # GeoJSON positions are [lon, lat].
    lon1, lat1 = thr01.geometry.coordinates
    lon2, lat2 = thr19.geometry.coordinates
    length = haversine(lat1, lon1, lat2, lon2)
    # Real SKRG runway 01/19 is ~3447 m between the 2026-plan thresholds.
    assert 3400.0 < length < 3520.0


def test_runway_polygon_axis_matches_threshold_distance() -> None:
    plan = load_plan(GEOJSON)
    runway = _by_id(plan.features, "RWY-01-19")
    axis = feature_length_m(runway)
    assert axis is not None
    # The runway polygon's long axis is the runway length, same range.
    assert 3400.0 < axis < 3520.0


def test_terminal_and_apron_areas_are_plausible() -> None:
    plan = load_plan(GEOJSON)
    terminal = _by_id(plan.features, "TERM-PAX")
    apron = _by_id(plan.features, "APR-COM")

    term_area = feature_area_m2(terminal)
    apron_area = feature_area_m2(apron)
    assert term_area is not None and term_area > 0.0
    assert apron_area is not None and apron_area > 0.0
    # Both are sizeable airport surfaces: tens of thousands of square meters,
    # asserted with a wide tolerance (no pinned float).
    assert 1_000.0 < term_area < 5_000_000.0
    assert 10_000.0 < apron_area < 5_000_000.0


def test_point_feature_has_no_area_or_length() -> None:
    plan = load_plan(GEOJSON)
    thr01 = _by_id(plan.features, "THR-01")
    assert feature_area_m2(thr01) is None
    assert feature_length_m(thr01) is None
    assert feature_metric(thr01) is None


def test_feature_metric_picks_area_for_polygon_length_for_line() -> None:
    plan = load_plan(GEOJSON)
    runway_poly = _by_id(plan.features, "RWY-01-19")
    axis_line = _by_id(plan.features, "RWY-AXIS")
    # Polygon -> area; LineString -> length.
    assert feature_metric(runway_poly) == feature_area_m2(runway_poly)
    assert feature_metric(axis_line) == feature_length_m(axis_line)
