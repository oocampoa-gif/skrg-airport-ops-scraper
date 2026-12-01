"""R2-R6 presentation layer: a self-contained offline HTML viewer.

:func:`render_viewer` turns a validated :class:`~skrg_plano.model.Plan` plus the
ficha :class:`~skrg_plano.ficha.Indicators` into a single static HTML string
with inline SVG, inline CSS and inline vanilla JavaScript. The file opens with
no network: there is no ``http://``/``https://``/``//`` reference in any
``src``/``href``, no CDN ``<script>``/``<link>`` and no map tiles.

The map geometry is projected with the *same* equirectangular projection as
:mod:`skrg_plano.geometry` (reference latitude 6.1645): ``x`` grows east in
meters, ``y`` grows north in meters, and the SVG bounding box is computed from
the data, never hand-written. The HTML template itself carries no coordinate
literal; feature geometry and the per-feature computed area/length travel in an
inline JSON blob consumed by the client script, keeping data separate from
presentation.
"""

from __future__ import annotations

import html
import json
from dataclasses import dataclass
from math import cos, radians

from .ficha import Indicators
from .geometry import (
    EARTH_RADIUS_M,
    REFERENCE_LAT,
    feature_area_m2,
    feature_length_m,
)
from .model import Plan, PlanFeature

__all__ = ["render_viewer", "AVISO", "LAYER_ORDER", "LAYER_LABELS"]

AVISO = "Plano esquemático, no apto para navegación ni ingeniería."
"""Mandatory R5 notice, rendered verbatim in the viewer."""

# Pixels per projected meter. The equirectangular projection is linear in
# meters, so a single constant converts the whole map and the scale bar stays
# honest (no pixels-per-meter guesswork).
_PX_PER_M = 0.30
# Inner margin (px) around the data bounding box inside the SVG.
_MARGIN_PX = 40.0

# Draw order so the viewer stays visually coherent with plano_mde_2026.svg:
# background surfaces first, hard surfaces and terminal on top, obras last, and
# plan_maestro as a dashed overlay above everything.
_TIPO_ORDER: tuple[str, ...] = (
    "franja",
    "parqueadero",
    "plataforma",
    "carga",
    "rodaje",
    "pista",
    "terminal",
    "obra",
)

# Capas listed in the toggle control, in display order. plan_maestro and
# referencias are overlays rendered after the ordered base tipos.
LAYER_ORDER: tuple[str, ...] = (
    "lado_aire",
    "lado_tierra",
    "obras_2026",
    "referencias",
    "plan_maestro",
)

# Spanish (Colombia) toggle labels. plan_maestro reads exactly the R3 string.
LAYER_LABELS: dict[str, str] = {
    "lado_aire": "Lado aire",
    "lado_tierra": "Lado tierra",
    "obras_2026": "Obras optimización 2026",
    "referencias": "Referencias (traza GPX)",
    "plan_maestro": "No ejecutado / futuro",
}

# Capas ON by default (R2/R3). plan_maestro is OFF.
_DEFAULT_ON: frozenset[str] = frozenset({"lado_aire", "lado_tierra", "obras_2026"})

# Fill/stroke per tipo, taken verbatim from scripts/build_plano.py STY and the
# task style map. obra is drawn with the red hatch pattern; plan_maestro gets a
# dashed purple outline handled separately.
_STYLE_BY_TIPO: dict[str, dict[str, str]] = {
    "franja": {"fill": "#e7efe1", "stroke": "#b9cbb0", "stroke-width": "1"},
    "pista": {"fill": "#3b3f45", "stroke": "#1f2226", "stroke-width": "1"},
    "rodaje": {"fill": "#7a7f87", "stroke": "none", "stroke-width": "0"},
    "plataforma": {"fill": "#c9ced6", "stroke": "#8d95a1", "stroke-width": "1"},
    "terminal": {"fill": "#2f6fb3", "stroke": "#1d4a7a", "stroke-width": "1.5"},
    "carga": {"fill": "#b9832f", "stroke": "#7d5718", "stroke-width": "1"},
    "parqueadero": {"fill": "#ddd6c6", "stroke": "#a89f8a", "stroke-width": "1"},
    "obra": {"fill": "url(#hatch)", "stroke": "#d1495b", "stroke-width": "2"},
}
_DEFAULT_STYLE = {"fill": "#c9ced6", "stroke": "#8d95a1", "stroke-width": "1"}

_OBRA_COLOR = "#d1495b"
_PLAN_MAESTRO_COLOR = "#7b4fa0"
_GPX_COLOR = "#e4572e"

# Legend rows (swatch descriptor, text). Reuses the legend text of build_plano.
_LEGEND: tuple[tuple[str, str], ...] = (
    ("pista", "Pista operativa"),
    ("rodaje", "Calles de rodaje"),
    ("plataforma", "Plataformas"),
    ("terminal", "Terminal de pasajeros"),
    ("carga", "Carga"),
    ("parqueadero", "Lado tierra / parqueaderos"),
    ("franja", "Franja de pista 300 m"),
    ("obra", "Obras optimización 2026 (en curso)"),
    ("plan_maestro", "Plan Maestro: no ejecutado / futuro"),
    ("gpx", "Traza GPX del usuario (652 m)"),
)


@dataclass(frozen=True)
class _Projection:
    """Linear lon/lat -> SVG pixel transform derived from the data bbox."""

    min_x_m: float
    max_y_m: float
    width_px: float
    height_px: float

    def to_px(self, lon: float, lat: float) -> tuple[float, float]:
        x_m, y_m = _project_xy(lon, lat)
        px = (x_m - self.min_x_m) * _PX_PER_M + _MARGIN_PX
        py = (self.max_y_m - y_m) * _PX_PER_M + _MARGIN_PX
        return px, py


def _project_xy(lon: float, lat: float) -> tuple[float, float]:
    """Equirectangular projection to local meters at :data:`REFERENCE_LAT`.

    Identical to :func:`skrg_plano.geometry._project_xy` so areas, lengths and
    the drawn map all share one coordinate system.
    """
    x = radians(lon) * EARTH_RADIUS_M * cos(radians(REFERENCE_LAT))
    y = radians(lat) * EARTH_RADIUS_M
    return x, y


def _iter_positions(feature: PlanFeature) -> list[list[float]]:
    """Flatten a feature's geometry into a list of ``[lon, lat]`` positions."""
    geom = feature.geometry
    if geom.type == "Point":
        return [list(geom.coordinates)]
    if geom.type == "LineString":
        return [list(p) for p in geom.coordinates]
    # Polygon: use the exterior ring.
    return [list(p) for p in geom.coordinates[0]]


def _build_projection(plan: Plan) -> _Projection:
    """Compute the SVG projection from the data bounding box (never hard-coded)."""
    xs: list[float] = []
    ys: list[float] = []
    for feature in plan.features:
        for lon, lat in _iter_positions(feature):
            x_m, y_m = _project_xy(lon, lat)
            xs.append(x_m)
            ys.append(y_m)
    if not xs:
        raise ValueError("render: plan has no geometry to project")
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    width_px = (max_x - min_x) * _PX_PER_M + 2 * _MARGIN_PX
    height_px = (max_y - min_y) * _PX_PER_M + 2 * _MARGIN_PX
    return _Projection(
        min_x_m=min_x, max_y_m=max_y, width_px=width_px, height_px=height_px
    )


def _fmt(value: float, decimals: int = 1) -> str:
    """Round a float to *decimals* and drop a trailing ``.0`` for whole numbers."""
    rounded = round(value, decimals)
    if rounded == int(rounded):
        return str(int(rounded))
    return f"{rounded:.{decimals}f}"


# --------------------------------------------------------------------------- #
# SVG geometry
# --------------------------------------------------------------------------- #
def _svg_for_feature(feature: PlanFeature, proj: _Projection) -> str:
    """Return the SVG element for *feature*, tagged with its id for the JS."""
    geom = feature.geometry
    tipo = feature.tipo
    fid = html.escape(feature.id, quote=True)
    common = f'class="feat" data-id="{fid}" tabindex="0"'

    if feature.capa == "plan_maestro":
        return _svg_plan_maestro(feature, proj, common)

    if geom.type == "Point":
        px, py = proj.to_px(geom.coordinates[0], geom.coordinates[1])
        color = _OBRA_COLOR if tipo == "obra" else "#2f6fb3"
        return (
            f'<circle {common} cx="{px:.1f}" cy="{py:.1f}" r="5" '
            f'fill="{color}" stroke="#ffffff" stroke-width="1.2"/>'
        )

    if geom.type == "LineString":
        pts = _points(geom.coordinates, proj)
        stroke = _GPX_COLOR if feature.capa == "referencias" else "#ffffff"
        width = "2.5" if feature.capa == "referencias" else "1.5"
        dash = "" if feature.capa == "referencias" else ' stroke-dasharray="10 8"'
        return (
            f'<polyline {common} points="{pts}" fill="none" '
            f'stroke="{stroke}" stroke-width="{width}"{dash}/>'
        )

    # Polygon
    style = _STYLE_BY_TIPO.get(tipo, _DEFAULT_STYLE)
    pts = _points(geom.coordinates[0], proj)
    return (
        f'<polygon {common} points="{pts}" fill="{style["fill"]}" '
        f'stroke="{style["stroke"]}" stroke-width="{style["stroke-width"]}"/>'
    )


def _svg_plan_maestro(feature: PlanFeature, proj: _Projection, common: str) -> str:
    """plan_maestro overlay: dashed purple outline (R3)."""
    geom = feature.geometry
    if geom.type == "Point":
        px, py = proj.to_px(geom.coordinates[0], geom.coordinates[1])
        return (
            f'<circle {common} cx="{px:.1f}" cy="{py:.1f}" r="14" fill="none" '
            f'stroke="{_PLAN_MAESTRO_COLOR}" stroke-width="2" '
            f'stroke-dasharray="5 3"/>'
        )
    ring = geom.coordinates if geom.type == "LineString" else geom.coordinates[0]
    pts = _points(ring, proj)
    tag = "polyline" if geom.type == "LineString" else "polygon"
    return (
        f'<{tag} {common} points="{pts}" fill="none" '
        f'stroke="{_PLAN_MAESTRO_COLOR}" stroke-width="2" stroke-dasharray="8 5"/>'
    )


def _points(coords: list[list[float]], proj: _Projection) -> str:
    return " ".join(
        f"{px:.1f},{py:.1f}"
        for px, py in (proj.to_px(lon, lat) for lon, lat in coords)
    )


def _svg_groups(plan: Plan, proj: _Projection) -> str:
    """Emit one ``<g>`` per capa in draw order, base tipos then overlays."""
    by_capa: dict[str, list[str]] = {capa: [] for capa in LAYER_ORDER}

    base_capas = ("lado_aire", "lado_tierra", "obras_2026")
    for tipo in _TIPO_ORDER:
        for feature in plan.features:
            if feature.capa in base_capas and feature.tipo == tipo:
                by_capa[feature.capa].append(_svg_for_feature(feature, proj))

    for feature in plan.features:
        if feature.capa == "referencias":
            by_capa["referencias"].append(_svg_for_feature(feature, proj))
    for feature in plan.features:
        if feature.capa == "plan_maestro":
            by_capa["plan_maestro"].append(_svg_for_feature(feature, proj))

    parts: list[str] = []
    for capa in LAYER_ORDER:
        display = "" if capa in _DEFAULT_ON else ' style="display:none"'
        body = "\n".join(by_capa[capa])
        parts.append(f'<g data-capa="{capa}"{display}>\n{body}\n</g>')
    return "\n".join(parts)


def _scale_bar_svg(proj: _Projection) -> str:
    """Graphic scale bar in meters derived from the projection."""
    seg_m = 500.0
    seg_px = seg_m * _PX_PER_M
    y = proj.height_px - 28.0
    x0 = 20.0
    segs: list[str] = []
    for i in range(4):
        color = "#222222" if i % 2 == 0 else "#ffffff"
        segs.append(
            f'<rect x="{x0 + i * seg_px:.1f}" y="{y:.1f}" '
            f'width="{seg_px:.1f}" height="7" fill="{color}" stroke="#222222"/>'
        )
    for i, label in enumerate(["0", "500", "1000", "1500", "2000 m"]):
        segs.append(
            f'<text x="{x0 + i * seg_px:.1f}" y="{y - 4:.1f}" font-size="10" '
            f'text-anchor="middle" fill="#222222">{label}</text>'
        )
    return "\n".join(segs)


def _north_arrow_svg(proj: _Projection) -> str:
    nx = proj.width_px - 40.0
    ny = 46.0
    return (
        f'<g transform="translate({nx:.0f},{ny:.0f})">'
        '<polygon points="0,-22 8,6 0,0 -8,6" fill="#222222"/>'
        '<text y="22" font-size="13" text-anchor="middle" '
        'font-weight="700" fill="#222222">N</text></g>'
    )


def _svg(plan: Plan, proj: _Projection) -> str:
    w = proj.width_px
    h = proj.height_px
    # No xmlns: inline SVG in HTML5 is placed in the SVG namespace by the HTML
    # parser automatically, and omitting it keeps the file free of any http://
    # reference so it stays provably offline.
    return (
        f'<svg id="mapa" '
        f'viewBox="0 0 {w:.0f} {h:.0f}" '
        'font-family="Helvetica, Arial, sans-serif" '
        'role="img" aria-label="Plano esquemático SKRG/MDE 2026">\n'
        '<defs><pattern id="hatch" width="6" height="6" '
        'patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
        '<rect width="6" height="6" fill="#fde2e4"/>'
        f'<line x1="0" y1="0" x2="0" y2="6" stroke="{_OBRA_COLOR}" '
        'stroke-width="2"/></pattern></defs>\n'
        f'<rect width="{w:.0f}" height="{h:.0f}" fill="#f6f4ee"/>\n'
        f"{_svg_groups(plan, proj)}\n"
        f"{_scale_bar_svg(proj)}\n"
        f"{_north_arrow_svg(proj)}\n"
        "</svg>"
    )


# --------------------------------------------------------------------------- #
# Data blob (R4) - geometry and computed metrics separated from the template
# --------------------------------------------------------------------------- #
def _feature_blob(feature: PlanFeature) -> dict[str, object]:
    area = feature_area_m2(feature)
    length = feature_length_m(feature)
    numeric = {
        key: value
        for key, value in feature.props.items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    }
    return {
        "id": feature.id,
        "nombre": feature.nombre,
        "tipo": feature.tipo,
        "capa": feature.capa,
        "estado": feature.estado,
        "confianza": feature.confianza,
        "fuente": feature.fuente,
        "props": numeric,
        "area_m2": None if area is None else round(area, 1),
        "length_m": None if length is None else round(length, 1),
    }


def _data_blob(plan: Plan) -> str:
    payload = {
        "fecha_corte": plan.metadata.fecha_corte,
        "features": [_feature_blob(f) for f in plan.features],
    }
    # Escape "</" so the JSON can never close the <script> element early.
    return json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")


# --------------------------------------------------------------------------- #
# Indicators panel (R6)
# --------------------------------------------------------------------------- #
def _indicator_rows(ind: Indicators, fuente_pax: str, fuente_ani: str) -> str:
    rows: list[tuple[str, str, str]] = []

    if ind.pax_2025_texto:
        rows.append(("Pasajeros 2025", ind.pax_2025_texto, fuente_pax))
    if ind.capacidad_diseno_millones is not None:
        rows.append(
            (
                "Capacidad de diseño",
                f"{_fmt(ind.capacidad_diseno_millones, 1)} M pax/año",
                fuente_pax,
            )
        )
    if (
        ind.meta_optimizacion_min_millones is not None
        and ind.meta_optimizacion_max_millones is not None
    ):
        rows.append(
            (
                "Meta optimización 2026",
                f"{_fmt(ind.meta_optimizacion_min_millones, 1)}–"
                f"{_fmt(ind.meta_optimizacion_max_millones, 1)} M pax/año",
                fuente_ani,
            )
        )
    if ind.avance_obras_pct is not None:
        fecha = f" ({ind.avance_obras_fecha})" if ind.avance_obras_fecha else ""
        rows.append(
            (
                "Avance de obras",
                f"{_fmt(ind.avance_obras_pct, 2)} %{fecha}",
                fuente_ani,
            )
        )

    inv = ind.inventario
    if inv.pista_longitud_m is not None and inv.pista_ancho_m is not None:
        rows.append(
            (
                "Pista 01/19",
                f"{_fmt(inv.pista_longitud_m, 0)} × {_fmt(inv.pista_ancho_m, 0)} m",
                fuente_pax,
            )
        )
    if inv.muelle_nacional_m2 is not None:
        rows.append(
            ("Muelle nacional", f"{_fmt(inv.muelle_nacional_m2, 0)} m²", fuente_ani)
        )
    if inv.muelle_internacional_m2 is not None:
        rows.append(
            (
                "Muelle internacional",
                f"{_fmt(inv.muelle_internacional_m2, 0)} m²",
                fuente_ani,
            )
        )
    if inv.plataforma_internacional_m2 is not None:
        rows.append(
            (
                "Plataforma internacional",
                f"{_fmt(inv.plataforma_internacional_m2, 0)} m²",
                fuente_ani,
            )
        )

    out: list[str] = []
    for etiqueta, valor, fuente in rows:
        out.append(
            '<div class="ind">'
            f'<div class="ind-k">{html.escape(etiqueta)}</div>'
            f'<div class="ind-v">{html.escape(valor)}</div>'
            f'<div class="ind-src">Fuente: {html.escape(fuente)}</div>'
            "</div>"
        )
    return "\n".join(out)


# --------------------------------------------------------------------------- #
# Chrome (R3, R5)
# --------------------------------------------------------------------------- #
def _legend_swatch(kind: str) -> str:
    if kind == "gpx":
        return f'<span class="sw" style="background:{_GPX_COLOR}"></span>'
    if kind == "plan_maestro":
        return (
            '<span class="sw" style="background:transparent;'
            f'border:2px dashed {_PLAN_MAESTRO_COLOR}"></span>'
        )
    if kind == "obra":
        return (
            '<span class="sw" style="background:#fde2e4;'
            f'border:1px solid {_OBRA_COLOR}"></span>'
        )
    style = _STYLE_BY_TIPO.get(kind, _DEFAULT_STYLE)
    border = (
        f'border:1px solid {style["stroke"]}'
        if style["stroke"] != "none"
        else "border:1px solid #999"
    )
    return f'<span class="sw" style="background:{style["fill"]};{border}"></span>'


def _legend_html() -> str:
    rows = [
        f'<li>{_legend_swatch(kind)}<span>{html.escape(text)}</span></li>'
        for kind, text in _LEGEND
    ]
    return "\n".join(rows)


def _layer_toggles_html() -> str:
    out: list[str] = []
    for capa in LAYER_ORDER:
        checked = " checked" if capa in _DEFAULT_ON else ""
        label = html.escape(LAYER_LABELS[capa])
        out.append(
            '<label class="capa-toggle">'
            f'<input type="checkbox" data-capa="{capa}"{checked}> {label}'
            "</label>"
        )
    return "\n".join(out)


# --------------------------------------------------------------------------- #
# Client script (R3, R4) - inline, no external files
# --------------------------------------------------------------------------- #
_CLIENT_JS = """
const DATA = JSON.parse(document.getElementById("plan-data").textContent);
const byId = {};
DATA.features.forEach(f => { byId[f.id] = f; });

const ESTADO = {
  operativo_2026: "Operativo 2026",
  en_obra_2026: "En obra 2026",
  planificado_no_ejecutado: "Planificado, no ejecutado",
  futuro_sin_fecha: "Futuro, sin fecha",
  referencia: "Referencia",
};

function fmt(n) {
  return new Intl.NumberFormat("es-CO", { maximumFractionDigits: 1 }).format(n);
}

function renderDetail(f) {
  const panel = document.getElementById("detalle-cuerpo");
  if (!f) { panel.innerHTML = '<p class="hint">Seleccione un elemento del plano.</p>'; return; }
  const rows = [];
  rows.push(["Nombre", f.nombre]);
  rows.push(["Tipo", f.tipo]);
  rows.push(["Estado", ESTADO[f.estado] || f.estado]);
  rows.push(["Confianza", f.confianza]);
  rows.push(["Fuente", f.fuente]);
  if (f.area_m2 != null) rows.push(["Área", fmt(f.area_m2) + " m²"]);
  if (f.length_m != null) rows.push(["Longitud", fmt(f.length_m) + " m"]);
  Object.keys(f.props).forEach(k => rows.push([k, fmt(f.props[k])]));
  panel.innerHTML = rows.map(
    ([k, v]) => '<div class="d-row"><span class="d-k"></span><span class="d-v"></span></div>'
  ).join("");
  const nodes = panel.querySelectorAll(".d-row");
  rows.forEach(([k, v], i) => {
    nodes[i].querySelector(".d-k").textContent = k;
    nodes[i].querySelector(".d-v").textContent = v;
  });
}

let selected = null;
function select(id) {
  if (selected) selected.classList.remove("sel");
  const el = document.querySelector('.feat[data-id="' + CSS.escape(id) + '"]');
  if (el) { el.classList.add("sel"); selected = el; }
  renderDetail(byId[id] || null);
}

document.querySelectorAll(".feat").forEach(el => {
  const id = el.getAttribute("data-id");
  el.addEventListener("click", () => select(id));
  el.addEventListener("keydown", e => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(id); }
  });
});

document.querySelectorAll('.capa-toggle input').forEach(cb => {
  cb.addEventListener("change", () => {
    const g = document.querySelector('g[data-capa="' + cb.dataset.capa + '"]');
    if (g) g.style.display = cb.checked ? "" : "none";
  });
});

renderDetail(null);
"""


# --------------------------------------------------------------------------- #
# CSS (R5) - inline
# --------------------------------------------------------------------------- #
_CSS = """
:root { --bg:#f6f4ee; --panel:#ffffff; --ink:#1f2226; --muted:#555; --line:#ccc; }
* { box-sizing: border-box; }
body { margin:0; font-family: Helvetica, Arial, sans-serif; color:var(--ink);
  background:var(--bg); }
header { padding:10px 16px; border-bottom:1px solid var(--line); background:#fff; }
header h1 { margin:0; font-size:18px; }
header .sub { color:var(--muted); font-size:13px; margin-top:2px; }
.layout { display:flex; align-items:stretch; min-height:calc(100vh - 56px); }
.mapwrap { flex:1 1 auto; overflow:auto; padding:12px; }
#mapa { width:100%; height:auto; background:var(--bg);
  border:1px solid var(--line); }
.feat { cursor:pointer; }
.feat:hover { opacity:0.85; }
.feat.sel { stroke:#111 !important; stroke-width:3 !important; }
aside { flex:0 0 320px; border-left:1px solid var(--line); background:var(--panel);
  padding:14px; overflow:auto; }
aside h2 { font-size:14px; margin:18px 0 8px; border-bottom:1px solid var(--line);
  padding-bottom:4px; }
aside h2:first-child { margin-top:0; }
.capa-toggle { display:block; font-size:13px; margin:4px 0; }
ul.legend { list-style:none; margin:0; padding:0; }
ul.legend li { display:flex; align-items:center; gap:8px; font-size:12px; margin:4px 0; }
.sw { display:inline-block; width:20px; height:12px; flex:0 0 auto; }
#detalle-cuerpo .d-row { display:flex; font-size:12px; margin:3px 0; gap:6px; }
#detalle-cuerpo .d-k { flex:0 0 42%; color:var(--muted); }
#detalle-cuerpo .d-v { flex:1 1 auto; word-break:break-word; }
.hint { color:var(--muted); font-size:12px; }
.ind { margin:6px 0; }
.ind-k { font-size:12px; color:var(--muted); }
.ind-v { font-size:14px; font-weight:700; }
.ind-src { font-size:10px; color:#888; }
.aviso { margin-top:16px; padding:8px; background:#fde2e4; border:1px solid #d1495b;
  font-size:12px; font-weight:700; color:#7a1f2b; }
.meta { font-size:11px; color:var(--muted); margin-top:10px; }
"""


def render_viewer(plan: Plan, indicators: Indicators) -> str:
    """Render the full self-contained HTML viewer string.

    The result contains inline SVG, inline CSS and inline vanilla JS only; it
    has no external network reference and opens offline.
    """
    proj = _build_projection(plan)
    fecha = plan.metadata.fecha_corte or "sin fecha"
    meta = plan.metadata.raw or {}
    aero = str(meta.get("aeropuerto", "Aeropuerto"))
    oaci = str(meta.get("oaci", ""))
    iata = str(meta.get("iata", ""))

    fuente_pax = "docs/ficha_tecnica_2026.md (AIP / ANI / prensa 2026)"
    fuente_ani = "docs/ficha_tecnica_2026.md (ANI, obras 2026)"

    svg = _svg(plan, proj)
    blob = _data_blob(plan)
    legend = _legend_html()
    toggles = _layer_toggles_html()
    indicadores = _indicator_rows(indicators, fuente_pax, fuente_ani)

    return f"""<!DOCTYPE html>
<html lang="es-CO">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Visor plano SKRG / MDE 2026</title>
<style>{_CSS}</style>
</head>
<body>
<header>
<h1>{html.escape(aero)}</h1>
<div class="sub">{html.escape(oaci)} / {html.escape(iata)} · Rionegro, Antioquia · \
Fecha de corte: {html.escape(fecha)}</div>
</header>
<div class="layout">
<div class="mapwrap">
{svg}
</div>
<aside>
<h2>Capas</h2>
{toggles}

<h2>Detalle</h2>
<div id="detalle-cuerpo"><p class="hint">Seleccione un elemento del plano.</p></div>

<h2>Indicadores 2026</h2>
{indicadores}

<h2>Leyenda</h2>
<ul class="legend">
{legend}
</ul>

<div class="meta">Fecha de corte: {html.escape(fecha)} · CRS WGS84 (EPSG:4326)</div>
<div class="aviso">{html.escape(AVISO)}</div>
</aside>
</div>
<script id="plan-data" type="application/json">{blob}</script>
<script>{_CLIENT_JS}</script>
</body>
</html>
"""
