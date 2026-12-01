# Estado inicial (Paso 0) — Visor del plano 2026 de SKRG/MDE

Fecha de corte: 2026-12-01. Este documento describe el punto de partida real del repositorio antes de implementar el visor del plano. Todo lo que sigue está contrastado con archivos que existen hoy en el árbol del proyecto.

## (a) Propósito del repositorio

El repositorio alberga ahora **dos subproyectos** que conviven en el mismo árbol Python:

1. **`skrg_ops` — recolector de datos operativos.** Reúne posiciones ADS-B alrededor del Aeropuerto Internacional José María Córdova (SKRG/MDE), deriva métricas de operación (rodaje, separación temporal y geométrica, utilización de pista, tiempos de espera), recoge retrasos y calcula la geometría de la pista, para alimentar una simulación de operaciones de pista. Vive en `src/skrg_ops/` y está documentado en `README.md`.
2. **Visor del plano 2026 (este subproyecto).** Un visor OFFLINE del plano del aeropuerto, estado dic-2026, que cargará y validará `plano/mde_2026.geojson`, calculará áreas y longitudes a partir de la geometría, leerá los indicadores de `docs/ficha_tecnica_2026.md` y generará un visor HTML interactivo autocontenido. Aún no está implementado; este documento y el resto de `docs/` son su base.

Los dos subproyectos deben convivir sin interferirse: el visor se añadirá como un paquete separado (`src/skrg_plano/`) y no modificará `skrg_ops`.

## (b) Stack

- **Python 3.11**, solo biblioteca estándar. `pyproject.toml` fija `requires-python = ">=3.10"` y `dependencies = []`; los extras `yaml` (PyYAML) y `http` (requests) son opcionales y solo para despliegue real con red.
- **Disposición src-layout:** `pyproject.toml` declara `package-dir = { "" = "src" }` y `packages.find` con `where = ["src"]`. El paquete NO está instalado con pip en este entorno, así que todo se ejecuta con `PYTHONPATH=src`.
- **Calidad:** `ruff` (line-length 100, reglas E/F/I/UP/B) y `mypy` (`python_version = "3.10"`, `disallow_untyped_defs = true`, `no_implicit_optional = true`). El código nuevo debe estar tipado y pasar ruff y mypy limpios.
- **Pruebas:** `pytest`, en `tests/`, ejecutadas OFFLINE contra fixtures versionados.
- **Entorno:** sandbox SIN red saliente y SIN paquetes de terceros instalables. Solo stdlib más pytest/ruff/mypy/black/pyright.

## (c) Qué funciona hoy

- `skrg_ops` con **62 pruebas que pasan** (`PYTHONPATH=src python3 -m pytest -q`).
- Los insumos del plano ya están en `main` (llegaron en el PR #2):
  - `plano/mde_2026.geojson`: FeatureCollection, EPSG:4326, `metadata.fecha_corte = 2026-12-01`, 27 features.
  - `plano/plano_mde_2026.svg`: render SVG esquemático del plano.
  - `plano/traza_usuario_mapy_652m.gpx`: traza GPX real del usuario (alta confianza).
- `scripts/build_plano.py`: generador determinista, solo stdlib, que regenera el GeoJSON y el SVG. Se regenera con `python3 scripts/build_plano.py .`.
- Umbrales de pista 01/19 en `config.yaml` y en el generador: THR-01 (6.14933, −75.42310) y THR-19 (6.18033, −75.42317). `tests/test_geometry.py` comprueba que la distancia entre umbrales es ~3447 m (dentro de 3400–3520 m).

## (d) Qué está incompleto o falta

- **No existe aún el visor del plano.** No hay paquete `src/skrg_plano/` ni comando de generación.
- **`docs/` no existía** antes de este subproyecto; se crea ahora (esta misma carpeta).
- **No hay integración continua (CI):** `.github/workflows/` no existe todavía; se añadirá en la tarea de CI.
- **No hay `docs/pendientes.md`** aún: se creará para registrar los datos faltantes (p. ej. la ausencia de un PNG del plano, que se suple con el SVG existente).
- Varias geometrías del GeoJSON son de confianza `media` o `baja` (plataformas, carga, obras, Plan Maestro) y quedan pendientes de afinar con OpenStreetMap, lo que requiere red.

## (e) Cómo ejecutarlo

Subproyecto 1 (`skrg_ops`), offline, desde fixtures versionados:

```bash
PYTHONPATH=src python3 -m skrg_ops demo
PYTHONPATH=src python3 -m skrg_ops --help
```

Suite de pruebas (debe seguir en 62 que pasan mientras no se añadan pruebas nuevas):

```bash
PYTHONPATH=src python3 -m pytest -q
```

Regenerar el plano (determinista, sin red):

```bash
python3 scripts/build_plano.py .
```

El comando del visor (`PYTHONPATH=src python3 -m skrg_plano build`) todavía no existe; se definirá e implementará en las tareas siguientes y se documentará en el README.
