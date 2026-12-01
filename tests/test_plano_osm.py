"""R7 OSM/Overpass refinement: pure merge invariants + fetch failure handling.

The merge is exercised fully offline against the committed Overpass fixture and
the real Plan. The network fetch path is checked by monkeypatching the opener
to raise ``urllib.error.URLError`` so the code degrades to an ``OverpassError``
(and the CLI to a non-zero exit) WITHOUT a real network call.
"""

from __future__ import annotations

import json
import urllib.error
from pathlib import Path
from typing import Any

import pytest

from skrg_plano.cli import main
from skrg_plano.model import Plan, PlanFeature
from skrg_plano.osm import (
    PROTECTED_IDS,
    GeometryChange,
    OverpassError,
    build_overpass_query,
    fetch_overpass,
    merge_osm,
    parse_overpass_elements,
)
from skrg_plano.schema import load_plan

REPO_ROOT = Path(__file__).resolve().parents[1]
GEOJSON = REPO_ROOT / "plano" / "mde_2026.geojson"
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "overpass_skrg_sample.json"


def _plan() -> Plan:
    return load_plan(GEOJSON)


def _elements() -> list[Any]:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return parse_overpass_elements(payload)


def _by_id(features: list[PlanFeature], feature_id: str) -> PlanFeature:
    for feature in features:
        if feature.id == feature_id:
            return feature
    raise AssertionError(f"feature {feature_id!r} not found")


def test_merge_updates_only_media_baja_features() -> None:
    plan = _plan()
    updated, changes = merge_osm(plan, _elements())

    original_by_id = {f.id: f for f in plan.features}
    updated_by_id = {f.id: f for f in updated}
    assert set(updated_by_id) == set(original_by_id)

    changed_ids = {c.feature_id for c in changes}
    for feature_id, original in original_by_id.items():
        current = updated_by_id[feature_id]
        if feature_id in changed_ids:
            # Only media/baja originals may change.
            assert original.confianza in {"media", "baja"}
        else:
            # Everything else is byte-for-byte identical.
            assert current == original


def test_protected_and_alta_features_untouched() -> None:
    plan = _plan()
    updated, _ = merge_osm(plan, _elements())
    original_by_id = {f.id: f for f in plan.features}
    updated_by_id = {f.id: f for f in updated}

    # Explicit anchors: thresholds, runway axis, GPX trace.
    for feature_id in ("THR-01", "THR-19", "RWY-AXIS", "REF-GPX"):
        assert feature_id in PROTECTED_IDS
        assert updated_by_id[feature_id] == original_by_id[feature_id]

    # Every confianza=alta feature is untouched.
    for feature_id, original in original_by_id.items():
        if original.confianza == "alta":
            assert updated_by_id[feature_id] == original


def test_changelog_has_one_entry_per_change() -> None:
    plan = _plan()
    updated, changes = merge_osm(plan, _elements())
    assert changes, "fixture should drive at least one refinement"

    # One changelog entry per actually-changed feature, and they line up.
    changed = [
        u
        for u in updated
        if u != next(o for o in plan.features if o.id == u.id)
    ]
    assert len(changes) == len(changed)
    for change in changes:
        assert isinstance(change, GeometryChange)
        refined = _by_id(updated, change.feature_id)
        # confianza was raised and OSM credited.
        assert refined.confianza == change.new_confianza
        assert change.new_confianza != change.old_confianza
        assert "OpenStreetMap" in refined.fuente


def test_merge_is_idempotent_on_alta_only_input() -> None:
    # Running merge with no matching elements changes nothing and logs nothing.
    plan = _plan()
    updated, changes = merge_osm(plan, [])
    assert changes == []
    assert updated == plan.features


def test_build_overpass_query_is_well_formed() -> None:
    from skrg_plano.osm import SKRG_BBOX

    query = build_overpass_query(SKRG_BBOX)
    assert query.startswith("[out:json]")
    assert "out geom;" in query
    for aeroway in ("runway", "taxiway", "apron", "terminal", "hangar"):
        assert f'"aeroway"="{aeroway}"' in query


def test_fetch_overpass_raises_overpass_error_on_network_failure() -> None:
    def boom(_request: Any, timeout: float = 0.0) -> Any:  # noqa: ARG001
        raise urllib.error.URLError("simulated: no route to host")

    with pytest.raises(OverpassError) as excinfo:
        fetch_overpass(opener=boom)
    # Actionable message, not a bare traceback.
    assert "Overpass" in str(excinfo.value)


def test_fetch_overpass_raises_on_http_error() -> None:
    def http_boom(_request: Any, timeout: float = 0.0) -> Any:  # noqa: ARG001
        raise urllib.error.HTTPError(
            url="https://overpass-api.de/api/interpreter",
            code=429,
            msg="Too Many Requests",
            hdrs=None,  # type: ignore[arg-type]
            fp=None,
        )

    with pytest.raises(OverpassError, match="429"):
        fetch_overpass(opener=http_boom)


def test_refine_cli_returns_nonzero_without_traceback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Monkeypatch the opener urllib uses so the CLI refine path hits a simulated
    # network failure and exits non-zero cleanly (no exception escapes main()).
    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise urllib.error.URLError("simulated offline sandbox")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    rc = main(["refine-osm", "--geojson", str(GEOJSON)])
    assert rc == 1
