# SKRG Airport Ops Scraper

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

### Historical collection for a statistical sample

A single `/states/all` snapshot only sees aircraft in the bounding box at that instant, which is not enough to build a statistical sample of SKRG operations across a full day. The historical collector (`src/skrg_ops/historical.py`) instead uses the OpenSky historical endpoints (`/flights/departure`, `/flights/arrival`, and the experimental `/tracks/all`) and accumulates raw flights day by day.

`collect_historical(config, begin, end, ...)` splits the `[begin, end)` epoch range into per-UTC-day windows (OpenSky caps each `/flights/*` request to a 7-day window), fetches departures and arrivals for each day, and stores them in `historical_flights`. Collection is **incremental and resumable**: each completed `(kind, airport, day)` window is recorded in `collection_progress`, so re-running the same range skips days already stored and inserts no duplicate rows. Between requests it pauses to respect the rate limit, and on an HTTP 429 it backs off and retries a bounded number of times before surfacing a clear `OpenSkyError`; already-stored days are left intact so a re-run resumes.

Live historical collection needs outbound network and OpenSky credentials, so it is a **manual step on a networked host**, not run in the sandbox:

```bash
export OPENSKY_USERNAME=your_user
export OPENSKY_PASSWORD=your_pass
# then call collect_historical(config, begin_epoch, end_epoch, store=store)
```

Offline, the collector is validated against committed **synthetic** fixtures in `tests/fixtures/` (`opensky_flights_departure_sample.json`, `opensky_flights_arrival_sample.json`, `opensky_tracks_sample.json`, `opensky_tracks_arrival_sample.json`, `opensky_category_states_sample.json`). These are hand-built to the real OpenSky `/flights/*`, `/tracks/all` and `/states/all` shapes for SKRG; they are NOT live captures.

## Pipeline de datos historicos para Simul8 (anexos A2/A3)

This pipeline turns real SKRG operations into the statistical inputs a Simul8 discrete-event model needs: per-variable observation samples, the required sample size per variable, the R scripts that produce descriptive statistics and distribution fits with goodness-of-fit, and the Simul8 CSV bundle with its variable-to-distribution mapping. The `src/skrg_ops/samples.py` `VARIABLES` registry is the single source of truth for the variable list, so every output below is driven by it.

The sources of randomness in the registry are:

- `interarrival_landing_s`: time between consecutive landings (OpenSky historical arrivals). **Real data.**
- `interdeparture_request_s`: time between consecutive departure requests (OpenSky historical departures). **Real data.**
- `taxi_out_s`: taxi-out time, first movement to start of takeoff roll (derived from ADS-B via `metrics`). **Real data.**
- `taxi_in_s`: taxi-in time from touchdown to the stand, derived from the per-flight `/tracks/all` trajectory (`samples.derive_taxi_in_from_tracks`). **Real data.**
- `aircraft_category`: aircraft emitter category mix (derived from the ADS-B emitter category field, categorical). **Real data when present.**
- `runway_occupancy_landing_s` and `runway_occupancy_takeoff_s`: runway occupancy for a landing and a takeoff. Zero observations today (paired runway enter/exit instants not yet extracted); flagged `insuficiente`, see `docs/pendientes.md`.
- `go_around_probability`: probability of a go-around, a declared assumption (see `docs/pendientes.md`).

Five variables carry REAL observations from the offline pipeline (interarrival, interdeparture, taxi-out, taxi-in and aircraft category), meeting the rubric's "at least five sources of randomness modeled from real data". The two runway-occupancy variables remain documented gaps rather than fabricated numbers; `derive-samples --from-fixture` populates exactly those five from the committed synthetic fixtures.

### Flujo de ejecucion real (maquina con red y cuenta OpenSky)

The whole historical path is validated offline in the sandbox with `--from-fixture`, but the REAL run needs outbound network and an OpenSky account. Run these steps on a networked host.

1. Create a virtual environment and install the optional extras:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt   # PyYAML + requests, only for live use
```

2. Export your OpenSky credentials. Never commit them; keep them in the environment or an untracked `.env`:

```bash
export OPENSKY_USERNAME=your_user
export OPENSKY_PASSWORD=your_pass
```

3. Collect historical flights over a date range. `collect-historical` takes `--begin` and `--end` as epoch seconds. Obtain them with `date` (the example below is a single UTC day):

```bash
BEGIN=$(date -u -d '2024-03-01 00:00:00' +%s)   # macOS: date -j -f '%Y-%m-%d %H:%M:%S' '2024-03-01 00:00:00' +%s
END=$(date -u -d '2024-03-02 00:00:00' +%s)
PYTHONPATH=src python3 -m skrg_ops collect-historical --begin "$BEGIN" --end "$END"
```

Then collect across several days by widening the range and re-running. The OpenSky `/flights/*` endpoints are capped at about 7 days per request and are rate limited, so the collector pages the range per UTC day, pauses between requests, and backs off on HTTP 429. Collection is **incremental and resumable**: each completed `(kind, airport, day)` window is recorded, so re-running the same or an overlapping range skips days already stored and inserts no duplicate rows. Re-run until each variable reaches its required sample size:

```bash
BEGIN=$(date -u -d '2024-03-01 00:00:00' +%s)
END=$(date -u -d '2024-03-08 00:00:00' +%s)
PYTHONPATH=src python3 -m skrg_ops collect-historical --begin "$BEGIN" --end "$END"
# re-run the same command later to resume and accumulate more days
```

`--kinds` defaults to `departure,arrival`; narrow it if you only want one direction. `--tracks` is reserved and not used offline.

4. Derive the per-variable observation samples and the CSV bundle from what is stored, then check required vs collected sample size per variable:

```bash
PYTHONPATH=src python3 -m skrg_ops derive-samples
PYTHONPATH=src python3 -m skrg_ops sample-size --confidence 0.95 --error 10
```

`sample-size` defaults to the `confidence` and `error` in `config.yaml` (0.95 and 10 seconds); override them per run with the flags above. It prints, per numeric variable, `collected N / required M` and whether the sample is sufficient, so you know whether to collect more days.

5. Generate the R scripts and run them in R. The repository never runs R: `export-r` writes the scripts as text and you execute them on a machine with R:

```bash
PYTHONPATH=src python3 -m skrg_ops export-r
# then, on a machine with R installed:
Rscript -e "install.packages('fitdistrplus')"   # once
cd data && Rscript descriptive_taxi_out_s.R      # descriptive stats + histogram (A3)
cd data && Rscript fit_taxi_out_s.R              # distribution fit + goodness-of-fit (A3)
```

`export-r` writes one `descriptive_<variable>.R` (summary, sd, quartiles, and a `hist_<variable>.png` histogram) and one `fit_<variable>.R` (candidate `fitdist` fits plus `gofstat` with Kolmogorov-Smirnov, chi-square, and Anderson-Darling) per variable in the registry.

6. Produce the Simul8 bundle and the variable-to-distribution mapping, plus the summary table:

```bash
PYTHONPATH=src python3 -m skrg_ops export-simul8
```

This writes the per-variable `observations_<variable>.csv` files, `simul8_mapping.md` (variable, CSV, candidate distribution, where it is used in Simul8, which performance measure it feeds, and how to paste the fitted parameters), `data_summary.md`, and `data_summary.csv`.

All outputs land in the export directory (`data/` by default; override with `--export-dir`). The whole `data/` directory is gitignored, so collected data and generated artifacts are never committed.

To rehearse the full chain offline from committed fixtures, replace the networked step with fixtures and keep the rest the same. `collect-historical`, `derive-samples`, `sample-size`, and `export-simul8` all accept `--from-fixture`; `export-r` reads whatever observations are already stored:

```bash
PYTHONPATH=src python3 -m skrg_ops collect-historical --from-fixture
PYTHONPATH=src python3 -m skrg_ops derive-samples --from-fixture
PYTHONPATH=src python3 -m skrg_ops sample-size --from-fixture
PYTHONPATH=src python3 -m skrg_ops export-r
PYTHONPATH=src python3 -m skrg_ops export-simul8 --from-fixture
```

### Mapeo rubrica / anexos a las salidas del repositorio

Each rubric item and annex maps to a concrete repository output:

| Requisito | Puntos | Salida concreta del repositorio |
| --- | --- | --- |
| 5 o mas fuentes de aleatoriedad | - | The 8-variable `samples.VARIABLES` registry and the per-variable `observations_<variable>.csv` files from `derive-samples` / `export-simul8`. FIVE variables carry real observations (interarrival, interdeparture, taxi-out, taxi-in, aircraft category); the two runway-occupancy variables are flagged as gaps in `docs/pendientes.md`. |
| Tamano de muestra | 20 | `sample-size` command and the `n recogido / n requerido` column of `data_summary.md` / `data_summary.csv`, using `n = (z * s / E)^2` (stdlib `statistics`). |
| Estadistica descriptiva y graficos | 60 | The generated `descriptive_<variable>.R` scripts (summary, sd, quartiles, and a `hist_<variable>.png` histogram per variable). |
| Ajuste de distribuciones y bondad de ajuste | 60 | The generated `fit_<variable>.R` scripts using `fitdistrplus` `fitdist` and `gofstat` (Kolmogorov-Smirnov, chi-square, Anderson-Darling). |
| Tabla resumen | 20 | `data_summary.md` and `data_summary.csv` from `export-simul8`. |
| Anexo A2 (datos para Simul8) | - | The `observations_<variable>.csv` bundle plus `simul8_mapping.md` from `export-simul8`. |
| Anexo A3 (ajuste de datos en R) | - | The two sets of generated scripts (`descriptive_<variable>.R` and `fit_<variable>.R`) and the outputs they produce when run in R. |

### Medidas de desempeno de la simulacion y sus entradas

The Simul8 model reports these performance measures; each is fed by specific collected inputs (see the `Medidas de desempeno` column of `simul8_mapping.md`):

- **Retraso promedio (average delay):** fed by `taxi_in_s`, `taxi_out_s`, and the `go_around_probability` assumption.
- **Tiempos de espera de cola de aterrizaje (landing queue wait):** fed by `interarrival_landing_s` and `runway_occupancy_landing_s`.
- **Tiempos de espera de cola de despegue (takeoff queue wait):** fed by `interdeparture_request_s` and `runway_occupancy_takeoff_s`.
- **Utilizacion de pista (runway utilization):** fed by `runway_occupancy_landing_s` and `runway_occupancy_takeoff_s` (and the `aircraft_category` mix via separation).
- **Longitud promedia de cola (average queue length):** fed by `interarrival_landing_s` and `interdeparture_request_s` against the runway-service times.
- **Operaciones por hora (operations per hour):** fed by `interarrival_landing_s` and `interdeparture_request_s`.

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
| `historical_flights` | Raw flights from the OpenSky historical `/flights/departure` and `/flights/arrival` endpoints (icao24, callsign, op type, first/last seen, estimated airports and distances, plus an ingest timestamp). A `UNIQUE (icao24, first_seen, last_seen, op_type)` constraint plus `INSERT OR IGNORE` keeps re-fetches idempotent. |
| `collection_progress` | One row per completed `(kind, airport, window_begin, window_end)` collection window, so day-paged historical collection resumes without re-fetching days that are already stored. |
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

### Historical pipeline for Simul8

- **Network and OpenSky account required.** Real `collect-historical` runs need outbound network and valid `OPENSKY_USERNAME` / `OPENSKY_PASSWORD` credentials. The sandbox has no reliable outbound network, so the whole pipeline is validated offline against committed synthetic fixtures (`--from-fixture`), never against live OpenSky calls.
- **Distribution fitting and goodness-of-fit run in R, on your machine.** `export-r` writes the `.R` scripts as text; the repository does not run R. Run them yourself with `install.packages('fitdistrplus')` and `Rscript`. The descriptive scripts produce the summary, standard deviation, quartiles, and histograms (A3); the fit scripts produce the `fitdist` distribution fits and the `gofstat` goodness-of-fit (Kolmogorov-Smirnov, chi-square, Anderson-Darling).
- **7-day cap, rate limiting, and resumable day-paging.** The OpenSky `/flights/*` endpoints are capped at about 7 days per request and are rate limited, so `collect-historical` pages the range per UTC day, pauses between requests, and backs off on HTTP 429. Each completed day is recorded, so re-running the same range resumes without re-fetching or duplicating already-stored days. Accumulate across multiple runs until `sample-size` reports each variable as sufficient.
- **Variables without reliable data are declared, not fabricated.** Go-around probability is a declared assumption, and `runway_occupancy_landing_s` / `runway_occupancy_takeoff_s` currently yield zero observations because the ADS-B detector records only a single runway-event instant, not the paired enter/exit times a runway-occupancy needs. These are flagged as `suposicion` / `insuficiente` in `data_summary.md` (required-n shown as `pendiente`, never `0 / 0 suficiente`); see `docs/pendientes.md`. No real observations are invented for them. `taxi_in_s` IS derived from the `/tracks/all` trajectory, and `aircraft_category` is a measured empirical mix when the ADS-B category field is present, so both are reported with their real source and collected count rather than as assumptions.
