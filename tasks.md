# Tareas — Visor del plano 2026 del Aeropuerto SKRG/MDE

Orden de implementación requerido. Cada tarea es un ítem pequeño y verificable, con **un commit por tarea** usando mensajes de Conventional Commits (`feat:`, `chore:`, `docs:`, `test:`, `ci:`). Todo corre offline con `PYTHONPATH=src`. No se rompe `skrg_ops` ni sus 62 pruebas.

## 1. Estado inicial
- [x] Documentar el punto de partida en `docs/estado_inicial.md`: propósito del repo (dos subproyectos), stack, qué funciona, qué falta y cómo ejecutarlo.
- [x] Crear `docs/ficha_tecnica_2026.md` (fuente de verdad de cifras, R6) y `.kiro/steering/aeropuerto-mde-2026.md` (reglas permanentes).
- [x] Redactar `requirements.md` (R1–R9 en EARS), `design.md` (arquitectura y mapa de estilos) y este `tasks.md`.
- Commit: `docs: add 2026 viewer spec, ficha tecnica, and steering rules`.

## 2. Esquema y validación (R1)
- [ ] Crear el paquete `src/skrg_plano/` con `model.py` (dataclasses tipadas de dominio: `capa`, `estado`, `confianza`).
- [ ] Definir los dominios permitidos y los errores de validación claros (id + campo).
- [ ] Pruebas unitarias del esquema contra features válidas e inválidas.
- Commit: `feat: add skrg_plano data model and schema domains`.

## 3. Carga del GeoJSON (R1/R8)
- [ ] Implementar `geojson_load.py`: cargar `plano/mde_2026.geojson`, validar propiedades obligatorias, dominios, `metadata.fecha_corte`/`crs` e `id` únicos.
- [ ] Pruebas que cargan el GeoJSON real versionado y comprueban las 27 features y la metadata.
- Commit: `feat: load and validate the 2026 plano GeoJSON`.

## 4. Plano y capas (R2/R3/R5)
- [ ] Implementar `render.py`: proyección a SVG y generación del `index.html` autocontenido (SVG + CSS + JS vanilla, sin CDN).
- [ ] Vista por defecto `lado_aire`/`lado_tierra`/`obras_2026`; obras con rayado rojo; `plan_maestro` OFF y etiquetada "No ejecutado / futuro".
- [ ] Leyenda, escala, norte, fecha de corte y aviso "Plano esquemático, no apto para navegación ni ingeniería.".
- [ ] Aplicar el mapa de estilos por `tipo`/`estado` con los hex exactos.
- Commit: `feat: render self-contained HTML viewer with toggleable layers`.

## 5. Panel de detalle (R4)
- [ ] Implementar `geometry.py`: longitudes por haversine y áreas por proyección métrica a la latitud de referencia.
- [ ] Incrustar área/longitud y atributos en el SVG; panel JS que muestra `nombre`/`tipo`/`estado`/`confianza`/`fuente`/atributos/área o longitud.
- [ ] Pruebas de geometría, incluida la longitud de pista 01/19 derivada del GeoJSON dentro de 3400–3520 m.
- Commit: `feat: add geometry calculations and the detail panel`.

## 6. Indicadores (R6)
- [ ] Implementar `ficha.py`: parsear `docs/ficha_tecnica_2026.md` a indicadores; datos ausentes como `None`.
- [ ] Mostrar los indicadores clave de 2026 en el visor con su fuente y confianza.
- [ ] Pruebas del parser de la ficha.
- Commit: `feat: parse ficha tecnica indicators into the viewer`.

## 7. Script OSM (R7)
- [ ] Implementar `osm.py`: consulta Overpass `aeroway=*` en el bbox 6.140,-75.440,6.190,-75.410; aplicar solo a `media`/`baja`; nunca tocar umbrales ni traza GPX.
- [ ] Validar parseo/fusión con fixtures offline; documentar que la ejecución en vivo requiere red en `docs/cambios_geometria.md`.
- Commit: `feat: add reproducible OSM/Overpass geometry refinement`.

## 8. Pruebas (R8)
- [ ] Completar la cobertura de pruebas offline; confirmar que las 62 pruebas de `skrg_ops` siguen verdes y suben el total.
- [ ] Asegurar `ruff check src tests` y `mypy src` limpios.
- Commit: `test: add offline test coverage for skrg_plano`.

## 9. CI (R8)
- [ ] Crear `.github/workflows/` que ejecute pytest, ruff y mypy en cada push y pull request.
- Commit: `ci: add GitHub Actions for tests, ruff and mypy`.

## 10. README (R9)
- [ ] Documentar en el README cómo generar y abrir el visor offline y cómo regenerar el plano.
- [ ] Incluir el aviso obligatorio y crear/actualizar `docs/pendientes.md` (incluida la ausencia de PNG: se usa el SVG existente).
- [ ] Documentar las dependencias que solo hacen falta en despliegue real con red.
- Commit: `docs: document the viewer in the README and pendientes`.
