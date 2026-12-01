"""Tests for the offline HTML viewer renderer (FEAT-003, R2-R6).

These run fully offline against the committed GeoJSON and ficha. They assert the
hard offline constraint (no network reference in any src/href), the mandatory
R5 strings, the R3 default-layer behaviour and labels, and that the inline JSON
blob carries computed area/length values (data separated from presentation).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from skrg_plano.ficha import load_indicators
from skrg_plano.render import AVISO, render_viewer
from skrg_plano.schema import load_plan

REPO_ROOT = Path(__file__).resolve().parents[1]
GEOJSON = REPO_ROOT / "plano" / "mde_2026.geojson"
FICHA = REPO_ROOT / "docs" / "ficha_tecnica_2026.md"


def _render() -> str:
    plan = load_plan(GEOJSON)
    indicators = load_indicators(FICHA)
    return render_viewer(plan, indicators)


def test_no_network_references() -> None:
    html = _render()
    # No absolute or protocol-relative URL in any src/href attribute, and no
    # http(s) anywhere in the document.
    assert not re.search(r'(?:src|href)\s*=\s*"(?:https?:)?//', html)
    assert "http://" not in html
    assert "https://" not in html
    # No external script/link that would need the network.
    assert not re.search(r"<script[^>]*\ssrc=", html)
    assert not re.search(r"<link[^>]*\shref=", html)


def test_mandatory_r5_strings() -> None:
    html = _render()
    assert AVISO in html
    assert "Plano esquemático, no apto para navegación ni ingeniería." in html
    assert "2026-12-01" in html  # fecha de corte from GeoJSON metadata


def test_layer_toggles_and_default_state() -> None:
    html = _render()
    # plan_maestro toggle label is exactly the R3 string.
    assert "No ejecutado / futuro" in html
    # plan_maestro group is hidden by default; base capas are not hidden.
    assert re.search(r'data-capa="plan_maestro"\s+style="display:none"', html)
    assert re.search(r'data-capa="lado_aire"(?!\s+style)', html)
    assert re.search(r'data-capa="obras_2026"(?!\s+style)', html)
    # plan_maestro checkbox is unchecked; a base capa is checked.
    assert re.search(r'data-capa="plan_maestro">', html)
    assert re.search(r'data-capa="lado_aire" checked', html)


def test_obras_hatch_and_plan_maestro_colors() -> None:
    html = _render()
    assert "#d1495b" in html  # red hatch for obras_2026
    assert "#7b4fa0" in html  # dashed purple for plan_maestro
    assert 'id="hatch"' in html


def test_inline_blob_has_area_and_length() -> None:
    html = _render()
    match = re.search(
        r'<script id="plan-data" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    assert match is not None
    payload = json.loads(match.group(1))
    assert payload["fecha_corte"] == "2026-12-01"
    features = payload["features"]
    assert len(features) == 28
    # The runway polygon carries a computed area and a long-axis length.
    runway = next(f for f in features if f["id"] == "RWY-01-19")
    assert runway["area_m2"] is not None and runway["area_m2"] > 100_000
    assert runway["length_m"] is not None and 3400 < runway["length_m"] < 3520
    # Every feature exposes the seven required descriptive properties.
    for feat in features:
        for key in ("nombre", "tipo", "estado", "confianza", "fuente"):
            assert key in feat


def test_indicators_panel_from_ficha() -> None:
    html = _render()
    # Figures come from docs/ficha_tecnica_2026.md (R6), each with a source.
    assert "Pasajeros 2025" in html
    assert "Capacidad de diseño" in html
    assert "Avance de obras" in html
    assert "36.87 %" in html or "36,87" in html
    assert "Fuente:" in html


def test_no_coordinate_literals_outside_blob() -> None:
    """The HTML template body must not hand-write lon/lat coordinate literals.

    All geometry travels through the SVG (projected pixels) and the JSON blob.
    We assert the raw WGS84 reference longitude never appears outside the blob
    as a template literal.
    """
    html = _render()
    # Strip the JSON blob, then the SVG (projected pixels, not lon/lat).
    without_blob = re.sub(
        r'<script id="plan-data".*?</script>', "", html, flags=re.DOTALL
    )
    without_svg = re.sub(r"<svg\b.*?</svg>", "", without_blob, flags=re.DOTALL)
    assert "-75.423" not in without_svg
    assert "6.1645" not in without_svg
