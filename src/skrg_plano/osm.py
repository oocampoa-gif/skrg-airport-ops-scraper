"""R7 reproducible OSM/Overpass geometry refinement for the 2026 plan.

This module refines the *low-confidence* geometry of the plan against
OpenStreetMap data served by the Overpass API. It is split into two layers so
the real work can be exercised offline:

* **Network layer** (:func:`fetch_overpass`) talks to the real Overpass API with
  :mod:`urllib.request` (standard library only), parameterized by the bounding
  box and the ``aeroway`` filter. It mirrors the graceful-degradation posture of
  :mod:`skrg_ops.opensky`: on any network failure it raises
  :class:`OverpassError` with actionable guidance instead of a bare traceback.
* **Pure layer** (:func:`parse_overpass_elements`, :func:`merge_osm`) takes a
  decoded Overpass payload plus the current :class:`~skrg_plano.model.Plan` and
  returns an updated feature list and a changelog. This layer makes no network
  calls and is what the FEAT-005 tests exercise against a committed fixture.

Merge rules (enforced in code and asserted as invariants):

* Only features whose ``confianza`` is ``media`` or ``baja`` may be replaced by
  a matching OSM element. The match is by ``tipo``/``aeroway`` correspondence
  (see :data:`AEROWAY_TO_TIPO`).
* When replaced, the feature takes the OSM geometry, its ``confianza`` is raised
  (``baja`` -> ``media``, ``media`` -> ``alta``), and OpenStreetMap is appended
  to ``fuente``.
* ``confianza=alta`` features are never touched, and in particular the
  thresholds (``THR-01``, ``THR-19``), the runway axis (``RWY-AXIS``) and the
  GPX trace (``REF-GPX``) are protected explicitly and asserted unchanged.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from .model import Geometry, Plan, PlanFeature

__all__ = [
    "OVERPASS_URL",
    "SKRG_BBOX",
    "AEROWAY_FILTER",
    "AEROWAY_TO_TIPO",
    "PROTECTED_IDS",
    "OverpassError",
    "OsmElement",
    "GeometryChange",
    "BoundingBox",
    "build_overpass_query",
    "fetch_overpass",
    "parse_overpass_elements",
    "merge_osm",
    "format_changelog",
]

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
"""Public Overpass API endpoint used for live refinement."""

# The aeroway classes R7 downloads, and how each maps onto a plan ``tipo``.
AEROWAY_TO_TIPO: dict[str, str] = {
    "runway": "pista",
    "taxiway": "rodaje",
    "apron": "plataforma",
    "terminal": "terminal",
    "hangar": "carga",
}
"""OSM ``aeroway`` value -> plan ``tipo`` it may refine."""

AEROWAY_FILTER: tuple[str, ...] = tuple(AEROWAY_TO_TIPO)
"""Ordered aeroway classes requested from Overpass."""

# Features that must never change, regardless of confianza. The thresholds, the
# runway axis and the user GPX trace are the plan's anchors of truth.
PROTECTED_IDS: frozenset[str] = frozenset({"THR-01", "THR-19", "RWY-AXIS", "REF-GPX"})
"""Feature ids that are protected byte-for-byte even if logic changed."""

_CONFIANZA_UP: dict[str, str] = {"baja": "media", "media": "alta"}
"""How a refined feature's confianza is raised by OSM match quality."""

_OSM_CREDIT = "OpenStreetMap (Overpass API)"

# An opener matches the ``urllib.request.urlopen`` call signature we rely on.
Opener = Callable[..., Any]

_DEFAULT_TIMEOUT_S = 30.0


@dataclass(frozen=True)
class BoundingBox:
    """A geographic bounding box in decimal degrees (south, west, north, east)."""

    south: float
    west: float
    north: float
    east: float


SKRG_BBOX = BoundingBox(south=6.140, west=-75.440, north=6.190, east=-75.410)
"""The SKRG/MDE bounding box R7 downloads (south, west, north, east)."""


class OverpassError(RuntimeError):
    """Raised when fetching from Overpass fails (network, HTTP, or bad payload)."""


@dataclass(frozen=True)
class OsmElement:
    """A single parsed Overpass element with its aeroway class and geometry.

    ``geometry`` is a validated :class:`~skrg_plano.model.Geometry` built from the
    element's ``geometry`` array (a ``LineString`` for open ways, a ``Polygon``
    for closed ways). ``osm_id`` and ``osm_type`` identify the source element.
    """

    osm_type: str
    osm_id: int
    aeroway: str
    tipo: str
    geometry: Geometry
    tags: dict[str, str]


@dataclass(frozen=True)
class GeometryChange:
    """A single applied refinement, logged to ``docs/cambios_geometria.md``."""

    feature_id: str
    nombre: str
    tipo: str
    old_confianza: str
    new_confianza: str
    osm_type: str
    osm_id: int
    source: str


def build_overpass_query(bbox: BoundingBox) -> str:
    """Build the Overpass QL query for the R7 aeroway classes within *bbox*.

    The query asks for ways tagged with each of :data:`AEROWAY_FILTER` inside
    *bbox* and returns their geometry (``out geom``) so no second round-trip is
    needed to resolve node coordinates.
    """
    bbox_clause = f"({bbox.south},{bbox.west},{bbox.north},{bbox.east})"
    selectors = "".join(
        f'way["aeroway"="{value}"]{bbox_clause};' for value in AEROWAY_FILTER
    )
    return f"[out:json][timeout:60];({selectors});out geom;"


def fetch_overpass(
    bbox: BoundingBox = SKRG_BBOX,
    opener: Opener | None = None,
    timeout: float = _DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """Fetch the raw Overpass JSON payload for *bbox*.

    Network access goes through *opener* (default :func:`urllib.request.urlopen`)
    so tests can inject a fake returning fixture bytes and make NO real network
    calls. Raises :class:`OverpassError` with actionable guidance on any network
    error, timeout, or malformed response, never a bare traceback.
    """
    if opener is None:
        opener = urllib.request.urlopen

    query = build_overpass_query(bbox)
    request = urllib.request.Request(
        OVERPASS_URL,
        data=query.encode("utf-8"),
        headers={"User-Agent": "skrg-plano/0.1 (OSM geometry refinement)"},
    )

    try:
        with opener(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        raise OverpassError(
            f"Overpass returned HTTP {exc.code} for {OVERPASS_URL}. "
            "If this is 429/504 the public instance is rate limited or busy; "
            "retry later or use a mirror."
        ) from exc
    except urllib.error.URLError as exc:
        raise OverpassError(
            f"Could not reach Overpass at {OVERPASS_URL} ({exc.reason}). "
            "Check your network connection; this sandbox has no outbound access, "
            "so run live refinement on a networked host or validate the merge "
            "logic offline against tests/fixtures/overpass_skrg_sample.json."
        ) from exc
    except (TimeoutError, OSError) as exc:
        raise OverpassError(
            f"Network error contacting Overpass at {OVERPASS_URL}: {exc}. "
            "Retry later or run offline against the committed fixture."
        ) from exc

    try:
        payload = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise OverpassError(
            f"Overpass response from {OVERPASS_URL} was not valid JSON: {exc}"
        ) from exc
    if not isinstance(payload, dict):
        raise OverpassError("Overpass response JSON was not an object with 'elements'")
    return payload


def _geometry_from_overpass(points: list[dict[str, Any]]) -> Geometry:
    """Build a Geometry from an Overpass ``geometry`` array of {lat, lon}.

    A closed ring (first point equals last) becomes a ``Polygon``; otherwise a
    ``LineString``. Coordinates are emitted as GeoJSON ``[lon, lat]`` pairs.
    """
    coords: list[list[float]] = []
    for point in points:
        lat = point["lat"]
        lon = point["lon"]
        if isinstance(lat, bool) or not isinstance(lat, (int, float)):
            raise OverpassError(f"Overpass geometry has a non-numeric lat: {lat!r}")
        if isinstance(lon, bool) or not isinstance(lon, (int, float)):
            raise OverpassError(f"Overpass geometry has a non-numeric lon: {lon!r}")
        coords.append([float(lon), float(lat)])

    if len(coords) >= 4 and coords[0] == coords[-1]:
        return Geometry(type="Polygon", coordinates=[coords])
    return Geometry(type="LineString", coordinates=coords)


def parse_overpass_elements(payload: dict[str, Any]) -> list[OsmElement]:
    """Parse a decoded Overpass payload into :class:`OsmElement` records.

    Only ways carrying an ``aeroway`` tag in :data:`AEROWAY_TO_TIPO` and a
    non-empty ``geometry`` array are kept; anything else is ignored. Raises
    :class:`OverpassError` on a structurally invalid payload.
    """
    raw_elements = payload.get("elements")
    if raw_elements is None:
        return []
    if not isinstance(raw_elements, list):
        raise OverpassError("Overpass payload 'elements' is not a list")

    elements: list[OsmElement] = []
    for raw in raw_elements:
        if not isinstance(raw, dict):
            raise OverpassError("Overpass element is not an object")
        tags = raw.get("tags")
        if not isinstance(tags, dict):
            continue
        aeroway = tags.get("aeroway")
        if not isinstance(aeroway, str) or aeroway not in AEROWAY_TO_TIPO:
            continue
        geometry_points = raw.get("geometry")
        if not isinstance(geometry_points, list) or not geometry_points:
            continue
        geometry = _geometry_from_overpass(geometry_points)
        elements.append(
            OsmElement(
                osm_type=str(raw.get("type", "way")),
                osm_id=int(raw.get("id", 0)),
                aeroway=aeroway,
                tipo=AEROWAY_TO_TIPO[aeroway],
                geometry=geometry,
                tags={str(k): str(v) for k, v in tags.items()},
            )
        )
    return elements


def _refine_fuente(existing: str) -> str:
    """Append the OpenStreetMap credit to *existing* without duplicating it."""
    if _OSM_CREDIT in existing:
        return existing
    if not existing or existing == "Esquemático":
        return _OSM_CREDIT
    return f"{existing}; {_OSM_CREDIT}"


def _is_refinable(feature: PlanFeature) -> bool:
    """A feature may be refined only if it is media/baja and not protected."""
    if feature.id in PROTECTED_IDS:
        return False
    return feature.confianza in _CONFIANZA_UP


def _best_match(
    feature: PlanFeature, elements: list[OsmElement], used: set[tuple[str, int]]
) -> OsmElement | None:
    """Return the first unused OSM element whose tipo matches *feature*."""
    for element in elements:
        key = (element.osm_type, element.osm_id)
        if key in used:
            continue
        if element.tipo == feature.tipo:
            return element
    return None


def merge_osm(
    plan: Plan, elements: list[OsmElement]
) -> tuple[list[PlanFeature], list[GeometryChange]]:
    """Merge OSM *elements* into *plan*, returning updated features + changelog.

    This is the pure core of R7. It preserves feature order, replaces only the
    geometry of media/baja features that find a matching OSM element, raises
    their ``confianza`` and credits OpenStreetMap in ``fuente``. Every protected
    or ``confianza=alta`` feature is returned byte-for-byte unchanged; this is
    asserted before returning so a logic regression fails loudly.
    """
    original_by_id = {feature.id: feature for feature in plan.features}
    updated: list[PlanFeature] = []
    changes: list[GeometryChange] = []
    used: set[tuple[str, int]] = set()

    for feature in plan.features:
        if not _is_refinable(feature):
            updated.append(feature)
            continue
        match = _best_match(feature, elements, used)
        if match is None:
            updated.append(feature)
            continue

        used.add((match.osm_type, match.osm_id))
        new_confianza = _CONFIANZA_UP[feature.confianza]
        refined = replace(
            feature,
            geometry=match.geometry,
            confianza=new_confianza,
            fuente=_refine_fuente(feature.fuente),
        )
        updated.append(refined)
        changes.append(
            GeometryChange(
                feature_id=feature.id,
                nombre=feature.nombre,
                tipo=feature.tipo,
                old_confianza=feature.confianza,
                new_confianza=new_confianza,
                osm_type=match.osm_type,
                osm_id=match.osm_id,
                source=_OSM_CREDIT,
            )
        )

    _assert_invariants(original_by_id, updated)
    return updated, changes


def _assert_invariants(
    original_by_id: dict[str, PlanFeature], updated: list[PlanFeature]
) -> None:
    """Fail loudly if any protected or alta feature was altered."""
    updated_by_id = {feature.id: feature for feature in updated}
    if set(updated_by_id) != set(original_by_id):
        raise AssertionError("merge_osm changed the set of feature ids")
    for feature_id, original in original_by_id.items():
        current = updated_by_id[feature_id]
        must_be_frozen = feature_id in PROTECTED_IDS or original.confianza == "alta"
        if must_be_frozen and current != original:
            raise AssertionError(
                f"merge_osm altered protected/alta feature {feature_id!r}"
            )


def format_changelog(changes: list[GeometryChange]) -> list[str]:
    """Render *changes* as one human-readable Markdown bullet each."""
    lines: list[str] = []
    for change in changes:
        lines.append(
            f"- `{change.feature_id}` ({change.tipo}) - {change.nombre}: "
            f"geometry replaced from OSM {change.osm_type}/{change.osm_id}; "
            f"confianza {change.old_confianza} -> {change.new_confianza}; "
            f"source: {change.source}."
        )
    return lines
