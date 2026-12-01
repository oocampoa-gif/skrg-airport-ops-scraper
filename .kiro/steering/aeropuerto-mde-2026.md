---
inclusion: always
---

# Contexto permanente: Aeropuerto José María Córdova (SKRG/MDE), diseño 2026

- **Año de diseño: 2026. Fecha de corte de los datos: 2026-12-01.** Todo lo que se muestre como "actual" debe reflejar el estado de dic-2026: infraestructura operativa más las obras de optimización 2026 en ejecución.
- Fuente de verdad geométrica: `plano/mde_2026.geojson` (EPSG:4326). Fuente de verdad de cifras: `docs/ficha_tecnica_2026.md`.
- Cada elemento tiene `estado` (`operativo_2026`, `en_obra_2026`, `planificado_no_ejecutado`, `futuro_sin_fecha`, `referencia`) y `confianza` (`alta`, `media`, `baja`). Respeta y expón ambos campos. No presentes lo planificado como existente.
- Pista: **01/19**, nunca 18/36, que es una designación histórica. Longitud declarada 3 500 m, ancho 45 m.
- No inventes coordenadas, áreas ni cifras. Si un dato falta, déjalo como `null` y añádelo a `docs/pendientes.md`.
- Para afinar la geometría, usa OpenStreetMap (`aeroway=*` en el bbox 6.140,-75.440,6.190,-75.410). Conserva los elementos de confianza `alta` del GeoJSON.
- Idioma de la interfaz y la documentación: español (Colombia).
- Aviso obligatorio en la UI y en el README: "Plano esquemático, no apto para navegación ni ingeniería."

## Decisión de stack para el visor (ya tomada, dado el entorno)
El prompt del usuario ofrece dos caminos: web (MapLibre/Leaflet + OSM) o Python (GeoPandas + Folium/Plotly). Dado que (a) el repo YA es un proyecto Python puro basado en stdlib, (b) el usuario pidió explícitamente que el visor CONVIVA con el proyecto Python existente, y (c) el sandbox no tiene red ni puede instalar GeoPandas/Folium/MapLibre, el camino más coherente y verificable OFFLINE es: un visor WEB estático (HTML + JavaScript con Leaflet o MapLibre cargado localmente) GENERADO por un módulo Python de la stdlib que lee el GeoJSON y la ficha técnica y produce el HTML/JS/CSS; o bien un renderizador Python->SVG/HTML interactivo autocontenido. Elige la opción más simple que cumpla R2–R6 y que pueda construirse y testearse SIN red ni dependencias de terceros. Documenta claramente en el README cómo se abre el visor (p. ej. abrir un index.html generado) y cualquier dependencia que solo haga falta en despliegue real con red. La lógica de datos (carga/validación de GeoJSON R1/R8, cálculo de áreas y longitudes R4, lectura de la ficha para R6) DEBE estar en Python testeable con pytest bajo PYTHONPATH=src, independientemente de la capa de presentación. Separa datos de presentación (R diseño): nada de coordenadas escritas a mano en la capa de vista.
