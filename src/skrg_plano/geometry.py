"""R4 per-feature geometry: lengths (meters) and areas (square meters).

Lengths are great-circle distances summed along a LineString (or along the
long axis of the runway polygon). Areas project lon/lat to local meters with an
equirectangular approximation at the airport reference latitude and then apply
the shoelace formula.

The haversine here is re-implemented locally (identical formula and Earth
radius as :func:`skrg_ops.geometry.haversine`) so the viewer package stays fully
decoupled from ``skrg_ops``: ``skrg_ops.geometry`` imports ``skrg_ops.config``,
and this package deliberately takes no dependency on that subproject.
"""

from __future__ import annotations

from math import asin, cos, radians, sin, sqrt

from .model import Geometry, PlanFeature

__all__ = [
    "EARTH_RADIUS_M",
    "REFERENCE_LAT",
    "haversine",
    "feature_length_m",
    "feature_area_m2",
    "feature_metric",
]

EARTH_RADIUS_M = 6_371_000.0
"""Mean Earth radius in meters (same value used across both subprojects)."""

REFERENCE_LAT = 6.1645
"""Airport reference latitude (deg) used for the equirectangular projection."""


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in meters between two WGS84 points (decimal deg)."""
    phi1 = radians(lat1)
    phi2 = radians(lat2)
    d_phi = radians(lat2 - lat1)
    d_lambda = radians(lon2 - lon1)
    a = sin(d_phi / 2) ** 2 + cos(phi1) * cos(phi2) * sin(d_lambda / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(sqrt(a))


def _line_length_m(points: list[list[float]]) -> float:
    """Sum of haversine distances along an ordered list of [lon, lat] points."""
    total = 0.0
    for (lon1, lat1), (lon2, lat2) in zip(points, points[1:], strict=False):
        total += haversine(lat1, lon1, lat2, lon2)
    return total


def _polygon_axis_length_m(exterior: list[list[float]]) -> float:
    """Longest edge between any two vertices of a polygon ring.

    For the elongated runway polygon this is the threshold-to-threshold
    distance (the runway's long axis), which is what R4/R8 expect.
    """
    best = 0.0
    count = len(exterior)
    for i in range(count):
        lon1, lat1 = exterior[i][0], exterior[i][1]
        for j in range(i + 1, count):
            lon2, lat2 = exterior[j][0], exterior[j][1]
            best = max(best, haversine(lat1, lon1, lat2, lon2))
    return best


def _project_xy(lon: float, lat: float) -> tuple[float, float]:
    """Equirectangular projection of lon/lat to local meters at REFERENCE_LAT.

    ``dx = radians(lon) * R * cos(lat0)`` and ``dy = radians(lat) * R``. A shared
    origin is unnecessary for the shoelace area, which depends only on vertex
    differences, so coordinates are projected about (0, 0).
    """
    x = radians(lon) * EARTH_RADIUS_M * cos(radians(REFERENCE_LAT))
    y = radians(lat) * EARTH_RADIUS_M
    return x, y


def _ring_area_m2(ring: list[list[float]]) -> float:
    """Absolute shoelace area (m^2) of a projected lon/lat ring."""
    projected = [_project_xy(point[0], point[1]) for point in ring]
    acc = 0.0
    for (x1, y1), (x2, y2) in zip(projected, projected[1:], strict=False):
        acc += x1 * y2 - x2 * y1
    return abs(acc) / 2.0


def feature_length_m(feature: PlanFeature) -> float | None:
    """Length in meters for a line/runway feature.

    * ``LineString`` -> summed great-circle length along the vertices.
    * ``Polygon`` -> threshold-to-threshold long-axis length (longest diagonal),
      matching the runway where the axis equals the runway length.
    * ``Point`` -> ``None`` (a point has no length).
    """
    geometry: Geometry = feature.geometry
    if geometry.type == "LineString":
        return _line_length_m(geometry.coordinates)
    if geometry.type == "Polygon":
        return _polygon_axis_length_m(geometry.coordinates[0])
    return None


def feature_area_m2(feature: PlanFeature) -> float | None:
    """Area in square meters for a ``Polygon`` feature, else ``None``.

    Uses the exterior ring only (interior holes are not present in this plan).
    """
    geometry: Geometry = feature.geometry
    if geometry.type != "Polygon":
        return None
    return _ring_area_m2(geometry.coordinates[0])


def feature_metric(feature: PlanFeature) -> float | None:
    """Return the relevant derived metric for *feature*.

    Area for polygons, length for lines, ``None`` for points.
    """
    if feature.geometry.type == "Polygon":
        return feature_area_m2(feature)
    return feature_length_m(feature)
