# SKRG Airport Ops Scraper

This repository hosts **two independent, coexisting subprojects** for the Jose Maria Cordova airport (SKRG / MDE):

1. **`skrg_ops`** - the operational-data layer described below: it collects ADS-B positions, derives timing metrics, collects delays and computes runway geometry for a runway-operations simulation.
2. **`skrg_plano`** - an **offline viewer of the 2026 airport plan**: it loads and validates `plano/mde_2026.geojson`, computes areas and lengths, reads `docs/ficha_tecnica_2026.md` and renders a single self-contained HTML viewer. See [Visor del plano 2026](#visor-del-plano-2026).

Both run on the Python standard library alone and share no code. The sections up to "Offline plan viewer" document `skrg_ops`; the Spanish section at the end documents `skrg_plano`.

## skrg_ops: operational-data layer

Collect operational data for **Jose Maria Cordova International Airport (SKRG, Rionegro / Medellin)** and derive the indicators that feed a runway-operations simulation.

The simulation studies landings and takeoffs on the runway with a scope of 1 to 2 runways and arriving aircraft. This project is the data layer: it gathers ADS-B positions, derives timing metrics, collects delays, and computes runway geometry, then stores everything in SQLite and CSV so the simulation can consume it.

## Indicators produced

The simulation needs these indicators, and this package feeds all of them:

- **Retrasos (delays):** from a decoupled delay source (FlightAware, OpenSky-derived, or a sample fixture).
- **Utilizacion de pista (runway utilization):** occupied fraction and operations per hour, computed per `num_runways` scenario so you can compare 1 vs 2 runways.
- **Tiempos de espera (wait times):** seconds an operation waited beyond the minimum separation before its runway event.
- **Tiempos de rodaje (taxi-out times):** seconds from first movement at the stand to the START of the takeoff roll at the runway threshold ("desde que la aeronave empieza a moverse en el stand/puerta hasta el inicio de la carrera de despegue en cabecera"), derived from ADS-B. The roll start is detected as the first on-ground sample whose groundspeed crosses a roll-start threshold (about 30 m/s), so the measured value excludes the takeoff roll itself.
- **Separacion temporal y geometrica (temporal and geometric separation):** seconds between consecutive operations (temporal, from ADS-B) and the great-circle distance in meters between the runway-event positions of consecutive operations (geometric, from ADS-B), plus the runway/gate distances derived from pasted Google Maps coordinates. Both temporal and geometric separations are stored in the `separations` table (distinguished by a `kind` column) and flagged against `min_temporal_seconds` / `min_geometric_m` in `config.yaml`.

## The six deliverables

1. **OpenSky collector** (`src/skrg_ops/opensky.py`) that fetches ADS-B state vectors around SKRG.
2. **Metrics derivation** (`src/skrg_ops/metrics.py`): taxi-out and temporal separation between consecutive operations, plus runway utilization and wait times.
3. **Delay collector with a decoupled interface** (`src/skrg_ops/delays.py`): FlightAware as the initial implementation with documented fallbacks.
4. **Runway geometry** (`config.yaml` + `src/skrg_ops/geometry.py`): paste lat/lon and get distances.
5. **SQLite/CSV storage** (`src/skrg_ops/storage.py`) for collected data and derived metrics.
6. **Clean Python project** with this README and a dependency file.

## Requirements and install

- Python 3.10 or newer (developed and tested on 3.11).
- No third-party packages are required for offline use: the code runs on the standard library alone.

For real deployment with live data collection, create a virtual environment and install the optional dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt   # PyYAML + requests, only for live use
```

The package runs **offline on the standard library with reduced features**: when PyYAML is absent, `config.yaml` is read by a bundled minimal YAML parser; when the `requests` library is absent, HTTP collection uses `urllib.request`. Live collection from OpenSky or FlightAware needs outbound network, but every network command degrades gracefully with a clear message when the network is unavailable.

Because the package is not pip-installed in a bare checkout, run it with `PYTHONPATH=src`, for example `PYTHONPATH=src python3 -m skrg_ops --help`. After `pip install -e .` the `skrg-ops` console command and `python3 -m skrg_ops` both work directly.

## Quickstart

Run the whole pipeline offline from committed fixtures:

```bash
PYTHONPATH=src python3 -m skrg_ops demo
```

This reads the sample ADS-B and delay fixtures, derives the metrics, writes `data/skrg_ops.db`, exports CSV files into `data/`, and prints a short summary of the indicators. No network is used.

List all commands:

```bash
PYTHONPATH=src python3 -m skrg_ops --help
```

| Command | What it does |
| --- | --- |
| `geometry` | Print derived runway/gate distances from `config.yaml`. |
| `collect-opensky` | Fetch and store ADS-B state vectors around SKRG (needs network). |
| `derive-metrics` | Detect operations and compute separation, utilization, and wait times, then store and export them. |
| `collect-delays --source {flightaware,opensky,sample}` | Collect flight delays from the chosen source and store them. |
| `demo` | Run the full pipeline offline from committed fixtures. |

## Collecting live data

Collect ADS-B state vectors from OpenSky inside the bounding box defined in `config.yaml`:

```bash
PYTHONPATH=src python3 -m skrg_ops collect-opensky
```

OpenSky anonymous access is heavily rate limited. For higher limits, set credentials in the environment (never commit them):

```bash
export OPENSKY_USERNAME=your_user
export OPENSKY_PASSWORD=your_pass
```

Collect delays, choosing the source:

```bash
PYTHONPATH=src python3 -m skrg_ops collect-delays --source sample       # offline fixture
PYTHONPATH=src python3 -m skrg_ops collect-delays --source opensky      # derived from ADS-B vs schedule
PYTHONPATH=src python3 -m skrg_ops collect-delays --source opensky --from-fixture  # derive offline from the demo trajectory
PYTHONPATH=src python3 -m skrg_ops collect-delays --source flightaware  # best-effort, often blocked
```

The OpenSky-derived source needs stored operations (run `collect-opensky` then `derive-metrics` first). Offline, pass `--from-fixture` to derive non-degenerate delays from the committed multi-sample demo trajectory: it synthesises a nominal scheduled roll-start per departure (movement start plus the configured nominal taxi time) and compares it to the actual roll-start, so flights that taxied longer than nominal show a positive delay.

See [OpenSky Network](https://opensky-network.org/) and [FlightAware](https://www.flightaware.com/live/airport/SKRG) for the upstream sources.

## Runway geometry from Google Maps coordinates

You do not compute any distances by hand. Paste coordinates into `config.yaml` and let the code do the arithmetic (haversine great-circle distance).

1. Open [Google Maps](https://maps.google.com/) and find SKRG.
2. Right-click a point to copy its `lat, lon` in decimal degrees.
3. Paste the numbers into the `lat` / `lon` fields in `config.yaml` for each runway end (thresholds `01` and `19`) and for each gate.
4. Run:

```bash
PYTHONPATH=src python3 -m skrg_ops geometry
```

This prints the runway length (threshold to threshold) and each gate-to-threshold distance in meters. The airport reference point and bounding box are already set for SKRG; you fill in the thresholds and gates.

## Data model

All data is stored in a SQLite database (`data/skrg_ops.db` by default) and can be exported to CSV (into `data/`). Tables:

| Table | Contents |
| --- | --- |
| `state_vectors` | Raw ADS-B samples from OpenSky (position, altitude, velocity, on-ground flag, plus an ingest timestamp). |
| `operations` | Derived departures and arrivals with movement-start, takeoff/touchdown time, taxi-out seconds, and nearest runway end. |
| `separations` | Separations between consecutive same-type operations. A `kind` column marks each row `temporal` (gap in seconds, `delta_seconds`) or `geometric` (great-circle distance in meters between runway-event positions, `delta_meters`). |
| `delays` | Delay records: flight id, scheduled and actual times, delay minutes, source, status, operation type. |

`export_csv` writes any table to a CSV file with a header row. The `demo` command exports `state_vectors.csv`, `operations.csv`, `separations.csv`, and `delays.csv`.

## Limitations

### FlightAware: Cloudflare protection and terms of service

FlightAware is the most current public delay board, but it sits behind Cloudflare and its terms of service restrict automated scraping. `FlightAwareSource` is therefore **best-effort**: it sends a browser-like request and, when it hits a Cloudflare challenge, an HTTP block, or a timeout, it raises a clear `DelaySourceError` pointing to the fallbacks instead of crashing. Do not rely on it for live production data.

The source does carry a real parser so the abstraction is demonstrably usable end to end: it extracts the embedded `trackpollBootstrap` JSON data island from a FlightAware page body and turns each flight into a `DelayRecord`. Because the live markup is dynamic and ToS restricted, the parser is validated against a committed saved page (`tests/fixtures/flightaware_skrg_sample.html`) rather than a live capture; pass `FlightAwareSource(html_path=...)` to parse a saved page offline. Against a live page that returns a clean 200 the parser runs best-effort and raises a clear error if the data island is absent (client-side rendering or a layout change), rather than returning silently empty data.

The delay collector is built behind a `DelaySource` interface so you can swap the source without rewriting the pipeline. Documented fallbacks:

- **A licensed flight-data API** such as [AeroDataBox](https://www.aerodatabox.com/), which provides scheduled vs actual times under clear terms.
- **OpenSky-derived delays** (`--source opensky`): compare the actual runway-event time of each detected operation against a scheduled time you supply. This needs no external provider beyond the ADS-B you already collect.
- **The sample source** (`--source sample`) for fully offline runs and tests.

### SKRG has one physical runway

SKRG physically has a **single runway, designated 01/19** (the two ends of one strip). The "1 to 2 runways" in the project brief is a **simulation parameter** for comparing scenarios, not a fact to scrape. Runway utilization is reported per `num_runways` scenario (`[1, 2]` in `config.yaml`) so the simulation can compare a single runway against a hypothetical second one.

### Offline / sandbox posture

The package is designed to run with only the standard library so it works in a sandbox with no outbound network and no third-party packages. In that mode:

- `config.yaml` is parsed by a bundled minimal YAML loader (PyYAML is optional).
- Metric and parsing logic is validated against committed JSON fixtures of real-shaped OpenSky responses, never live calls.
- Live collection commands (`collect-opensky`, `collect-delays --source flightaware`) still run, but when the network is unavailable they print an actionable message and exit non-zero rather than crashing. Run them on a networked host for real data.

## Offline plan viewer (`skrg_plano`)

A second, independent subproject renders the 2026 airport plan (`plano/mde_2026.geojson` + `docs/ficha_tecnica_2026.md`) as a single self-contained static HTML file. It opens fully offline: inline SVG map, inline CSS and inline vanilla JavaScript, with no CDN, no map tiles and no external `src`/`href`.

Generate and open the viewer:

```bash
PYTHONPATH=src python3 -m skrg_plano build          # writes dist/visor/index.html
xdg-open dist/visor/index.html                       # or open it in any browser
```

The output path defaults to `dist/visor/index.html` (override with `--out`). `dist/` is gitignored, so the generated HTML is **not** committed; regenerate it with the command above. The viewer shows toggleable capas (`lado_aire`, `lado_tierra`, `obras_2026` on by default; `plan_maestro` off), obras in a red hatch, `plan_maestro` as a dashed purple overlay, a click-to-inspect detail panel, an indicators panel sourced from the ficha, and a legend, scale bar, north arrow and the cut-off date. The full Spanish documentation is in [Visor del plano 2026](#visor-del-plano-2026) below.

---

## Visor del plano 2026

`skrg_plano` es el segundo subproyecto del repositorio. Genera un **visor interactivo y completamente offline** del plano 2026 del Aeropuerto Internacional José María Córdova (SKRG / MDE), en Rionegro, Antioquia. Toda la geometría proviene de `plano/mde_2026.geojson` y todas las cifras provienen de `docs/ficha_tecnica_2026.md`; no hay coordenadas ni números escritos a mano en la capa de presentación.

### Propósito

Mostrar, sobre un esquema del aeropuerto, el estado 2026 de la infraestructura (lado aire, lado tierra, obras de optimización en curso y actuaciones del Plan Maestro no ejecutadas o futuras), con un panel de detalle por elemento, áreas y longitudes calculadas, y un panel de indicadores trazables a la ficha técnica.

### Generar y abrir el visor

Un único comando genera el HTML autocontenido:

```bash
PYTHONPATH=src python3 -m skrg_plano build          # escribe dist/visor/index.html
```

La ruta de salida por defecto es `dist/visor/index.html` (se cambia con `--out`). `dist/` está en `.gitignore`, así que el HTML generado **no** se versiona: se regenera con el comando anterior. Para abrirlo basta con abrir ese `index.html` en cualquier navegador; funciona **sin red**: SVG en línea, CSS en línea y JavaScript puro en línea, sin CDN, sin teselas de mapa y sin ningún `src`/`href` externo.

Para validar el GeoJSON e imprimir un resumen por capa y estado:

```bash
PYTHONPATH=src python3 -m skrg_plano validate
```

### Figura de referencia

![Plano esquemático SKRG/MDE 2026](plano/plano_mde_2026.svg)

El repositorio incluye `plano/plano_mde_2026.svg` como figura de referencia. **No hay PNG**: no es posible rasterizar a PNG en este entorno sin dependencias externas; la ausencia del PNG queda registrada en [`docs/pendientes.md`](docs/pendientes.md).

### Refinamiento con OpenStreetMap (R7)

La geometría de confianza `media` o `baja` puede refinarse contra OpenStreetMap vía la Overpass API:

```bash
PYTHONPATH=src python3 -m skrg_plano refine-osm      # requiere red
```

**Advertencia de red:** este comando descarga datos de `https://overpass-api.de/api/interpreter` y por tanto **requiere conexión a internet**. En un entorno sin red falla con un mensaje claro y código de salida distinto de cero, sin traza de error. La lógica de parseo y fusión se valida offline contra `tests/fixtures/overpass_skrg_sample.json`. El refinamiento solo reemplaza features de confianza `media`/`baja`; nunca altera los umbrales (`THR-01`, `THR-19`), el eje de pista (`RWY-AXIS`), la traza GPX (`REF-GPX`) ni ninguna feature de confianza `alta`. Cada cambio aplicado queda documentado en `docs/cambios_geometria.md`.

### Fuentes

- `plano/mde_2026.geojson`: geometría georreferenciada del plano 2026 (EPSG:4326), fecha de corte 2026-12-01, generada de forma reproducible por `scripts/build_plano.py`.
- `docs/ficha_tecnica_2026.md`: ficha técnica con las cifras 2026 (AIP, ANI, Plan Maestro y prensa), única fuente de verdad del panel de indicadores.
- `plano/traza_usuario_mapy_652m.gpx`: traza de alta confianza aportada por el usuario.
- OpenStreetMap (Overpass API), solo cuando se ejecuta el refinamiento en vivo.

### Limitaciones

- El plano es **esquemático**: **Plano esquemático, no apto para navegación ni ingeniería.** Este aviso aparece de forma literal en el visor.
- No sustituye cartografía aeronáutica oficial ni planos de ingeniería.
- El refinamiento OSM en vivo requiere red; en el sandbox offline solo se valida su lógica contra fixtures.
- No se genera PNG del plano (ver `docs/pendientes.md`); se usa el SVG como figura.
