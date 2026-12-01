# Cambios de geometría (refinamiento OSM/Overpass, R7)

> El refinamiento en vivo **requiere red**: descarga `aeroway=runway|taxiway|`
> `apron|terminal|hangar` de la Overpass API
> (`https://overpass-api.de/api/interpreter`) para la bbox de SKRG
> (south=6.140, west=-75.440, north=6.190, east=-75.410).
>
> Este sandbox **no tiene red** (o solo acceso intermitente). La ruta de
> descarga en vivo está implementada contra la Overpass API real
> (`skrg_plano.osm.fetch_overpass`), pero la lógica de parseo y fusión
> (`parse_overpass_elements` + `merge_osm`) se valida **offline** contra el
> fixture `tests/fixtures/overpass_skrg_sample.json`.
>
> Solo se reemplazan features de confianza `media` o `baja`. Nunca se alteran
> los umbrales (`THR-01`, `THR-19`), el eje de pista (`RWY-AXIS`), la traza GPX
> (`REF-GPX`) ni ninguna feature de confianza `alta`.

## Cómo ejecutar

En un host con red:

```bash
PYTHONPATH=src python3 -m skrg_plano refine-osm
# equivalente:
PYTHONPATH=src python3 scripts/refine_geometry_osm.py
```

Cada ejecución que aplique cambios añade una entrada legible por cambio
(id, qué cambió, confianza antigua -> nueva, fuente) en la sección siguiente.
Sin red, el comando imprime un mensaje accionable y termina con código distinto
de cero (sin traceback).

## Entradas de cambios aplicados

_(Sin cambios aplicados en vivo todavía en el repositorio. La lógica de fusión
está validada offline contra el fixture; ver `tests/` en FEAT-005. Ejecutar el
comando en un host con red añade aquí una entrada por cada feature refinada.)_
