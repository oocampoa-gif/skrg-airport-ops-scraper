"""R8 GeoJSON schema validation for the 2026 plan (skrg_plano).

Valid data loads to the 28 committed features; tampered copies of the real
feature dicts each raise ``ValueError``. The invalid inputs are built in memory
by mutating the real parsed GeoJSON and re-serializing, so the tests exercise
the real validator in :mod:`skrg_plano.schema` rather than static strings.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from skrg_plano.schema import load_plan, parse_plan

REPO_ROOT = Path(__file__).resolve().parents[1]
GEOJSON = REPO_ROOT / "plano" / "mde_2026.geojson"


def _raw() -> dict[str, Any]:
    """The real committed FeatureCollection parsed as a plain dict."""
    return json.loads(GEOJSON.read_text(encoding="utf-8"))


def test_valid_geojson_loads_28_features() -> None:
    plan = load_plan(GEOJSON)
    # Source of truth is the committed data: it holds 28 features.
    assert len(plan.features) == 28
    assert plan.metadata.fecha_corte == "2026-12-01"


def test_missing_required_property_raises() -> None:
    data = _raw()
    del data["features"][0]["properties"]["fuente"]
    with pytest.raises(ValueError, match="fuente"):
        parse_plan(json.dumps(data))


def test_estado_not_in_enum_raises() -> None:
    data = _raw()
    data["features"][0]["properties"]["estado"] = "no_such_estado"
    with pytest.raises(ValueError, match="estado"):
        parse_plan(json.dumps(data))


def test_confianza_not_in_enum_raises() -> None:
    data = _raw()
    data["features"][0]["properties"]["confianza"] = "altisima"
    with pytest.raises(ValueError, match="confianza"):
        parse_plan(json.dumps(data))


def test_capa_not_in_enum_raises() -> None:
    data = _raw()
    data["features"][0]["properties"]["capa"] = "no_such_capa"
    with pytest.raises(ValueError, match="capa"):
        parse_plan(json.dumps(data))


def _first_polygon_index(data: dict[str, Any]) -> int:
    for index, feature in enumerate(data["features"]):
        if feature["geometry"]["type"] == "Polygon":
            return index
    raise AssertionError("fixture has no polygon feature to tamper with")


def test_unclosed_polygon_raises() -> None:
    data = _raw()
    index = _first_polygon_index(data)
    ring = data["features"][index]["geometry"]["coordinates"][0]
    # Drop the closing vertex so the ring no longer closes on itself.
    assert ring[0] == ring[-1]
    data["features"][index]["geometry"]["coordinates"][0] = ring[:-1] + [
        [ring[-1][0] + 0.001, ring[-1][1] + 0.001]
    ]
    with pytest.raises(ValueError, match="not closed"):
        parse_plan(json.dumps(data))


def test_malformed_polygon_too_few_points_raises() -> None:
    data = _raw()
    index = _first_polygon_index(data)
    # A linear ring needs at least four positions; keep only two.
    ring = data["features"][index]["geometry"]["coordinates"][0]
    data["features"][index]["geometry"]["coordinates"][0] = ring[:2]
    with pytest.raises(ValueError, match="at least 4 positions"):
        parse_plan(json.dumps(data))


def test_geometry_type_not_allowed_raises() -> None:
    data = _raw()
    data["features"][0]["geometry"]["type"] = "MultiPolygon"
    with pytest.raises(ValueError, match="type must be one of"):
        parse_plan(json.dumps(data))


def test_non_feature_collection_raises() -> None:
    data = _raw()
    data["type"] = "NotACollection"
    with pytest.raises(ValueError, match="FeatureCollection"):
        parse_plan(json.dumps(data))


def test_deep_copy_mutation_does_not_affect_valid_load() -> None:
    # Guard: mutating a copy must not change the real file on disk.
    data = _raw()
    tampered = copy.deepcopy(data)
    tampered["features"][0]["properties"]["estado"] = "bogus"
    with pytest.raises(ValueError):
        parse_plan(json.dumps(tampered))
    # The real file still loads cleanly with all 28 features.
    assert len(load_plan(GEOJSON).features) == 28
