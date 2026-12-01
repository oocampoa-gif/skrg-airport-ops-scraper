"""Tests for the argparse CLI, exercised fully offline."""

from __future__ import annotations

import re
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


def test_demo_detects_multiple_operations_and_nonzero_utilization(tmp_path, monkeypatch):
    """Regression guard: the demo must exercise real trajectories, not a single
    snapshot. It must detect more than one operation and report a non-zero
    runway utilization that differs between the 1- and 2-runway scenarios."""
    import sqlite3

    monkeypatch.chdir(tmp_path)
    _copy_config(tmp_path)

    assert cli.main(["demo"]) == 0

    connection = sqlite3.connect(str(tmp_path / "data" / "skrg_ops.db"))
    try:
        op_count = connection.execute("SELECT COUNT(*) FROM operations").fetchone()[0]
        sep_count = connection.execute("SELECT COUNT(*) FROM separations").fetchone()[0]
        taxi_count = connection.execute(
            "SELECT COUNT(*) FROM operations WHERE taxi_out_s IS NOT NULL"
        ).fetchone()[0]
    finally:
        connection.close()

    assert op_count > 1, "demo must detect more than one operation"
    assert sep_count >= 1, "demo must produce at least one temporal separation"
    assert taxi_count >= 1, "departures must carry a non-null taxi-out time"


def test_demo_utilization_differs_between_scenarios(tmp_path, monkeypatch, capsys):
    """The 1-vs-2 runway utilization printed by the demo must both be non-zero
    and differ, so the simulation comparison is meaningful."""
    monkeypatch.chdir(tmp_path)
    _copy_config(tmp_path)

    assert cli.main(["demo"]) == 0
    out = capsys.readouterr().out

    one_runway = re.search(r"1 runway\(s\): occupied ([\d.]+)%", out)
    two_runway = re.search(r"2 runway\(s\): occupied ([\d.]+)%", out)
    assert one_runway is not None and two_runway is not None
    one_pct = float(one_runway.group(1))
    two_pct = float(two_runway.group(1))
    assert one_pct > 0.0, "1-runway utilization must be non-zero"
    assert two_pct > 0.0, "2-runway utilization must be non-zero"
    assert one_pct != two_pct, "utilization must differ between 1 and 2 runways"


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


def test_demo_produces_geometric_separations_and_flags_violations(tmp_path, monkeypatch, capsys):
    """Regression guard: the demo must store geometric-separation rows (kind
    'geometric' with a delta_meters) and flag at least one below the configured
    minimum, and the printed summary must mention geometric separations."""
    import sqlite3

    monkeypatch.chdir(tmp_path)
    _copy_config(tmp_path)

    assert cli.main(["demo"]) == 0
    out = capsys.readouterr().out
    assert "Geometric separations" in out

    connection = sqlite3.connect(str(tmp_path / "data" / "skrg_ops.db"))
    try:
        geo_count = connection.execute(
            "SELECT COUNT(*) FROM separations WHERE kind = 'geometric'"
        ).fetchone()[0]
        geo_with_distance = connection.execute(
            "SELECT COUNT(*) FROM separations WHERE kind = 'geometric' "
            "AND delta_meters IS NOT NULL"
        ).fetchone()[0]
    finally:
        connection.close()

    assert geo_count >= 1, "demo must store at least one geometric separation"
    assert geo_with_distance == geo_count, "geometric rows must carry a distance"

    # The separations CSV must contain the geometric kind, not only temporal.
    sep_csv = (tmp_path / "data" / "separations.csv").read_text(encoding="utf-8")
    assert "geometric" in sep_csv


def test_demo_produces_nonzero_wait_time(tmp_path, monkeypatch, capsys):
    """The demo must surface a non-zero wait time, so 'tiempos de espera' has
    meaningful runnable-command output, not only unit tests."""
    monkeypatch.chdir(tmp_path)
    _copy_config(tmp_path)

    assert cli.main(["demo"]) == 0
    out = capsys.readouterr().out

    match = re.search(r"maximum wait (\d+)s", out)
    assert match is not None, "demo summary must report a maximum wait time"
    assert int(match.group(1)) > 0, "demo must produce at least one non-zero wait time"


def test_collect_delays_opensky_from_fixture_derives_records(tmp_path, monkeypatch, capsys):
    """collect-delays --source opensky --from-fixture must derive real,
    non-degenerate delay records offline (one per detected operation)."""
    import sqlite3

    monkeypatch.chdir(tmp_path)
    _copy_config(tmp_path)

    rc = cli.main(["collect-delays", "--source", "opensky", "--from-fixture"])
    assert rc == 0

    connection = sqlite3.connect(str(tmp_path / "data" / "skrg_ops.db"))
    try:
        total = connection.execute(
            "SELECT COUNT(*) FROM delays WHERE source = 'opensky'"
        ).fetchone()[0]
        with_delay = connection.execute(
            "SELECT COUNT(*) FROM delays WHERE source = 'opensky' "
            "AND delay_minutes IS NOT NULL"
        ).fetchone()[0]
    finally:
        connection.close()

    assert total >= 3, "demo trajectory has multiple operations"
    assert with_delay >= 1, "at least one derived delay must be non-degenerate"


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
