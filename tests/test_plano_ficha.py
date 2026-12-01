"""R6 ficha indicator parsing (skrg_plano).

``load_indicators`` reads the figures out of the committed
``docs/ficha_tecnica_2026.md`` and returns them. The expected values are the
ficha-sourced figures (capacidad 11 M, meta 17-17,5 M, avance 36,87 % on
16-oct-2026, muelle nacional 34 244 m², internacional 15 650 m², plataforma
223 270 m²). Unparseable values must be ``None``, never fabricated.
"""

from __future__ import annotations

from pathlib import Path

from skrg_plano.ficha import Indicators, load_indicators, parse_indicators

REPO_ROOT = Path(__file__).resolve().parents[1]
FICHA = REPO_ROOT / "docs" / "ficha_tecnica_2026.md"


def _indicators() -> Indicators:
    return load_indicators(FICHA)


def test_capacidad_and_meta() -> None:
    ind = _indicators()
    assert ind.capacidad_diseno_millones == 11.0
    assert ind.meta_optimizacion_min_millones == 17.0
    assert ind.meta_optimizacion_max_millones == 17.5


def test_avance_obras_uses_latest_dated_figure() -> None:
    ind = _indicators()
    # The ficha lists 24 % then 36,87 %; R6 needs the most recent one.
    assert ind.avance_obras_pct == 36.87
    assert ind.avance_obras_fecha == "16-oct-2026"


def test_inventory_areas() -> None:
    inv = _indicators().inventario
    assert inv.muelle_nacional_m2 == 34244.0
    assert inv.muelle_internacional_m2 == 15650.0
    assert inv.plataforma_internacional_m2 == 223270.0


def test_pista_inventory() -> None:
    inv = _indicators().inventario
    assert inv.pista_longitud_m == 3500.0
    assert inv.pista_ancho_m == 45.0


def test_pax_2025_dual_source() -> None:
    ind = _indicators()
    assert ind.pax_2025_texto is not None
    assert "(ANI)" in ind.pax_2025_texto
    assert "(prensa)" in ind.pax_2025_texto
    assert ind.pax_2025_ani_millones == 13.6
    assert ind.pax_2025_prensa_millones == 14.2


def test_unparseable_values_are_none_not_fabricated() -> None:
    # A ficha with none of the expected rows yields Nones, never invented numbers.
    empty = parse_indicators("# Ficha vacía\n\nSin tablas ni cifras.\n")
    assert empty.capacidad_diseno_millones is None
    assert empty.meta_optimizacion_min_millones is None
    assert empty.meta_optimizacion_max_millones is None
    assert empty.avance_obras_pct is None
    assert empty.avance_obras_fecha is None
    assert empty.inventario.muelle_nacional_m2 is None
    assert empty.inventario.plataforma_internacional_m2 is None
    assert empty.pax_2025_texto is None
