"""R6: parse ``docs/ficha_tecnica_2026.md`` into indicator values.

The ficha is the single source of truth for the R6 panel. Rather than
hard-coding figures in Python, :func:`load_indicators` reads them out of the
markdown table rows and section text. Spanish number formatting is handled
here: spaces (including the narrow no-break space) as thousands separators, the
comma as the decimal mark, and the Unicode minus sign ``U+2212``. When a value
cannot be parsed it is surfaced as ``None`` rather than invented.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

__all__ = ["Indicators", "RunwayInventory", "load_indicators", "parse_indicators"]

# Characters that behave like spaces in Spanish thousands grouping.
_SPACE_CHARS = "\u00a0\u202f\u2009"  # nbsp, narrow nbsp, thin space
_MINUS_CHARS = "\u2212"  # unicode minus
# Dash-like characters used for ranges ("17–17,5"): hyphen, unicode minus,
# en dash, em dash.
_RANGE_DASHES = "-\u2212\u2013\u2014"


@dataclass(frozen=True)
class RunwayInventory:
    """Physical inventory figures read from the ficha."""

    pista_longitud_m: float | None
    pista_ancho_m: float | None
    muelle_nacional_m2: float | None
    muelle_internacional_m2: float | None
    plataforma_internacional_m2: float | None


@dataclass(frozen=True)
class Indicators:
    """Indicator values the R6 panel needs, parsed from the ficha.

    ``pax_2025_texto`` keeps the raw dual-source wording (">13,6 M (ANI) ·
    ~14,2 M (prensa)") because the ficha deliberately reports two figures; the
    numeric fields hold the parsed millions of passengers for each source.
    """

    pax_2025_texto: str | None
    pax_2025_ani_millones: float | None
    pax_2025_prensa_millones: float | None
    capacidad_diseno_millones: float | None
    meta_optimizacion_min_millones: float | None
    meta_optimizacion_max_millones: float | None
    avance_obras_pct: float | None
    avance_obras_fecha: str | None
    inventario: RunwayInventory


def _normalize_number(text: str) -> str:
    """Strip Spanish grouping spaces and normalize the decimal/minus marks."""
    for space in _SPACE_CHARS + " ":
        text = text.replace(space, "")
    for minus in _MINUS_CHARS:
        text = text.replace(minus, "-")
    return text.replace(",", ".")


def _first_float(fragment: str) -> float | None:
    """Return the first number in *fragment*, honoring Spanish formatting."""
    # Capture digits with optional Spanish grouping spaces and a decimal comma.
    match = re.search(
        r"-?\d[\d" + re.escape(_SPACE_CHARS) + r" ]*(?:,\d+)?",
        fragment,
    )
    if match is None:
        return None
    try:
        return float(_normalize_number(match.group(0)))
    except ValueError:
        return None


def _table_cells(line: str) -> list[str] | None:
    """Split a markdown table row into trimmed cells, or ``None`` if not a row."""
    stripped = line.strip()
    if not stripped.startswith("|"):
        return None
    parts = [cell.strip() for cell in stripped.strip("|").split("|")]
    return parts


def _find_row(lines: list[str], label_pattern: str) -> str | None:
    """Return the value cell of the first table row whose label matches."""
    pattern = re.compile(label_pattern, re.IGNORECASE)
    for line in lines:
        cells = _table_cells(line)
        if cells is None or len(cells) < 2:
            continue
        if pattern.search(cells[0]):
            return cells[1]
    return None


def _parse_pista(value: str | None) -> tuple[float | None, float | None]:
    """Parse a 'longitud × ancho m' pista cell into (longitud_m, ancho_m)."""
    if value is None:
        return None, None
    # Match "3 500 × 45 m" (also tolerating 'x' and the unicode minus/spaces).
    match = re.search(
        r"(\d[\d" + re.escape(_SPACE_CHARS) + r" ]*)\s*[x×]\s*(\d[\d" +
        re.escape(_SPACE_CHARS) + r" ]*)",
        value,
    )
    if match is None:
        return None, None
    try:
        longitud = float(_normalize_number(match.group(1)))
        ancho = float(_normalize_number(match.group(2)))
    except ValueError:
        return None, None
    return longitud, ancho


def _parse_pax_2025(value: str | None) -> tuple[str | None, float | None, float | None]:
    """Parse '>13,6 M (ANI) · ~14,2 M (prensa)' into (text, ani, prensa)."""
    if value is None:
        return None, None, None
    ani: float | None = None
    prensa: float | None = None
    ani_match = re.search(r"([^·]*\(ANI\))", value, re.IGNORECASE)
    prensa_match = re.search(r"([^·]*\(prensa\))", value, re.IGNORECASE)
    if ani_match:
        ani = _first_float(ani_match.group(1))
    if prensa_match:
        prensa = _first_float(prensa_match.group(1))
    return value, ani, prensa


def _parse_avance(lines: list[str]) -> tuple[float | None, str | None]:
    """Parse the obras progress bullet, preferring the most recent figure.

    The ficha lists several dated figures (e.g. '24 % (ANI, 12-sep-2026);
    36,87 % (ANI, 16-oct-2026)'); R6 needs the latest, 36,87 % on 16-oct-2026.
    """
    for line in lines:
        if "avance" not in line.lower():
            continue
        # Each "<pct> % (ANI, <fecha>)" group; keep the last one in the line.
        groups = re.findall(
            r"([0-9][0-9" + re.escape(_SPACE_CHARS) + r" ]*(?:,\d+)?)\s*%"
            r"\s*\(([^)]*)\)",
            line,
        )
        if groups:
            pct_text, meta = groups[-1]
            pct = _first_float(pct_text)
            fecha_match = re.search(r"\d{1,2}-[a-zñ]{3}-\d{4}", meta, re.IGNORECASE)
            fecha = fecha_match.group(0) if fecha_match else None
            return pct, fecha
    return None, None


def _parse_meta(lines: list[str]) -> tuple[float | None, float | None]:
    """Parse 'Capacidad objetivo: 17–17,5 M pax/año' into (min, max)."""
    for line in lines:
        low = line.lower()
        if "objetivo" not in low and "optimiz" not in low:
            continue
        match = re.search(
            r"(\d+(?:,\d+)?)\s*[" + re.escape(_RANGE_DASHES) + r"]\s*(\d+(?:,\d+)?)\s*M",
            line,
        )
        if match:
            return _first_float(match.group(1)), _first_float(match.group(2))
    return None, None


def parse_indicators(text: str) -> Indicators:
    """Parse ficha markdown *text* into :class:`Indicators`."""
    lines = text.splitlines()

    pax_text, pax_ani, pax_prensa = _parse_pax_2025(
        _find_row(lines, r"pasajeros\s+2025")
    )
    capacidad = _first_float(_find_row(lines, r"capacidad\s+de\s+dise") or "")
    pista_longitud, pista_ancho = _parse_pista(_find_row(lines, r"^\s*pista\b"))
    muelle_nac = _first_float(_find_row(lines, r"muelle\s+nacional") or "")
    muelle_int = _first_float(_find_row(lines, r"muelle\s+internacional") or "")
    plataforma_int = _first_float(_find_row(lines, r"plataforma\s+internacional") or "")
    meta_min, meta_max = _parse_meta(lines)
    avance_pct, avance_fecha = _parse_avance(lines)

    return Indicators(
        pax_2025_texto=pax_text,
        pax_2025_ani_millones=pax_ani,
        pax_2025_prensa_millones=pax_prensa,
        capacidad_diseno_millones=capacidad,
        meta_optimizacion_min_millones=meta_min,
        meta_optimizacion_max_millones=meta_max,
        avance_obras_pct=avance_pct,
        avance_obras_fecha=avance_fecha,
        inventario=RunwayInventory(
            pista_longitud_m=pista_longitud,
            pista_ancho_m=pista_ancho,
            muelle_nacional_m2=muelle_nac,
            muelle_internacional_m2=muelle_int,
            plataforma_internacional_m2=plataforma_int,
        ),
    )


def load_indicators(path: str | Path = "docs/ficha_tecnica_2026.md") -> Indicators:
    """Load and parse the ficha at *path* into :class:`Indicators`."""
    text = Path(path).read_text(encoding="utf-8")
    return parse_indicators(text)
