"""Dataclasses for the 2026 plan model (R1).

A :class:`Plan` is a validated, typed view over ``plano/mde_2026.geojson``:
metadata plus a list of :class:`PlanFeature`. Each feature carries its seven
required properties as named fields, keeps the remaining (mostly numeric)
properties in :attr:`PlanFeature.props`, and keeps the parsed GeoJSON geometry
as a :class:`Geometry`. No coordinates are hand-written here; everything is
built by :func:`skrg_plano.schema.load_plan` from the GeoJSON source.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "Geometry",
    "PlanFeature",
    "PlanMetadata",
    "Plan",
    "CAPA_VALUES",
    "ESTADO_VALUES",
    "CONFIANZA_VALUES",
    "GEOMETRY_TYPES",
    "REQUIRED_PROPERTIES",
]

# Enumerations defined by R1 (kept here so model and schema share one source).
CAPA_VALUES: frozenset[str] = frozenset(
    {"lado_aire", "lado_tierra", "obras_2026", "plan_maestro", "referencias"}
)
ESTADO_VALUES: frozenset[str] = frozenset(
    {
        "operativo_2026",
        "en_obra_2026",
        "planificado_no_ejecutado",
        "futuro_sin_fecha",
        "referencia",
    }
)
CONFIANZA_VALUES: frozenset[str] = frozenset({"alta", "media", "baja"})
GEOMETRY_TYPES: frozenset[str] = frozenset({"Point", "LineString", "Polygon"})
REQUIRED_PROPERTIES: tuple[str, ...] = (
    "id",
    "nombre",
    "tipo",
    "capa",
    "estado",
    "confianza",
    "fuente",
)


@dataclass(frozen=True)
class Geometry:
    """A parsed GeoJSON geometry (Point, LineString or Polygon).

    ``coordinates`` keeps the raw GeoJSON nesting for the geometry type:

    * ``Point`` -> ``[lon, lat]``
    * ``LineString`` -> ``[[lon, lat], ...]``
    * ``Polygon`` -> ``[[[lon, lat], ...], ...]`` (first ring is the exterior)
    """

    type: str
    coordinates: Any


@dataclass(frozen=True)
class PlanFeature:
    """A single validated plan feature."""

    id: str
    nombre: str
    tipo: str
    capa: str
    estado: str
    confianza: str
    fuente: str
    geometry: Geometry
    props: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PlanMetadata:
    """Top-level ``metadata`` block of the FeatureCollection."""

    fecha_corte: str | None
    crs: str | None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Plan:
    """A validated plan: metadata plus an ordered list of features."""

    metadata: PlanMetadata
    features: list[PlanFeature]
