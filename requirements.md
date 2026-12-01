# Requisitos — Visor del plano 2026 del Aeropuerto SKRG/MDE

Formato EARS (Easy Approach to Requirements Syntax). Cada requisito se expresa como enunciado ubicuo ("El sistema DEBE ..."), guiado por evento ("CUANDO ... el sistema DEBE ...") o guiado por estado ("MIENTRAS ... el sistema DEBE ..."). Año de diseño 2026; fecha de corte 2026-12-01.

Fuentes de verdad: geometría en `plano/mde_2026.geojson` (EPSG:4326); cifras en `docs/ficha_tecnica_2026.md`. Idioma: español (Colombia). Entorno OFFLINE: sin red ni dependencias de terceros.

## R1 — Modelo de datos y validación de esquema

- R1.1 El sistema DEBE cargar `plano/mde_2026.geojson` como una FeatureCollection en EPSG:4326 usando solo la biblioteca estándar.
- R1.2 El sistema DEBE validar que cada feature tiene las propiedades `id`, `nombre`, `tipo`, `capa`, `estado`, `confianza` y `fuente`.
- R1.3 El sistema DEBE validar que `capa` pertenece a {`lado_aire`, `lado_tierra`, `obras_2026`, `plan_maestro`, `referencias`}, que `estado` pertenece a {`operativo_2026`, `en_obra_2026`, `planificado_no_ejecutado`, `futuro_sin_fecha`, `referencia`} y que `confianza` pertenece a {`alta`, `media`, `baja`}.
- R1.4 CUANDO una feature carece de una propiedad obligatoria o usa un valor fuera del dominio permitido, el sistema DEBE lanzar un error de validación claro que identifique el `id` de la feature y el campo inválido, sin continuar en silencio.
- R1.5 El sistema DEBE validar que `metadata.fecha_corte` es `2026-12-01` y que `metadata.crs` es `EPSG:4326`.
- R1.6 El sistema DEBE conservar los identificadores (`id`) como claves únicas y rechazar duplicados.

## R2 — Vista por defecto (dic-2026)

- R2.1 CUANDO se abre el visor sin interacción previa, el sistema DEBE mostrar por defecto las capas `lado_aire`, `lado_tierra` y `obras_2026`.
- R2.2 El sistema DEBE representar las obras de la capa `obras_2026` con un rayado rojo (hatch) distinguible, de forma que no se confundan con la infraestructura operativa.
- R2.3 El sistema DEBE reflejar como "actual" únicamente el estado de dic-2026: infraestructura operativa más las obras de optimización 2026 en ejecución.

## R3 — Capas conmutables

- R3.1 El sistema DEBE permitir activar y desactivar cada capa de forma independiente.
- R3.2 CUANDO se abre el visor, el sistema DEBE mantener la capa `plan_maestro` DESACTIVADA por defecto.
- R3.3 El sistema DEBE etiquetar la capa `plan_maestro` como "No ejecutado / futuro".
- R3.4 CUANDO el usuario activa la capa `plan_maestro`, el sistema DEBE distinguir visualmente sus elementos (p. ej. línea discontinua) de los elementos operativos.

## R4 — Panel de detalle

- R4.1 CUANDO el usuario selecciona un elemento del plano, el sistema DEBE mostrar un panel de detalle con `nombre`, `tipo`, `estado`, `confianza`, `fuente` y los atributos numéricos de la feature.
- R4.2 El sistema DEBE calcular y mostrar el área (para polígonos) o la longitud (para líneas) a partir de la geometría del GeoJSON, nunca de valores escritos a mano.
- R4.3 El sistema DEBE calcular las longitudes con la fórmula de haversine y las áreas mediante proyección métrica a la latitud de referencia del aeropuerto o área esférica del anillo.
- R4.4 El sistema DEBE expresar las áreas en metros cuadrados y las longitudes en metros.

## R5 — Transparencia

- R5.1 El sistema DEBE mostrar una leyenda que asocie cada tipo/estado con su estilo.
- R5.2 El sistema DEBE mostrar una escala gráfica y un indicador de norte.
- R5.3 El sistema DEBE mostrar la fecha de corte (2026-12-01).
- R5.4 El sistema DEBE mostrar de forma visible el aviso "Plano esquemático, no apto para navegación ni ingeniería."
- R5.5 El sistema DEBE exponer los campos `estado` y `confianza` de cada elemento y no presentar lo planificado como existente.

## R6 — Indicadores desde la ficha técnica

- R6.1 El sistema DEBE leer los indicadores de `docs/ficha_tecnica_2026.md` y no codificar cifras a mano en la capa de presentación.
- R6.2 El sistema DEBE mostrar al menos los indicadores clave de 2026: longitud y ancho de pista, elevación, capacidad de diseño del terminal, pasajeros 2025, avance de las obras y capacidad objetivo.
- R6.3 CUANDO un indicador no esté disponible en la ficha, el sistema DEBE dejarlo como `null` y registrarlo en `docs/pendientes.md` en lugar de inventarlo.
- R6.4 El sistema DEBE citar la fuente y la confianza de cada indicador cuando la ficha las proporcione.

## R7 — Refinamiento OSM/Overpass reproducible

- R7.1 El sistema DEBE ofrecer un script reproducible que consulte OpenStreetMap vía Overpass (`aeroway=*` en el bbox 6.140,-75.440,6.190,-75.410) para afinar la geometría.
- R7.2 El sistema DEBE aplicar el refinamiento OSM únicamente a elementos de confianza `media` o `baja`.
- R7.3 El sistema NO DEBE alterar nunca los umbrales de pista (THR-01, THR-19) ni la traza GPX del usuario, que son de alta confianza.
- R7.4 MIENTRAS no haya red disponible, el sistema DEBE validar la lógica de parseo y fusión del script contra fixtures offline versionados y documentar que la ejecución en vivo requiere red.

## R8 — Pruebas, linter/formato y CI

- R8.1 El sistema DEBE incluir pruebas que ejecuten OFFLINE con `PYTHONPATH=src python3 -m pytest -q` y mantengan verdes las 62 pruebas existentes de `skrg_ops`.
- R8.2 El sistema DEBE incluir una prueba que verifique que la longitud de la pista derivada del GeoJSON está dentro de 3400–3520 m.
- R8.3 El sistema DEBE pasar `ruff check src tests` y `mypy src` sin errores.
- R8.4 El sistema DEBE incluir un flujo de GitHub Actions que ejecute pruebas, ruff y mypy en cada push y pull request.

## R9 — README y pendientes

- R9.1 El sistema DEBE documentar en el README cómo generar y abrir el visor offline (p. ej. abrir el `index.html` generado) y cómo regenerar el plano.
- R9.2 El sistema DEBE incluir el aviso "Plano esquemático, no apto para navegación ni ingeniería." en el README.
- R9.3 El sistema DEBE mantener `docs/pendientes.md` con los datos faltantes o por verificar, incluida la ausencia de un PNG del plano (se usa el SVG existente como figura).
- R9.4 El sistema DEBE documentar qué dependencias solo hacen falta en un despliegue real con red.
