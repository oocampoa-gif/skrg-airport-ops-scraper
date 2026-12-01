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
from .render import render_viewer
from .schema import load_plan

DEFAULT_GEOJSON_PATH = "plano/mde_2026.geojson"
DEFAULT_FICHA_PATH = "docs/ficha_tecnica_2026.md"
DEFAULT_OUTPUT = "dist/visor/index.html"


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

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    func = args.func
    return int(func(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
