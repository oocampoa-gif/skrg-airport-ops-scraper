# Pendientes y vacíos de datos conocidos (R9)

Este documento registra lo que falta o es indicativo en el plano 2026 del
Aeropuerto Internacional José María Córdova (SKRG/MDE), y dónde queda anotado
cada vacío. Ningún dato se inventa: todo rastrea a `plano/mde_2026.geojson` o a
`docs/ficha_tecnica_2026.md`.

## 1. Designadores de las calles de rodaje conectoras

Los cinco conectores pista-paralela `TWY-CX1` .. `TWY-CX5` tienen
`designador: null` y confianza `baja`.

- Dónde: `plano/mde_2026.geojson`, propiedad `designador` de cada feature
  `TWY-CX*` (nombre "Conector pista-paralela N (designador por verificar)").
- Pendiente: confirmar los designadores oficiales (AIP/cartas de aeródromo) y
  la geometría exacta. Candidato a refinamiento OSM (ver sección 6).

## 2. Ubicación exacta de las obras 2026

Los puntos de obra `OBR-SALA`, `OBR-CHK`, `OBR-SEG`, `OBR-REM`, `OBR-BAG`,
`OBR-MIG` y el polígono `OBR-PLAT` son **indicativos**: la ubicación exacta no
ha sido publicada.

- Dónde: `plano/mde_2026.geojson`, propiedad `nota` de cada feature `OBR-*`
  ("Ubicación exacta no publicada: punto indicativo dentro/junto al terminal",
  y para `OBR-PLAT` "zona indicativa al sur de la plataforma en contacto").
- Pendiente: georreferenciar con planos oficiales de obra cuando se publiquen.

## 3. `PLN-TERM2`: área y fecha nulas

La nueva terminal en gestión `PLN-TERM2` tiene `area_m2: null` y `fecha: null`,
confianza `baja`.

- Dónde: `plano/mde_2026.geojson`, propiedades `area_m2` y `fecha` de
  `PLN-TERM2` (nota "Sin ubicación ni diseño oficiales; punto indicativo en el
  polígono oriental").
- Pendiente: superficie y cronograma oficiales; hoy es un punto indicativo.

## 4. Ausencia de captura PNG del plano

No existe una captura `.png` del plano y el sandbox no puede rasterizar PNG (sin
dependencias de terceros).

- Dónde: se usa `plano/plano_mde_2026.svg` como figura de referencia en el
  README y en el visor.
- Pendiente: si se requiere un PNG, exportarlo en un entorno con herramientas de
  rasterización (p. ej. `cairosvg`/Inkscape); no es necesario para el visor
  offline, que es SVG+HTML autocontenido.

## 5. Features de confianza media/baja susceptibles de refinamiento

Además de los `TWY-CX*`, tienen confianza `media`/`baja` y podrían afinarse con
ortofoto u OSM: `STRIP`, `TWY-PAR`, `TERM-PAX`, `APR-COM`, `APR-CARGO`,
`APR-REM-S` (nota "Existencia y forma exactas por verificar con OSM/ortofoto"),
`APR-GA-N`, `LAND-PARK`, `PLN-RWY-EXT`, `PLN-RWY2`.

- Dónde: `plano/mde_2026.geojson`, propiedad `confianza` de cada feature.
- Pendiente: refinar geometría (ver sección 6). Los umbrales `THR-01`/`THR-19`,
  el eje `RWY-AXIS` y la traza `REF-GPX` son de confianza `alta` y NO se tocan.

## 6. Dependencia de red del refinamiento OSM (R7)

El refinamiento de geometría contra OpenStreetMap/Overpass **requiere red**, que
no está disponible en el sandbox.

- Dónde: `docs/cambios_geometria.md` documenta el requisito de red y la
  validación offline; el módulo `src/skrg_plano/osm.py` implementa la descarga
  real (`fetch_overpass`) y la fusión pura (`merge_osm`), validada offline
  contra `tests/fixtures/overpass_skrg_sample.json`.
- Pendiente: ejecutar `PYTHONPATH=src python3 -m skrg_plano refine-osm` en un
  host con red para aplicar los cambios y registrarlos en
  `docs/cambios_geometria.md`.
