"""Refina la geometría de baja/media confianza del plano 2026 con OSM/Overpass (R7).

Descarga aeroway=runway|taxiway|apron|terminal|hangar de la Overpass API real para
la bbox de SKRG y reemplaza SOLO features de confianza media/baja, subiendo su
confianza y registrando cada cambio en docs/cambios_geometria.md. Nunca altera los
umbrales (THR-01/THR-19), el eje de pista (RWY-AXIS), la traza GPX (REF-GPX) ni
ninguna feature de confianza alta.

El refinamiento en vivo REQUIERE red (Overpass). Si no hay red, el proceso imprime
un mensaje accionable y termina con código distinto de cero, sin traceback. La
lógica de parseo/fusión se valida offline contra tests/fixtures/overpass_skrg_sample.json.

Uso: PYTHONPATH=src python3 scripts/refine_geometry_osm.py [--geojson PATH] [--cambios PATH]

Es un envoltorio delgado sobre `python3 -m skrg_plano refine-osm` (misma lógica).
Solo librería estándar. Sin dependencias de terceros.
"""

from __future__ import annotations

import sys

from skrg_plano.cli import main

if __name__ == "__main__":
    raise SystemExit(main(["refine-osm", *sys.argv[1:]]))
