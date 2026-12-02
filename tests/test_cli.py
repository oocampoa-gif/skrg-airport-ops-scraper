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
    for command in (
        "geometry",
        "collect-opensky",
        "derive-metrics",
        "collect-delays",
        "demo",
        "collect-historical",
        "derive-samples",
        "sample-size",
        "export-r",
        "export-simul8",
    ):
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


# ---------------------------------------------------------------------------
# FEAT-004: historical collection, sample derivation, R / Simul8 exports.
# ---------------------------------------------------------------------------
def test_collect_historical_from_fixture_offline(tmp_path, monkeypatch, capsys):
    import sqlite3

    monkeypatch.chdir(tmp_path)
    _copy_config(tmp_path)

    rc = cli.main(["collect-historical", "--from-fixture"])
    assert rc == 0

    connection = sqlite3.connect(str(tmp_path / "data" / "skrg_ops.db"))
    try:
        count = connection.execute("SELECT COUNT(*) FROM historical_flights").fetchone()[0]
    finally:
        connection.close()
    assert count == 5  # 3 departures + 2 arrivals from the fixtures


def test_collect_historical_without_network_degrades_gracefully(tmp_path, monkeypatch, capsys):
    from skrg_ops.opensky import OpenSkyError

    monkeypatch.chdir(tmp_path)
    _copy_config(tmp_path)

    def fail_collect(*_args, **_kwargs):
        raise OpenSkyError("Could not reach OpenSky (offline sandbox)")

    monkeypatch.setattr(cli, "collect_historical", fail_collect)

    rc = cli.main(["collect-historical", "--begin", "1699920000", "--end", "1699923600"])
    assert rc == 1  # non-zero, but no traceback
    out = capsys.readouterr().out
    assert "OpenSky" in out
    assert "Traceback" not in out


def test_derive_samples_from_fixture_creates_per_variable_csvs(tmp_path, monkeypatch, capsys):
    import sqlite3

    from skrg_ops.exports import observation_csv_name
    from skrg_ops.samples import VARIABLES

    monkeypatch.chdir(tmp_path)
    _copy_config(tmp_path)

    rc = cli.main(["derive-samples", "--from-fixture"])
    assert rc == 0

    for variable in VARIABLES:
        csv_path = tmp_path / "data" / observation_csv_name(variable)
        assert csv_path.exists(), variable

    connection = sqlite3.connect(str(tmp_path / "data" / "skrg_ops.db"))
    try:
        obs_count = connection.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
        size_count = connection.execute("SELECT COUNT(*) FROM sample_size").fetchone()[0]
    finally:
        connection.close()
    assert obs_count >= 1
    assert size_count >= 1


def test_sample_size_from_fixture_prints_and_stores(tmp_path, monkeypatch, capsys):
    import sqlite3

    monkeypatch.chdir(tmp_path)
    _copy_config(tmp_path)

    rc = cli.main(["sample-size", "--from-fixture", "--confidence", "0.95", "--error", "10"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Sample size" in out
    assert "taxi_out_s" in out

    connection = sqlite3.connect(str(tmp_path / "data" / "skrg_ops.db"))
    try:
        size_count = connection.execute("SELECT COUNT(*) FROM sample_size").fetchone()[0]
    finally:
        connection.close()
    assert size_count >= 1


def test_export_r_generates_descriptive_and_fit_scripts(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    _copy_config(tmp_path)

    rc = cli.main(["export-r"])
    assert rc == 0

    data_dir = tmp_path / "data"
    descriptive = list(data_dir.glob("descriptive_*.R"))
    fits = list(data_dir.glob("fit_*.R"))
    assert descriptive, "export-r must write descriptive scripts"
    assert fits, "export-r must write fit scripts"

    fit_text = (data_dir / "fit_interarrival_landing_s.R").read_text(encoding="utf-8")
    assert "library(fitdistrplus)" in fit_text
    assert "fitdist(" in fit_text
    assert "gofstat(" in fit_text

    desc_text = (data_dir / "descriptive_taxi_out_s.R").read_text(encoding="utf-8")
    assert "read.csv(" in desc_text
    assert "hist(" in desc_text


def test_export_simul8_writes_bundle_mapping_and_summary(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    _copy_config(tmp_path)

    rc = cli.main(["export-simul8", "--from-fixture"])
    assert rc == 0

    data_dir = tmp_path / "data"
    assert (data_dir / "simul8_mapping.md").exists()
    assert (data_dir / "data_summary.md").exists()
    assert (data_dir / "data_summary.csv").exists()
    assert list(data_dir.glob("observations_*.csv")), "per-variable CSVs must exist"

    mapping = (data_dir / "simul8_mapping.md").read_text(encoding="utf-8")
    assert "llegadas" in mapping
    assert "servicio de pista" in mapping
    assert "operaciones por hora" in mapping

    summary = (data_dir / "data_summary.md").read_text(encoding="utf-8")
    assert "suposicion" in summary


def test_derive_samples_from_fixture_has_five_real_data_sources(tmp_path, monkeypatch):
    import sqlite3

    monkeypatch.chdir(tmp_path)
    _copy_config(tmp_path)

    rc = cli.main(["derive-samples", "--from-fixture"])
    assert rc == 0

    connection = sqlite3.connect(str(tmp_path / "data" / "skrg_ops.db"))
    try:
        rows = connection.execute(
            "SELECT variable, COUNT(*) FROM observations GROUP BY variable"
        ).fetchall()
    finally:
        connection.close()

    populated = {variable for variable, count in rows if count > 0}
    # At least FIVE sources of randomness carry REAL observations offline:
    # the two historical inter-event variables, taxi-out, track-derived taxi-in
    # and the empirical aircraft category mix.
    assert {
        "interarrival_landing_s",
        "interdeparture_request_s",
        "taxi_out_s",
        "taxi_in_s",
        "aircraft_category",
    } <= populated
    assert len(populated) >= 5


def test_sample_size_from_fixture_flags_empty_stubs_insufficient(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    _copy_config(tmp_path)

    rc = cli.main(["sample-size", "--from-fixture"])
    assert rc == 0
    out = capsys.readouterr().out
    # The zero-observation runway-occupancy stubs must read INSUFFICIENT with an
    # undetermined required-n, never "0 / 0 (sufficient)".
    for stub in ("runway_occupancy_landing_s", "runway_occupancy_takeoff_s"):
        line = next(ln for ln in out.splitlines() if stub in ln)
        assert "collected 0" in line
        assert "undetermined" in line
        assert "INSUFFICIENT" in line
        assert "required 0" not in line

    # The interdeparture fixture carries two identical values (stddev 0), a
    # degenerate pre-sample. It must NOT read "required 0 (sufficient)": a
    # zero-variance pre-sample is undetermined/INSUFFICIENT, just like n<2.
    inter_line = next(ln for ln in out.splitlines() if "interdeparture_request_s" in ln)
    assert "undetermined" in inter_line
    assert "INSUFFICIENT" in inter_line
    assert "required 0" not in inter_line

    # Fail-open guard across EVERY numeric variable: no line may claim it needs
    # zero observations, and none of the degenerate pre-samples may read
    # "sufficient". This catches the fail-open pattern wherever it reappears.
    sample_lines = [ln for ln in out.splitlines() if "collected" in ln]
    for line in sample_lines:
        assert "required 0 " not in line
        assert not ("required 0 " in line and "(sufficient)" in line)


def test_export_simul8_summary_labels_are_honest(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    _copy_config(tmp_path)

    rc = cli.main(["export-simul8", "--from-fixture"])
    assert rc == 0

    summary = (tmp_path / "data" / "data_summary.md").read_text(encoding="utf-8")

    def _row(variable: str) -> str:
        return next(ln for ln in summary.splitlines() if ln.startswith(f"| {variable} "))

    # Empty runway-occupancy stubs: insuficiente, pendiente required-n, no "0 / 0".
    for stub in ("runway_occupancy_landing_s", "runway_occupancy_takeoff_s"):
        row = _row(stub)
        assert "0 / pendiente" in row
        assert "insuficiente" in row
        assert "0 / 0" not in row

    # aircraft_category carries real rows: measured categorical sample with a
    # collected count and its real Fuente, NOT a suposicion.
    cat_row = _row("aircraft_category")
    assert "derivado ADS-B" in cat_row
    assert "muestra categorica" in cat_row
    assert "suposicion a justificar" not in cat_row

    # taxi_in is now a real (track-derived) source with at least one observation.
    taxi_in_row = _row("taxi_in_s")
    assert "1 / pendiente" in taxi_in_row or "/ pendiente" in taxi_in_row

    # interdeparture fixture has two identical values (stddev 0): a degenerate
    # pre-sample. It must read pendiente/insuficiente, never "2 / 0" suficiente.
    inter_row = _row("interdeparture_request_s")
    assert "pendiente" in inter_row
    assert "insuficiente" in inter_row
    assert "/ 0" not in inter_row

    # Honesty guard across the whole table: no numeric row may read a required-n
    # of 0 nor be reported suficiente off a degenerate/empty pre-sample.
    for line in summary.splitlines():
        if not line.startswith("| ") or line.startswith("| Variable"):
            continue
        assert " / 0 |" not in line
