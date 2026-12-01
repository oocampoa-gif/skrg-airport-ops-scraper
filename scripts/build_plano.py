"""Genera el plano esquemático georreferenciado del Aeropuerto JMC (SKRG/MDE), estado dic-2026.
Salidas: plano/mde_2026.geojson y plano/plano_mde_2026.svg
Uso: python scripts/build_plano.py .
Solo librería estándar. Sin red. Determinista.
"""
import json, math, sys
from pathlib import Path

OUT = Path(sys.argv[1])

LAT0 = 6.165
M_LAT = 110574.0
M_LON = 111320.0 * math.cos(math.radians(LAT0))  # ~110 677 m por grado

def dlon(m): return m / M_LON
def dlat(m): return m / M_LAT

# --- Referencias de alta confianza --------------------------------------
X_RWY = -75.42310            # eje pista 01/19 (SkyVector: W75°25.38'/25.39')
THR01 = 6.14933              # N6°08.96'
THR19 = 6.18033              # N6°10.82'
X_THR19 = -75.42317          # W75°25.39'

GPX_TRAZA = [  # (lat, lon, ele_m) — traza real del usuario, mapy.com, 652 m
    (6.169556, -75.429380, 2132.0),
    (6.169642, -75.429010, 2131.49),
    (6.169753, -75.428600, 2131.94),
    (6.169840, -75.428250, 2132.0),
    (6.169947, -75.427960, 2131.56),
    (6.170113, -75.427704, 2131.82),
    (6.170315, -75.427475, 2131.34),
    (6.170588, -75.427290, 2131.64),
    (6.170903, -75.427160, 2131.87),
    (6.171215, -75.427090, 2132.35),
    (6.171766, -75.427155, 2132.42),
    (6.172197, -75.427345, 2133.19),
    (6.172562, -75.427660, 2135.09),
    (6.172842, -75.428120, 2135.95),
    (6.173026, -75.428856, 2133.86),
]
gpx_pts = [(lon, lat) for lat, lon, _ in GPX_TRAZA]

def rect(x0, x1, y0, y1):
    return [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]

F = []
def add(fid, nombre, tipo, capa, estado, confianza, fuente, geom_type, coords, **extra):
    props = dict(id=fid, nombre=nombre, tipo=tipo, capa=capa, estado=estado,
                 confianza=confianza, fuente=fuente)
    props.update(extra)
    F.append({"type": "Feature", "properties": props,
              "geometry": {"type": geom_type, "coordinates": coords}})

SRC_AIP = "SkyVector/AIP Colombia (umbrales, rumbo, elevación)"
SRC_PM = "Plan Maestro SKRG – Resumen Ejecutivo (UT Rionegro, 2016)"
SRC_ANI = "ANI / Alcaldía de Medellín – obras de optimización 2026"
SRC_USR = "Traza GPX del usuario (mapy.com, 652 m) y medición Google Maps"

# --- Lado aire operativo 2026 -------------------------------------------
hw = dlon(22.5)
add("RWY-01-19", "Pista 01/19", "pista", "lado_aire", "operativo_2026", "alta", SRC_AIP,
    "Polygon", [[[X_RWY - hw, THR01], [X_RWY + hw, THR01], [X_THR19 + hw, THR19],
                 [X_THR19 - hw, THR19], [X_RWY - hw, THR01]]],
    longitud_m=3500, longitud_m_entre_umbrales_aprox=3440, ancho_m=45, superficie="asfalto",
    rumbo_verdadero_deg=359.6, elev_thr01_ft=6967, elev_thr19_ft=7025,
    nota="AIP/Plan Maestro declaran 3 500 m; SkyVector publica 3 440 m entre umbrales.")
add("RWY-AXIS", "Eje de pista", "eje_pista", "lado_aire", "operativo_2026", "alta", SRC_AIP,
    "LineString", [[X_RWY, THR01], [X_THR19, THR19]])
add("THR-01", "Umbral 01 (sur)", "umbral", "lado_aire", "operativo_2026", "alta", SRC_AIP,
    "Point", [X_RWY, THR01], ils="IMDE 110.90 MHz (GS 3.0°)")
add("THR-19", "Umbral 19 (norte)", "umbral", "lado_aire", "operativo_2026", "alta", SRC_AIP,
    "Point", [X_THR19, THR19])
add("STRIP", "Franja de pista (300 m, objetivo Fase 1)", "franja", "lado_aire", "operativo_2026",
    "media", SRC_PM, "Polygon",
    rect(X_RWY - dlon(150), X_RWY + dlon(150), THR01 - dlat(60), THR19 + dlat(60)))

X_TWY = X_RWY - dlon(180)
tw = dlon(11.5)
add("TWY-PAR", "Calle de rodaje paralela (oeste)", "rodaje", "lado_aire", "operativo_2026",
    "media", SRC_USR + "; imágenes de referencia", "Polygon",
    rect(X_TWY - tw, X_TWY + tw, THR01 + dlat(100), THR19 - dlat(40)),
    separacion_eje_pista_m_aprox=180, ancho_m=23)
for i, lat in enumerate([THR01 + dlat(100), 6.1600, 6.1700, 6.1760, THR19 - dlat(40)]):
    add(f"TWY-CX{i+1}", f"Conector pista–paralela {i+1} (designador por verificar)",
        "rodaje", "lado_aire", "operativo_2026", "baja", "Esquemático",
        "Polygon", rect(X_TWY, X_RWY, lat - dlat(11.5), lat + dlat(11.5)), designador=None)

# Terminal: la traza GPX es la fachada curva hacia plataforma; fondo desplazado 110 m al oeste
xw = min(x for x, _ in gpx_pts) - dlon(70)
term = [list(p) for p in gpx_pts] + [[xw, gpx_pts[-1][1]], [xw, gpx_pts[0][1]], list(gpx_pts[0])]
add("TERM-PAX", "Edificio terminal de pasajeros (muelles nacional e internacional)",
    "terminal", "lado_tierra", "operativo_2026", "media", SRC_USR + "; " + SRC_ANI,
    "Polygon", [term], area_muelle_nacional_m2=34244, area_muelle_internacional_m2=15650,
    capacidad_diseno_pax_ano=11000000, pax_2025=">13,6 M (ANI) / ~14,2 M (prensa)",
    nota="Fachada este = traza GPX del usuario; fachada oeste (lado tierra) esquemática.")
add("REF-GPX", "Traza del usuario (mapy.com, 652 m)", "referencia_usuario", "referencias",
    "referencia", "alta", SRC_USR, "LineString", [list(p) for p in gpx_pts])

X_APR_E = X_TWY - tw - dlon(47.5)
apron = ([[X_APR_E, 6.1660], [X_APR_E, 6.1765], [-75.4290, 6.1765]]
         + [list(p) for p in reversed(gpx_pts)] + [[-75.4295, 6.1660], [X_APR_E, 6.1660]])
add("APR-COM", "Plataforma comercial en contacto", "plataforma", "lado_aire", "operativo_2026",
    "media", SRC_PM + "; " + SRC_ANI, "Polygon", [apron],
    area_plataforma_internacional_m2=223270)
add("APR-CARGO", "Plataforma y terminal de carga (zona sur)", "carga", "lado_aire",
    "operativo_2026", "baja", SRC_PM, "Polygon", rect(-75.4290, X_APR_E, 6.1605, 6.1650))
add("APR-REM-S", "Plataforma remota sur (Plan Maestro F1/F2)", "plataforma", "lado_aire",
    "operativo_2026", "baja", SRC_PM, "Polygon", rect(-75.4275, X_APR_E, 6.1525, 6.1580),
    nota="Existencia y forma exactas por verificar con OSM/ortofoto.")
add("APR-GA-N", "Plataforma aviación general / FBO (extremo norte)", "plataforma", "lado_aire",
    "operativo_2026", "baja", SRC_PM, "Polygon", rect(-75.4275, X_APR_E, 6.1772, 6.1795))
add("LAND-PARK", "Accesos, vías internas y parqueaderos", "parqueadero", "lado_tierra",
    "operativo_2026", "baja", SRC_PM, "Polygon", rect(-75.4335, -75.4312, 6.1680, 6.1745))

# --- Obras de optimización 2026 (en ejecución) ---------------------------
obras = [
    ("OBR-SALA", "Nueva sala de espera 1er piso (2 150 m², 750 sillas, 6 puertas)", -75.4300, 6.1688),
    ("OBR-CHK", "Check-in: 56 → 80 módulos + 18 kioscos", -75.4310, 6.1712),
    ("OBR-SEG", "Filtros de seguridad: +2 nacionales (600 pax/h), +1 internacional (720 pax/h)", -75.4306, 6.1722),
    ("OBR-REM", "Sala remota nacional + reclamo de equipaje remoto (600 m²)", -75.4296, 6.1676),
    ("OBR-BAG", "Nuevo edificio de equipajes (+1 000 maletas/h)", -75.4312, 6.1700),
    ("OBR-MIG", "Migración: +7 módulos, 6 biométricos; centro de conexiones", -75.4300, 6.1732),
]
for fid, nombre, x, y in obras:
    add(fid, nombre, "obra", "obras_2026", "en_obra_2026", "baja", SRC_ANI, "Point", [x, y],
        nota="Ubicación exacta no publicada: punto indicativo dentro/junto al terminal.")
add("OBR-PLAT", "6 nuevas posiciones remotas de aeronaves (2026)", "obra", "obras_2026",
    "en_obra_2026", "baja", SRC_ANI, "Polygon", rect(-75.4282, X_APR_E, 6.1585, 6.1602),
    nota="Ubicación no publicada; zona indicativa al sur de la plataforma en contacto.")

# --- Planificado / no ejecutado (Plan Maestro) ---------------------------
add("PLN-RWY-EXT", "Extensión pista 19 a 4 000 m (Plan Maestro Fase 2 2022-2026)", "plan_maestro",
    "plan_maestro", "planificado_no_ejecutado", "media", SRC_PM, "Polygon",
    rect(X_THR19 - hw, X_THR19 + hw, THR19, THR19 + dlat(500)),
    nota="Prevista para 2026 en el PM 2016; no ejecutada a dic-2026.")
X_RWY2 = X_RWY + dlon(1035)
y_mid = (THR01 + THR19) / 2
add("PLN-RWY2", "Segunda pista paralela 3 500 m (máximo desarrollo, separación 1 035 m)", "plan_maestro",
    "plan_maestro", "futuro_sin_fecha", "baja", SRC_PM, "Polygon",
    rect(X_RWY2 - hw, X_RWY2 + hw, y_mid - dlat(1750), y_mid + dlat(1750)),
    nota="Polígono oriental; trazado ilustrativo. Sin decisión ni financiación a dic-2026.")

add("PLN-TERM2", "Nueva terminal de pasajeros (en gestión)", "plan_maestro", "plan_maestro",
    "futuro_sin_fecha", "baja", "Alcaldía de Medellín 2026; Plan Maestro SKRG 2016", "Point",
    [X_RWY2 - dlon(450), y_mid], area_m2=None, fecha=None,
    nota="Sin ubicación ni diseño oficiales; punto indicativo en el polígono oriental.")

# redondeo determinista a 6 decimales (~0,1 m)
def rnd(c):
    return [rnd(v) for v in c] if isinstance(c, list) else round(c, 6)
for f in F:
    f["geometry"]["coordinates"] = rnd(f["geometry"]["coordinates"])

fc = {"type": "FeatureCollection", "name": "SKRG_MDE_plano_2026",
      "metadata": {"aeropuerto": "Aeropuerto Internacional José María Córdova",
                   "oaci": "SKRG", "iata": "MDE", "municipio": "Rionegro, Antioquia, Colombia",
                   "fecha_corte": "2026-12-01", "crs": "EPSG:4326",
                   "uso": "Esquemático, no apto para navegación ni diseño de ingeniería.",
                   "precision": "alta ≤10 m | media ≈20–50 m | baja >50 m (indicativa)"},
      "features": F}
head = json.dumps({k: v for k, v in fc.items() if k != "features"}, ensure_ascii=False)[:-1]
body = ",\n".join(json.dumps(f, ensure_ascii=False) for f in F)
(OUT / "plano").mkdir(parents=True, exist_ok=True)
(OUT / "plano" / "mde_2026.geojson").write_text(head + ',\n"features": [\n' + body + "\n]}\n")

# --- SVG ----------------------------------------------------------------
BBOX = (-75.4365, 6.1450, -75.4080, 6.1880)  # minx, miny, maxx, maxy
SCALE = 0.30  # px por metro
W = (BBOX[2] - BBOX[0]) * M_LON * SCALE
H = (BBOX[3] - BBOX[1]) * M_LAT * SCALE
PAD_R = 330
def P(x, y): return ((x - BBOX[0]) * M_LON * SCALE, (BBOX[3] - y) * M_LAT * SCALE)

STY = {
 "franja": 'fill="#e7efe1" stroke="#b9cbb0" stroke-width="1"',
 "pista": 'fill="#3b3f45" stroke="#1f2226" stroke-width="1"',
 "rodaje": 'fill="#7a7f87" stroke="none"',
 "plataforma": 'fill="#c9ced6" stroke="#8d95a1" stroke-width="1"',
 "terminal": 'fill="#2f6fb3" stroke="#1d4a7a" stroke-width="1.5"',
 "carga": 'fill="#b9832f" fill-opacity=".85" stroke="#7d5718" stroke-width="1"',
 "parqueadero": 'fill="#ddd6c6" stroke="#a89f8a" stroke-width="1"',
 "obra": 'fill="url(#hatch)" stroke="#d1495b" stroke-width="2"',
}
out = []
Wt = W + PAD_R
out.append(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {Wt:.0f} {H:.0f}" width="{Wt:.0f}" height="{H:.0f}" font-family="Helvetica, Arial, sans-serif">')
out.append('<defs><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="6" height="6" fill="#fde2e4"/><line x1="0" y1="0" x2="0" y2="6" stroke="#d1495b" stroke-width="2"/></pattern></defs>')
out.append(f'<rect width="{Wt:.0f}" height="{H:.0f}" fill="#f6f4ee"/>')

def poly(coords):
    return " ".join(f"{a:.1f},{b:.1f}" for a, b in (P(x, y) for x, y in coords))

order = ["franja", "parqueadero", "plataforma", "carga", "rodaje", "pista", "terminal", "obra"]
for layer in ["plan_maestro"]:
    for f in F:
        if f["properties"]["capa"] == layer and f["geometry"]["type"] == "Polygon":
            out.append(f'<polygon points="{poly(f["geometry"]["coordinates"][0])}" fill="none" stroke="#7b4fa0" stroke-width="2" stroke-dasharray="8 5"/>')
for t in order:
    for f in F:
        p, g = f["properties"], f["geometry"]
        if p["tipo"] != t or p["capa"] == "plan_maestro":
            continue
        if g["type"] == "Polygon":
            out.append(f'<polygon points="{poly(g["coordinates"][0])}" {STY[t]}/>')
# eje y umbrales
a, b = P(X_RWY, THR01), P(X_THR19, THR19)
out.append(f'<line x1="{a[0]:.1f}" y1="{a[1]:.1f}" x2="{b[0]:.1f}" y2="{b[1]:.1f}" stroke="#fff" stroke-width="1" stroke-dasharray="10 8"/>')
for lbl, (x, y), dy in [("01", (X_RWY, THR01), 16), ("19", (X_THR19, THR19), -8)]:
    px, py = P(x, y)
    out.append(f'<text x="{px:.1f}" y="{py+dy:.1f}" font-size="13" font-weight="700" text-anchor="middle" fill="#1f2226">{lbl}</text>')
# nueva terminal (futuro): punto discontinuo
for f in F:
    if f["properties"]["id"] == "PLN-TERM2":
        px, py = P(*f["geometry"]["coordinates"])
        out.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="16" fill="none" stroke="#7b4fa0" stroke-width="2" stroke-dasharray="5 3"/>')
        out.append(f'<text x="{px:.1f}" y="{py+32:.1f}" font-size="10" text-anchor="middle" fill="#7b4fa0" font-weight="700">Nueva terminal (en gestión)</text>')
# traza GPX
out.append(f'<polyline points="{poly(gpx_pts)}" fill="none" stroke="#e4572e" stroke-width="2.5"/>')
# obras punto
for f in F:
    if f["properties"]["tipo"] == "obra" and f["geometry"]["type"] == "Point":
        px, py = P(*f["geometry"]["coordinates"])
        out.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4.5" fill="#d1495b" stroke="#fff" stroke-width="1.2"/>')

def label(x, y, txt, size=11, anchor="start", color="#222", weight="400"):
    px, py = P(x, y)
    out.append(f'<text x="{px:.1f}" y="{py:.1f}" font-size="{size}" text-anchor="{anchor}" fill="{color}" font-weight="{weight}">{txt}</text>')

label(X_RWY + dlon(40), 6.1650, "PISTA 01/19 · 3 500 × 45 m", 11, "start", "#1f2226", "700")
label(X_TWY - dlon(20), 6.1505, "Rodaje paralela", 9, "end", "#555")
label(-75.4345, 6.1748, "Terminal pasajeros", 11, "start", "#1d4a7a", "700")
label(-75.4345, 6.1678, "Parqueaderos", 9, "start", "#7a705c")
label(-75.4295, 6.1600, "Carga", 10, "end", "#7d5718", "700")
label(-75.4280, 6.1540, "Plataforma remota sur", 9, "end", "#555")
label(-75.4280, 6.1785, "Av. general / FBO", 9, "end", "#555")
label(X_RWY + dlon(45), THR19 + dlat(260), "Ext. 4 000 m (PM, no ejecutada)", 9, "start", "#7b4fa0")
label(-75.4285, 6.1592, "+6 posiciones remotas 2026", 9, "end", "#d1495b", "700")
label(X_RWY2, y_mid + dlat(1820), "2ª pista (futuro, ilustrativa)", 10, "middle", "#7b4fa0", "700")
# norte y escala
nx, ny = W - 40, 40
out.append(f'<g transform="translate({nx:.0f},{ny:.0f})"><polygon points="0,-22 8,6 0,0 -8,6" fill="#222"/><text y="22" font-size="13" text-anchor="middle" font-weight="700">N</text></g>')
sx, sy = 20, round(H - 24)
for i in range(4):
    out.append(f'<rect x="{sx + i*150:.0f}" y="{sy}" width="150" height="7" fill="{"#222" if i % 2 == 0 else "#fff"}" stroke="#222"/>')
for i, t in enumerate(["0", "500", "1000", "1500", "2000 m"]):
    out.append(f'<text x="{sx + i*150:.0f}" y="{sy-4}" font-size="10" text-anchor="middle">{t}</text>')
# panel lateral
x0 = W + 18
out.append(f'<rect x="{W:.0f}" y="0" width="{PAD_R}" height="{H:.0f}" fill="#ffffff"/>')
out.append(f'<line x1="{W:.0f}" y1="0" x2="{W:.0f}" y2="{H:.0f}" stroke="#ccc"/>')
y = 34
def side(t, size=12, weight="400", color="#222", dy=18):
    global y
    out.append(f'<text x="{x0:.0f}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}">{t}</text>')
    y += dy
side("Aeropuerto Internacional", 15, "700", dy=19)
side("José María Córdova", 15, "700", dy=19)
side("SKRG / MDE · Rionegro, Antioquia", 11, color="#555", dy=16)
side("Plano esquemático · estado dic-2026", 11, color="#555", dy=28)
legend = [
    ('fill="#3b3f45"', "Pista operativa"),
    ('fill="#7a7f87"', "Calles de rodaje"),
    ('fill="#c9ced6" stroke="#8d95a1"', "Plataformas"),
    ('fill="#2f6fb3"', "Terminal de pasajeros"),
    ('fill="#b9832f"', "Carga"),
    ('fill="#ddd6c6" stroke="#a89f8a"', "Lado tierra / parqueaderos"),
    ('fill="#e7efe1" stroke="#b9cbb0"', "Franja de pista 300 m"),
    ('fill="url(#hatch)" stroke="#d1495b"', "Obras optimización 2026 (en curso)"),
    ('fill="none" stroke="#7b4fa0" stroke-dasharray="5 3" stroke-width="2"', "Plan Maestro: no ejecutado / futuro"),
]
for st, t in legend:
    out.append(f'<rect x="{x0:.0f}" y="{y-11}" width="22" height="13" {st}/>')
    out.append(f'<text x="{x0+30:.0f}" y="{y}" font-size="11">{t}</text>')
    y += 21
out.append(f'<line x1="{x0:.0f}" y1="{y-4}" x2="{x0+22:.0f}" y2="{y-4}" stroke="#e4572e" stroke-width="3"/>')
out.append(f'<text x="{x0+30:.0f}" y="{y}" font-size="11">Traza GPX del usuario (652 m)</text>'); y += 21
out.append(f'<circle cx="{x0+11:.0f}" cy="{y-4}" r="4.5" fill="#d1495b"/>')
out.append(f'<text x="{x0+30:.0f}" y="{y}" font-size="11">Obra 2026 (ubicación indicativa)</text>'); y += 34
side("Datos 2026", 13, "700", dy=19)
for t in ["Pista 01/19: 3 500 × 45 m, asfalto",
          "Elevación: ~2 142 m (7 025 ft)",
          "Pasajeros 2025: &gt;13,6–14,2 M",
          "Capacidad diseño: 11 M pax/año",
          "Optimización 2026: → 17–17,5 M pax/año",
          "Inversión: $164 000 M COP · 12 meses",
          "Avance: 36,87 % (ANI, oct-2026)",
          "Check-in 56 → 80 · +6 puertas",
          "+6 posiciones remotas · +1 000 maletas/h"]:
    side("• " + t, 11, dy=17)
y += 14
side("Precisión", 13, "700", dy=19)
for t in ["Alta: umbrales, eje, traza GPX",
          "Media: terminal, rodaje, plataforma",
          "Baja: carga, remotas, obras (indicativo)",
          "Plano esquemático, no apto para",
          "navegación ni ingeniería."]:
    side(t, 10.5, color="#555", dy=16)
y += 14
side("Fuentes: AIP/SkyVector, Plan Maestro", 9.5, color="#777", dy=14)
side("SKRG (UT Rionegro 2016), ANI, Alcaldía", 9.5, color="#777", dy=14)
side("de Medellín (2026), traza mapy.com.", 9.5, color="#777", dy=14)
out.append("</svg>")
(OUT / "plano" / "plano_mde_2026.svg").write_text("\n".join(out))
print(len(F), "features;", f"SVG {Wt:.0f}x{H:.0f}")
