# Diseño — Visor del plano 2026 del Aeropuerto SKRG/MDE

Año de diseño 2026; fecha de corte 2026-12-01. Este documento define la arquitectura del visor offline del plano. Implementa los requisitos de `requirements.md`.

## 1. Decisión de stack (y por qué)

**Decisión:** un nuevo paquete Python solo-stdlib `src/skrg_plano/` que lee `plano/mde_2026.geojson` y `docs/ficha_tecnica_2026.md` y **genera un visor HTML estático autocontenido**: SVG en línea (inline), JavaScript vanilla en línea y CSS en línea, SIN mosaicos de mapa ni CDN externos.

**Motivos:**

- El repositorio YA es un proyecto Python puro basado en la biblioteca estándar (src-layout, `dependencies = []`). El visor debe CONVIVIR con el paquete `skrg_ops` existente sin romper sus 62 pruebas.
- El sandbox NO tiene red saliente y NO puede instalar GeoPandas, Folium ni MapLibre. Por tanto el visor no puede descargar Leaflet/MapLibre desde un CDN ni cargar mosaicos OSM en tiempo de ejecución.
- La opción más simple, verificable OFFLINE y coherente con el repo es generar desde Python un único `index.html` que se abra en cualquier navegador sin red: todo el mapa es SVG embebido y toda la interacción es JavaScript vanilla embebido.

**Regla de separación datos/presentación:** toda la geometría proviene de `plano/mde_2026.geojson` y todas las cifras de `docs/ficha_tecnica_2026.md`. NO se escriben coordenadas a mano en la capa de vista. La lógica de datos (carga/validación R1/R8, cálculo de áreas y longitudes R4, lectura de la ficha R6) es Python testeable con pytest bajo `PYTHONPATH=src`, independiente de la capa de presentación.

## 2. Arquitectura del paquete `src/skrg_plano/`

Módulos previstos (nombres orientativos; se concretan en las tareas de implementación):

- `model.py` — dataclasses tipadas (`from __future__ import annotations`, `frozen` donde sea natural, siguiendo el patrón de `src/skrg_ops/config.py`): `Feature`, `PlanoData`, enums/constantes de dominio para `capa`, `estado`, `confianza`.
- `geojson_load.py` — carga y validación del GeoJSON (R1): comprueba propiedades obligatorias, dominios de `capa`/`estado`/`confianza`, `metadata.fecha_corte`/`crs` e `id` únicos; lanza errores claros que identifican la feature y el campo (patrón `_require`/`_as_float`/`_as_mapping` de `skrg_ops.config`).
- `geometry.py` — funciones puras de cálculo (R4): longitudes por haversine (reutilizando el enfoque de `src/skrg_ops/geometry.py`) y áreas de polígonos por proyección equirectangular a metros usando la latitud de referencia del aeropuerto (LAT0 ≈ 6.165) o área esférica del anillo. Solo `math` de la stdlib.
- `ficha.py` — parseo de `docs/ficha_tecnica_2026.md` a valores de indicador (R6); los datos ausentes quedan como `None` y se listan para `docs/pendientes.md`.
- `render.py` — capa de presentación (R2–R5): produce el SVG en línea, el CSS y el JS vanilla que arman el `index.html` autocontenido. No contiene coordenadas escritas a mano: proyecta la geometría cargada.
- `osm.py` — script de refinamiento OSM/Overpass (R7): construye la consulta `aeroway=*` en el bbox 6.140,-75.440,6.190,-75.410, aplica el resultado solo a features `media`/`baja`, nunca a umbrales ni a la traza GPX; su parseo/fusión se prueba con fixtures offline.
- `__main__.py` / `cli.py` — subcomandos argparse (patrón de `skrg_ops.cli`): `build` genera el `index.html`; se documenta `PYTHONPATH=src python3 -m skrg_plano build` en el README.

### Flujo de generación

1. `geojson_load` carga y valida el GeoJSON (R1).
2. `ficha` extrae los indicadores de la ficha técnica (R6).
3. `geometry` calcula áreas y longitudes por feature (R4).
4. `render` proyecta la geometría a coordenadas SVG y emite el `index.html` autocontenido con capas conmutables (R2/R3), panel de detalle (R4), leyenda, escala, norte, fecha de corte y aviso (R5).

### Proyección y cálculo métrico

Se usa una proyección equirectangular local a la latitud de referencia del aeropuerto, coherente con `scripts/build_plano.py`: `M_LAT = 110574` m/grado y `M_LON = 111320·cos(LAT0)` m/grado con `LAT0 = 6.165`. Las longitudes de línea usan haversine (metros). La prueba de pista (R8.2) deriva la longitud 01/19 del GeoJSON y la comprueba dentro de 3400–3520 m, igual que `tests/test_geometry.py` para `skrg_ops`.

## 3. Mapa de estilos por `tipo`/`estado`

Colores exactos tomados de `scripts/build_plano.py` (diccionario `STY`) y del prompt de diseño, para que el visor sea visualmente coherente con `plano/plano_mde_2026.svg`:

| Tipo / estado | Relleno (fill) | Trazo (stroke) | Notas |
|---|---|---|---|
| pista | `#3b3f45` | `#1f2226` | pista operativa 01/19 |
| rodaje | `#7a7f87` | sin trazo | calles de rodaje |
| plataforma | `#c9ced6` | `#8d95a1` | plataformas |
| terminal | `#2f6fb3` | `#1d4a7a` | terminal de pasajeros |
| carga | `#b9832f` | `#7d5718` | zona de carga |
| franja | `#e7efe1` | `#b9cbb0` | franja de pista 300 m |
| parqueadero / lado_tierra | `#ddd6c6` | `#a89f8a` | accesos y parqueaderos |
| obras_2026 (en_obra_2026) | rayado/hatch rojo `#d1495b` | `#d1495b` | R2: obras distinguidas con rayado rojo |
| plan_maestro (planificado_no_ejecutado / futuro_sin_fecha) | sin relleno | `#7b4fa0` discontinuo (dashed) | R3: "No ejecutado / futuro", OFF por defecto |
| traza GPX (referencia) | — | `#e4572e` | traza del usuario (652 m), alta confianza, inmutable |

El rayado de obras replica el `pattern` de `build_plano.py`: líneas `#d1495b` sobre fondo `#fde2e4`, rotadas 45°.

## 4. Estado inicial de capas (R2/R3)

- ACTIVAS por defecto: `lado_aire`, `lado_tierra`, `obras_2026`.
- DESACTIVADA por defecto: `plan_maestro`, etiquetada "No ejecutado / futuro".
- `referencias` (traza GPX) visible como referencia de alta confianza.

El panel de capas (JS vanilla) conmuta la visibilidad de cada grupo SVG sin recargar ni acceder a la red.

## 5. Panel de detalle (R4)

Al seleccionar un elemento (clic en el SVG), el panel muestra `nombre`, `tipo`, `estado`, `confianza`, `fuente`, los atributos numéricos de la feature y el área (polígonos) o la longitud (líneas) calculadas por `geometry.py`. Los valores de geometría se incrustan en atributos `data-*` del SVG en tiempo de generación; el JS solo los lee, no calcula coordenadas.

## 6. Transparencia (R5)

El `index.html` incluye leyenda (mapa de estilos), escala gráfica, indicador de norte, la fecha de corte 2026-12-01 y el aviso obligatorio "Plano esquemático, no apto para navegación ni ingeniería." Cada elemento expone `estado` y `confianza`; lo planificado nunca se presenta como existente.

## 7. Pruebas y CI (R8)

Pruebas en `tests/` que corren offline con `PYTHONPATH=src python3 -m pytest -q`, mirrorizando los módulos (`tests/test_<modulo>.py`, `REPO_ROOT = Path(__file__).resolve().parents[1]`, datos versionados reales). Se añade GitHub Actions (`.github/workflows/`) que ejecuta pytest, ruff y mypy. El código nuevo es tipado y pasa ruff/mypy limpio.
