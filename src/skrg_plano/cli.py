"""Command-line interface for the 2026 plan viewer (data layer).

Runnable as ``python3 -m skrg_plano <command>``. Mirrors the argparse-subcommand
pattern of :mod:`skrg_ops.cli`.

* ``validate`` - load and validate ``plano/mde_2026.geojson`` (R1) and print a
  feature summary by ``capa`` and ``estado``. Exits non-zero on failure.
* ``build``    - render the self-contained offline HTML viewer (R2-R6).
"""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from . import __version__
from .ficha import load_indicators
from .osm import (
    SKRG_BBOX,
    OverpassError,
    fetch_overpass,
    format_changelog,
    merge_osm,
    parse_overpass_elements,
)
from .render import render_viewer
from .schema import load_plan

DEFAULT_GEOJSON_PATH = "plano/mde_2026.geojson"
DEFAULT_FICHA_PATH = "docs/ficha_tecnica_2026.md"
DEFAULT_OUTPUT = "dist/visor/index.html"
DEFAULT_CAMBIOS_PATH = "docs/cambios_geometria.md"


def _print_summary(counts: Counter[str], title: str) -> None:
    print(f"{title}:")
    for key in sorted(counts):
        print(f"  {key}: {counts[key]}")


def cmd_validate(args: argparse.Namespace) -> int:
    try:
        plan = load_plan(args.geojson)
    except (OSError, ValueError) as exc:
        print(f"Validation failed: {exc}")
        return 1

    print(f"Validated {len(plan.features)} feature(s) from {args.geojson}.")
    if plan.metadata.fecha_corte:
        print(f"  fecha_corte: {plan.metadata.fecha_corte}")
    _print_summary(Counter(f.capa for f in plan.features), "Features by capa")
    _print_summary(Counter(f.estado for f in plan.features), "Features by estado")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    try:
        plan = load_plan(args.geojson)
        indicators = load_indicators(args.ficha)
    except (OSError, ValueError) as exc:
        print(f"Build failed: {exc}")
        return 1

    html = render_viewer(plan, indicators)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    print(
        f"Rendered {len(plan.features)} feature(s) to {out_path} "
        f"({len(html)} bytes, self-contained offline viewer)."
    )
    return 0


_CAMBIOS_HEADER = """# Cambios de geometría (refinamiento OSM/Overpass, R7)

> El refinamiento en vivo **requiere red**: descarga `aeroway=runway|taxiway|`
> `apron|terminal|hangar` de la Overpass API
> (`https://overpass-api.de/api/interpreter`) para la bbox de SKRG
> (south=6.140, west=-75.440, north=6.190, east=-75.410).
>
> Este sandbox **no tiene red**. La ruta de descarga en vivo está implementada
> contra la Overpass API real (`skrg_plano.osm.fetch_overpass`), pero la lógica
> de parseo y fusión (`parse_overpass_elements` + `merge_osm`) se valida
> **offline** contra el fixture `tests/fixtures/overpass_skrg_sample.json`.
>
> Solo se reemplazan features de confianza `media` o `baja`. Nunca se alteran
> los umbrales (`THR-01`, `THR-19`), el eje de pista (`RWY-AXIS`), la traza GPX
> (`REF-GPX`) ni ninguna feature de confianza `alta`.

## Entradas de cambios aplicados
"""


def _append_cambios(path: Path, lines: list[str]) -> None:
    """Append changelog *lines* to the cambios file, creating it if absent."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_CAMBIOS_HEADER, encoding="utf-8")
    existing = path.read_text(encoding="utf-8")
    body = "\n".join(lines)
    if not existing.endswith("\n"):
        existing += "\n"
    path.write_text(f"{existing}{body}\n", encoding="utf-8")


def cmd_refine_osm(args: argparse.Namespace) -> int:
    try:
        plan = load_plan(args.geojson)
    except (OSError, ValueError) as exc:
        print(f"Refinement failed: {exc}")
        return 1

    try:
        payload = fetch_overpass(SKRG_BBOX)
    except OverpassError as exc:
        print(f"OSM refinement unavailable: {exc}")
        return 1

    elements = parse_overpass_elements(payload)
    _updated, changes = merge_osm(plan, elements)
    if not changes:
        print("No media/baja feature matched an OSM element; nothing to refine.")
        return 0

    _append_cambios(Path(args.cambios), format_changelog(changes))
    print(
        f"Refined {len(changes)} feature(s) from OSM; "
        f"logged to {args.cambios}."
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="skrg-plano",
        description=(
            "Load, validate and (later) render the 2026 plan of the Jose Maria "
            "Cordova airport (SKRG/MDE) as a self-contained offline viewer."
        ),
    )
    parser.add_argument("--version", action="version", version=f"skrg-plano {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate = subparsers.add_parser(
        "validate", help="validate the GeoJSON and print a feature summary"
    )
    validate.add_argument(
        "--geojson", default=DEFAULT_GEOJSON_PATH, help="path to the plan GeoJSON"
    )
    validate.set_defaults(func=cmd_validate)

    build = subparsers.add_parser(
        "build", help="render the self-contained offline HTML viewer"
    )
    build.add_argument(
        "--geojson", default=DEFAULT_GEOJSON_PATH, help="path to the plan GeoJSON"
    )
    build.add_argument("--ficha", default=DEFAULT_FICHA_PATH, help="path to the ficha markdown")
    build.add_argument(
        "--out",
        "--output",
        dest="output",
        default=DEFAULT_OUTPUT,
        help="path for the generated HTML (default: dist/visor/index.html)",
    )
    build.set_defaults(func=cmd_build)

    refine = subparsers.add_parser(
        "refine-osm",
        help="refine media/baja geometry from OpenStreetMap (needs network)",
    )
    refine.add_argument(
        "--geojson", default=DEFAULT_GEOJSON_PATH, help="path to the plan GeoJSON"
    )
    refine.add_argument(
        "--cambios",
        default=DEFAULT_CAMBIOS_PATH,
        help="path to the changelog markdown (default: docs/cambios_geometria.md)",
    )
    refine.set_defaults(func=cmd_refine_osm)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    func = args.func
    return int(func(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
