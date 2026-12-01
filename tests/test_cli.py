"""Tests for the argparse CLI, exercised fully offline."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from skrg_ops import cli

REPO_ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = REPO_ROOT / "config.yaml"


def _copy_config(dest_dir: Path) -> Path:
    dest = dest_dir / "config.yaml"
    shutil.copy(CONFIG_PATH, dest)
    return dest


def test_geometry_command_returns_zero(capsys):
    rc = cli.main(["geometry", "--config", str(CONFIG_PATH)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "SKRG" in out
    assert "runway_length" in out


def test_help_lists_all_subcommands(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    for command in ("geometry", "collect-opensky", "derive-metrics", "collect-delays", "demo"):
        assert command in out


def test_demo_runs_offline_and_creates_outputs(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    _copy_config(tmp_path)

    rc = cli.main(["demo"])
    assert rc == 0

    db_path = tmp_path / "data" / "skrg_ops.db"
    assert db_path.exists(), "demo must create the SQLite database"

    csv_files = list((tmp_path / "data").glob("*.csv"))
    assert csv_files, "demo must export at least one CSV"

    out = capsys.readouterr().out
    assert "demo" in out.lower()
    assert "SQLite database" in out


def test_demo_populates_expected_tables(tmp_path, monkeypatch):
    import sqlite3

    monkeypatch.chdir(tmp_path)
    _copy_config(tmp_path)

    assert cli.main(["demo"]) == 0

    connection = sqlite3.connect(str(tmp_path / "data" / "skrg_ops.db"))
    try:
        state_count = connection.execute("SELECT COUNT(*) FROM state_vectors").fetchone()[0]
        delay_count = connection.execute("SELECT COUNT(*) FROM delays").fetchone()[0]
    finally:
        connection.close()
    assert state_count > 0
    assert delay_count == 4


def test_collect_delays_sample_offline(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    _copy_config(tmp_path)

    rc = cli.main(["collect-delays", "--source", "sample"])
    assert rc == 0
    assert (tmp_path / "data" / "delays.csv").exists()


def test_collect_opensky_offline_degrades_gracefully(tmp_path, monkeypatch, capsys):
    from skrg_ops.opensky import OpenSkyError

    monkeypatch.chdir(tmp_path)
    _copy_config(tmp_path)

    def fail_collect(_config):
        raise OpenSkyError("Could not reach OpenSky (offline sandbox)")

    # Simulate an offline fetch failure without a real (slow) network timeout.
    monkeypatch.setattr(cli, "collect", fail_collect)

    rc = cli.main(["collect-opensky"])
    assert rc == 1  # no network, but no crash
    out = capsys.readouterr().out
    assert "OpenSky" in out
