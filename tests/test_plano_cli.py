"""Tests for the skrg_plano CLI (validate and build subcommands)."""

from __future__ import annotations

from pathlib import Path

from skrg_plano.cli import main

REPO_ROOT = Path(__file__).resolve().parents[1]
GEOJSON = str(REPO_ROOT / "plano" / "mde_2026.geojson")
FICHA = str(REPO_ROOT / "docs" / "ficha_tecnica_2026.md")


def test_validate_exits_zero() -> None:
    assert main(["validate", "--geojson", GEOJSON]) == 0


def test_build_writes_offline_html(tmp_path: Path) -> None:
    out = tmp_path / "visor" / "index.html"
    rc = main(
        [
            "build",
            "--geojson",
            GEOJSON,
            "--ficha",
            FICHA,
            "--out",
            str(out),
        ]
    )
    assert rc == 0
    assert out.exists()
    html = out.read_text(encoding="utf-8")
    assert "http://" not in html
    assert "https://" not in html
    assert "Plano esquemático, no apto para navegación ni ingeniería." in html


def test_build_fails_on_missing_geojson(tmp_path: Path) -> None:
    out = tmp_path / "index.html"
    rc = main(["build", "--geojson", str(tmp_path / "nope.geojson"), "--out", str(out)])
    assert rc == 1
    assert not out.exists()
