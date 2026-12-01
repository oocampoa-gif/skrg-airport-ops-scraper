"""R1 GeoJSON model + schema validation for the 2026 plan.

:func:`load_plan` reads ``plano/mde_2026.geojson`` with :mod:`json` from the
standard library, validates it against the rules in R1, and builds the typed
:class:`~skrg_plano.model.Plan`. Validation follows the error-message style of
:mod:`skrg_ops.config` (``_require`` / ``_as_*`` helpers that raise clear
``ValueError`` messages prefixed with a context string).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .model import (
    CAPA_VALUES,
    CONFIANZA_VALUES,
    ESTADO_VALUES,
    GEOMETRY_TYPES,
    REQUIRED_PROPERTIES,
    Geometry,
    Plan,
    PlanFeature,
    PlanMetadata,
)

__all__ = ["load_plan", "parse_plan", "validate_feature_collection"]


def _require(mapping: dict[str, Any], key: str, context: str) -> Any:
    if key not in mapping:
        raise ValueError(f"geojson: missing required key '{key}' in {context}")
    return mapping[key]


def _as_mapping(value: Any, context: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(
            f"geojson: expected a mapping for {context}, got {type(value).__name__}"
        )
    return value


def _as_list(value: Any, context: str) -> list[Any]:
    if not isinstance(value, list):
        raise ValueError(
            f"geojson: expected a list for {context}, got {type(value).__name__}"
        )
    return value


def _as_str(value: Any, context: str) -> str:
    if not isinstance(value, str):
        raise ValueError(
            f"geojson: expected a string for {context}, got {type(value).__name__}"
        )
    return value


def _as_number(value: Any, context: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"geojson: expected a number for {context}, got {value!r}")
    return float(value)


def _require_enum(value: Any, allowed: frozenset[str], context: str) -> str:
    text = _as_str(value, context)
    if text not in allowed:
        allowed_str = ", ".join(sorted(allowed))
        raise ValueError(
            f"geojson: {context} must be one of {{{allowed_str}}}, got {text!r}"
        )
    return text


def _validate_position(value: Any, context: str) -> None:
    """A GeoJSON position is an array of at least two numbers (lon, lat)."""
    coords = _as_list(value, context)
    if len(coords) < 2:
        raise ValueError(
            f"geojson: {context} must have at least 2 coordinates, got {len(coords)}"
        )
    for index, component in enumerate(coords):
        _as_number(component, f"{context}[{index}]")


def _validate_line(value: Any, context: str, *, min_points: int) -> None:
    points = _as_list(value, context)
    if len(points) < min_points:
        raise ValueError(
            f"geojson: {context} must have at least {min_points} positions, "
            f"got {len(points)}"
        )
    for index, point in enumerate(points):
        _validate_position(point, f"{context}[{index}]")


def _validate_polygon(value: Any, context: str) -> None:
    rings = _as_list(value, context)
    if not rings:
        raise ValueError(f"geojson: {context} must have at least one ring")
    for ring_index, ring in enumerate(rings):
        ring_ctx = f"{context}[ring {ring_index}]"
        # A linear ring needs at least 4 positions (closed triangle).
        _validate_line(ring, ring_ctx, min_points=4)
        points = _as_list(ring, ring_ctx)
        if points[0] != points[-1]:
            raise ValueError(
                f"geojson: {ring_ctx} is not closed "
                f"(first position {points[0]!r} != last {points[-1]!r})"
            )


def _validate_geometry(value: Any, context: str) -> Geometry:
    geom = _as_mapping(value, context)
    geom_type = _as_str(_require(geom, "type", context), f"{context}.type")
    if geom_type not in GEOMETRY_TYPES:
        allowed = ", ".join(sorted(GEOMETRY_TYPES))
        raise ValueError(
            f"geojson: {context}.type must be one of {{{allowed}}}, got {geom_type!r}"
        )
    coordinates = _require(geom, "coordinates", context)
    coord_ctx = f"{context}.coordinates"
    if geom_type == "Point":
        _validate_position(coordinates, coord_ctx)
    elif geom_type == "LineString":
        _validate_line(coordinates, coord_ctx, min_points=2)
    else:  # Polygon
        _validate_polygon(coordinates, coord_ctx)
    return Geometry(type=geom_type, coordinates=coordinates)


def _build_feature(value: Any, context: str) -> PlanFeature:
    feature = _as_mapping(value, context)
    feature_type = _as_str(_require(feature, "type", context), f"{context}.type")
    if feature_type != "Feature":
        raise ValueError(
            f"geojson: {context}.type must be 'Feature', got {feature_type!r}"
        )

    properties = _as_mapping(
        _require(feature, "properties", context), f"{context}.properties"
    )
    for key in REQUIRED_PROPERTIES:
        _require(properties, key, f"{context}.properties")

    feature_id = _as_str(properties["id"], f"{context}.properties.id")
    prop_ctx = f"feature '{feature_id}'"

    geometry = _validate_geometry(
        _require(feature, "geometry", context), f"{prop_ctx}.geometry"
    )

    props = {
        key: properties[key] for key in properties if key not in REQUIRED_PROPERTIES
    }

    return PlanFeature(
        id=feature_id,
        nombre=_as_str(properties["nombre"], f"{prop_ctx}.nombre"),
        tipo=_as_str(properties["tipo"], f"{prop_ctx}.tipo"),
        capa=_require_enum(properties["capa"], CAPA_VALUES, f"{prop_ctx}.capa"),
        estado=_require_enum(
            properties["estado"], ESTADO_VALUES, f"{prop_ctx}.estado"
        ),
        confianza=_require_enum(
            properties["confianza"], CONFIANZA_VALUES, f"{prop_ctx}.confianza"
        ),
        fuente=_as_str(properties["fuente"], f"{prop_ctx}.fuente"),
        geometry=geometry,
        props=props,
    )


def _build_metadata(data: dict[str, Any]) -> PlanMetadata:
    raw = data.get("metadata")
    if raw is None:
        return PlanMetadata(fecha_corte=None, crs=None, raw={})
    mapping = _as_mapping(raw, "metadata")
    fecha = mapping.get("fecha_corte")
    crs = mapping.get("crs")
    return PlanMetadata(
        fecha_corte=str(fecha) if fecha is not None else None,
        crs=str(crs) if crs is not None else None,
        raw=mapping,
    )


def validate_feature_collection(data: dict[str, Any]) -> list[PlanFeature]:
    """Validate a parsed FeatureCollection mapping and return its features.

    Raises :class:`ValueError` on any violation of the R1 schema.
    """
    collection_type = _as_str(_require(data, "type", "document"), "document.type")
    if collection_type != "FeatureCollection":
        raise ValueError(
            f"geojson: document.type must be 'FeatureCollection', got {collection_type!r}"
        )
    raw_features = _as_list(_require(data, "features", "document"), "document.features")
    features: list[PlanFeature] = []
    for index, raw_feature in enumerate(raw_features):
        features.append(_build_feature(raw_feature, f"features[{index}]"))
    return features


def parse_plan(text: str) -> Plan:
    """Parse GeoJSON *text* into a validated :class:`Plan`."""
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("geojson: top-level document must be a mapping")
    features = validate_feature_collection(data)
    return Plan(metadata=_build_metadata(data), features=features)


def load_plan(path: str | Path = "plano/mde_2026.geojson") -> Plan:
    """Load, validate and build the :class:`Plan` from the GeoJSON at *path*."""
    text = Path(path).read_text(encoding="utf-8")
    return parse_plan(text)
