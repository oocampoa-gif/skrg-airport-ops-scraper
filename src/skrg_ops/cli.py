"""Command-line interface for the SKRG ops scraper.

Exposes the whole pipeline as argparse subcommands, runnable as
``python3 -m skrg_ops <command>`` or via the ``skrg-ops`` console entry point:

* ``geometry``        - print derived runway/gate distances from ``config.yaml``.
* ``collect-opensky`` - fetch ADS-B state vectors around SKRG and store them.
* ``derive-metrics``  - detect operations and compute separation / utilization /
  wait times, then store them and export CSV.
* ``collect-delays``  - run a chosen delay source and store the delays.
* ``demo``            - run the full pipeline offline from committed fixtures,
  producing ``data/skrg_ops.db`` and CSV exports so a reviewer can see
  everything with no network.

Every network-touching subcommand degrades gracefully: when the sandbox (or a
Cloudflare block) prevents a fetch, it prints a clear, actionable message and
returns a non-zero exit code instead of raising a traceback.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__
from .config import Config, load_config
from .delays import DelaySourceError, OpenSkyDerivedDelaySource, SampleDelaySource, get_delay_source
from .geometry import distances_from_config
from .metrics import (
    ARRIVAL,
    DEPARTURE,
    UtilizationScenario,
    detect_operations,
    geometric_separations,
    is_geometric_violation,
    runway_utilization,
    temporal_separations,
    wait_times,
)
from .opensky import OpenSkyError, StateVector, collect, parse_states
from .storage import Storage


@dataclass
class MetricsSummary:
    """Result of a metrics run, used to print a short human-readable summary."""

    operations: int
    departures: int
    arrivals: int
    separations: int
    geometric_separations: int
    geometric_violations: int
    wait_times: int
    window_seconds: float
    utilization: dict[int, UtilizationScenario]
    sample_taxi_out_s: float | None = None
    min_separation_s: float | None = None
    min_geometric_m: float | None = None
    max_wait_s: float | None = None
    exports: list[str] = field(default_factory=list)


DEFAULT_CONFIG_PATH = "config.yaml"
DEFAULT_DB_PATH = "data/skrg_ops.db"
DEFAULT_EXPORT_DIR = "data"

# Committed OpenSky single-snapshot fixture (one sample per aircraft). Used by
# `derive-metrics --from-fixture` as a stand-in for stored live snapshots.
_OPENSKY_FIXTURE = (
    Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "opensky_states_sample.json"
)

# Committed synthetic multi-sample trajectory fixture used by the offline demo.
# A single OpenSky snapshot has only one sample per aircraft and so cannot show
# the on_ground transitions that operation detection needs; this fixture carries
# time-ordered trajectories that produce real departures, arrivals, taxi-out,
# separations, and non-zero runway utilization. See its "_comment".
_DEMO_TRACK_FIXTURE = (
    Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "opensky_demo_track.json"
)


def _load_config(path: str) -> Config:
    return load_config(path)


def _load_fixture_states(path: Path) -> list[StateVector]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return parse_states(payload)


def _observation_window_seconds(states: list[StateVector]) -> float:
    """Span (seconds) covered by the samples; falls back to one hour."""
    times = [s.time_position for s in states if s.time_position is not None]
    if len(times) >= 2:
        span = float(max(times) - min(times))
        if span > 0:
            return span
    return 3600.0


def cmd_geometry(args: argparse.Namespace) -> int:
    config = _load_config(args.config)
    distances = distances_from_config(config)
    if not distances:
        print("No distances could be derived; check runway thresholds in the config.")
        return 0
    print(f"Derived distances for {config.airport.icao} (meters):")
    for key in sorted(distances):
        print(f"  {key}: {distances[key]:.1f}")
    return 0


def cmd_collect_opensky(args: argparse.Namespace) -> int:
    config = _load_config(args.config)
    try:
        states = collect(config)
    except OpenSkyError as exc:
        print(f"Could not collect from OpenSky: {exc}")
        print("Tip: run 'python3 -m skrg_ops demo' to see the pipeline offline.")
        return 1

    with Storage(args.db) as store:
        store.create_schema()
        inserted = store.insert_state_vectors(states, ingest_ts=int(time.time()))
    print(f"Stored {inserted} state vector(s) into {args.db}.")
    return 0


def _run_metrics(
    config: Config,
    states: list[StateVector],
    db_path: str,
    export_dir: str,
) -> MetricsSummary:
    """Detect operations and metrics, persist them, export CSV; return a summary."""
    operations = detect_operations(states, config)
    window = _observation_window_seconds(states)
    utilization = runway_utilization(
        operations,
        window_seconds=window,
        num_runways=config.simulation.num_runways,
    )
    waits = wait_times(operations, config.separation.min_temporal_seconds)

    export_root = Path(export_dir)
    exports: list[str] = []
    with Storage(db_path) as store:
        store.create_schema()
        op_ids = store.insert_operations(operations)
        # Attach storage row ids so separations reference real operation rows.
        for op, op_id in zip(operations, op_ids, strict=False):
            object.__setattr__(op, "_op_id", op_id)
        temporal = temporal_separations(operations, config.separation.min_temporal_seconds)
        geometric = geometric_separations(operations, config.separation.min_geometric_m)
        # Both temporal and geometric separation rows share the separations
        # table (distinguished by the `kind` column), so the geometric-
        # separation indicator is persisted and exported like the temporal one.
        store.insert_separations(temporal)
        store.insert_separations(geometric)

        for table in ("operations", "separations"):
            out_path = export_root / f"{table}.csv"
            store.export_csv(table, out_path)
            exports.append(str(out_path))

    departures = sum(1 for op in operations if op.op_type == DEPARTURE)
    arrivals = sum(1 for op in operations if op.op_type == ARRIVAL)
    taxi_values = [op.taxi_out_s for op in operations if op.taxi_out_s is not None]
    sample_taxi_out = taxi_values[0] if taxi_values else None
    min_separation = min(
        (s.delta_seconds for s in temporal if s.delta_seconds is not None), default=None
    )
    geo_distances = [s.delta_meters for s in geometric if s.delta_meters is not None]
    min_geometric = min(geo_distances, default=None)
    geometric_violations = sum(
        1 for s in geometric if is_geometric_violation(s, config.separation.min_geometric_m)
    )
    max_wait = max((w.wait_seconds for w in waits), default=None)

    return MetricsSummary(
        operations=len(operations),
        departures=departures,
        arrivals=arrivals,
        separations=len(temporal),
        geometric_separations=len(geometric),
        geometric_violations=geometric_violations,
        wait_times=len(waits),
        window_seconds=window,
        utilization=utilization,
        sample_taxi_out_s=sample_taxi_out,
        min_separation_s=min_separation,
        min_geometric_m=min_geometric,
        max_wait_s=max_wait,
        exports=exports,
    )


def _print_metrics_summary(summary: MetricsSummary) -> None:
    print(
        f"Detected {summary.operations} operation(s) "
        f"({summary.departures} departure(s), {summary.arrivals} arrival(s)) over a "
        f"{summary.window_seconds:.0f}s window."
    )
    if summary.sample_taxi_out_s is not None:
        print(f"  Sample taxi-out time: {summary.sample_taxi_out_s:.0f}s.")
    if summary.min_separation_s is not None:
        print(
            f"Temporal separations: {summary.separations} "
            f"(minimum gap {summary.min_separation_s:.0f}s)."
        )
    else:
        print(f"Temporal separations: {summary.separations}.")
    if summary.geometric_separations:
        geo_min = (
            f"{summary.min_geometric_m:.0f}m" if summary.min_geometric_m is not None else "n/a"
        )
        print(
            f"Geometric separations: {summary.geometric_separations} "
            f"(minimum distance {geo_min}; "
            f"{summary.geometric_violations} below the configured minimum)."
        )
    else:
        print("Geometric separations: 0.")
    if summary.max_wait_s is not None:
        print(
            f"Wait-time records: {summary.wait_times} "
            f"(maximum wait {summary.max_wait_s:.0f}s)."
        )
    else:
        print(f"Wait-time records: {summary.wait_times}.")
    for runways in sorted(summary.utilization):
        scenario = summary.utilization[runways]
        print(
            f"  {runways} runway(s): occupied "
            f"{scenario.occupied_fraction * 100:.1f}% of the window, "
            f"{scenario.operations_per_hour:.1f} ops/hour."
        )
    for path in summary.exports:
        print(f"  CSV export: {path}")


def cmd_derive_metrics(args: argparse.Namespace) -> int:
    config = _load_config(args.config)

    if args.from_fixture:
        states = _load_fixture_states(_OPENSKY_FIXTURE)
    else:
        with Storage(args.db) as store:
            store.create_schema()
            rows = store.fetch_all("state_vectors")
        states = [_row_to_state(row) for row in rows]
        if not states:
            print(
                "No stored state vectors found. Run 'collect-opensky' first, or "
                "pass --from-fixture to derive metrics from the committed sample."
            )
            return 1

    summary = _run_metrics(config, states, args.db, args.export_dir)
    _print_metrics_summary(summary)
    return 0


def _row_to_state(row: sqlite3.Row) -> StateVector:
    """Rebuild a StateVector from a stored ``state_vectors`` row."""
    return StateVector(
        icao24=row["icao24"],
        callsign=row["callsign"],
        origin_country=row["origin_country"],
        time_position=row["time_position"],
        last_contact=row["last_contact"],
        longitude=row["longitude"],
        latitude=row["latitude"],
        baro_altitude=row["baro_altitude"],
        on_ground=bool(row["on_ground"]),
        velocity=row["velocity"],
        true_track=row["true_track"],
        vertical_rate=row["vertical_rate"],
        geo_altitude=row["geo_altitude"],
        squawk=row["squawk"],
        spi=bool(row["spi"]),
        position_source=row["position_source"],
    )


def cmd_collect_delays(args: argparse.Namespace) -> int:
    config = _load_config(args.config)
    try:
        if args.source == OpenSkyDerivedDelaySource.name:
            operations, schedules = _opensky_delay_inputs(args, config)
            if not operations:
                print(
                    "No operations available to derive delays from. Run "
                    "'collect-opensky' then 'derive-metrics' to store operations, "
                    "or pass --from-fixture to use the committed demo trajectory."
                )
                return 1
            source = get_delay_source(args.source, operations=operations, schedules=schedules)
        else:
            source = get_delay_source(args.source)
    except ValueError as exc:
        print(f"Invalid delay source: {exc}")
        return 2

    try:
        records = source.fetch_delays(config)
    except DelaySourceError as exc:
        print(f"Could not collect delays from '{args.source}': {exc}")
        return 1

    with Storage(args.db) as store:
        store.create_schema()
        inserted = store.insert_delays(records)
        export_path = Path(args.export_dir) / "delays.csv"
        store.export_csv("delays", export_path)
    print(f"Stored {inserted} delay record(s) into {args.db}; exported {export_path}.")
    return 0


def _opensky_delay_inputs(
    args: argparse.Namespace, config: Config
) -> tuple[list, dict[str, int]]:
    """Build (operations, schedules) for the OpenSky-derived delay source.

    With ``--from-fixture`` the operations come from the committed multi-sample
    demo trajectory (the single-snapshot sample has one row per aircraft and
    cannot show the transitions detection needs). Otherwise they are rebuilt
    from the ``state_vectors`` stored by ``collect-opensky``.

    No real timetable is available offline, so a plausible scheduled roll-start
    is synthesised per departure as ``movement_start + nominal taxi time`` (the
    configured lower bound ``taxi_time_s.min``). A flight that taxied longer than
    nominal then shows a positive delay and one that taxied faster shows an
    early (on-time) record, so the source derives a non-degenerate mix instead
    of a single empty record. Arrivals, which have no movement-start, are left
    without a schedule (status ``unknown``).
    """
    if args.from_fixture:
        states = _load_fixture_states(_DEMO_TRACK_FIXTURE)
    else:
        with Storage(args.db) as store:
            store.create_schema()
            rows = store.fetch_all("state_vectors")
        states = [_row_to_state(row) for row in rows]

    operations = detect_operations(states, config)
    planned_taxi = config.simulation.taxi_time_s.min
    schedules: dict[str, int] = {}
    for op in operations:
        if op.op_type != DEPARTURE or op.movement_start_ts is None:
            continue
        flight_id = (op.callsign or "").strip() or op.icao24
        schedules[flight_id] = int(op.movement_start_ts + planned_taxi)
    return operations, schedules


def cmd_demo(args: argparse.Namespace) -> int:
    """Run the full pipeline offline from committed fixtures."""
    config = _load_config(args.config)
    db_path = args.db
    export_dir = args.export_dir

    print(f"SKRG ops demo (offline) for {config.airport.icao}")

    distances = distances_from_config(config)
    print("Runway geometry (meters):")
    for key in sorted(distances):
        print(f"  {key}: {distances[key]:.1f}")

    states = _load_fixture_states(_DEMO_TRACK_FIXTURE)
    state_window = int(time.time())
    with Storage(db_path) as store:
        store.create_schema()
        stored = store.insert_state_vectors(states, ingest_ts=state_window)
        store.export_csv("state_vectors", Path(export_dir) / "state_vectors.csv")
    print(f"Stored {stored} synthetic trajectory state vector(s).")

    summary = _run_metrics(config, states, db_path, export_dir)
    _print_metrics_summary(summary)

    delay_source = SampleDelaySource()
    delays = delay_source.fetch_delays(config)
    with Storage(db_path) as store:
        store.create_schema()
        inserted = store.insert_delays(delays)
        store.export_csv("delays", Path(export_dir) / "delays.csv")
    reported = [d.delay_minutes for d in delays if d.delay_minutes is not None]
    avg_delay = sum(reported) / len(reported) if reported else 0.0
    print(
        f"Stored {inserted} sample delay record(s); average delay "
        f"{avg_delay:.1f} min across {len(reported)} reported flight(s)."
    )

    print(f"Done. SQLite database: {db_path}; CSV exports in {export_dir}/.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="skrg-ops",
        description=(
            "Collect SKRG (Jose Maria Cordova) airport operational data and derive "
            "the indicators that feed a runway simulation."
        ),
    )
    parser.add_argument("--version", action="version", version=f"skrg-ops {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add_common(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--config", default=DEFAULT_CONFIG_PATH, help="path to config.yaml")
        sub.add_argument("--db", default=DEFAULT_DB_PATH, help="path to the SQLite database")
        sub.add_argument(
            "--export-dir", default=DEFAULT_EXPORT_DIR, help="directory for CSV exports"
        )

    geometry = subparsers.add_parser(
        "geometry", help="print derived runway/gate distances from config.yaml"
    )
    geometry.add_argument("--config", default=DEFAULT_CONFIG_PATH, help="path to config.yaml")
    geometry.set_defaults(func=cmd_geometry)

    opensky = subparsers.add_parser(
        "collect-opensky", help="fetch and store ADS-B state vectors around SKRG"
    )
    add_common(opensky)
    opensky.set_defaults(func=cmd_collect_opensky)

    metrics = subparsers.add_parser(
        "derive-metrics",
        help="detect operations and compute separation/utilization/wait times",
    )
    add_common(metrics)
    metrics.add_argument(
        "--from-fixture",
        action="store_true",
        help="derive from the committed OpenSky sample instead of the stored vectors",
    )
    metrics.set_defaults(func=cmd_derive_metrics)

    delays = subparsers.add_parser(
        "collect-delays", help="collect flight delays from a chosen source"
    )
    add_common(delays)
    delays.add_argument(
        "--source",
        choices=["flightaware", "opensky", "sample"],
        default="sample",
        help="delay source to use (default: sample, fully offline)",
    )
    delays.add_argument(
        "--from-fixture",
        action="store_true",
        help=(
            "for --source opensky: derive delays from the committed demo "
            "trajectory instead of the stored state vectors"
        ),
    )
    delays.set_defaults(func=cmd_collect_delays)

    demo = subparsers.add_parser(
        "demo", help="run the full pipeline offline from committed fixtures"
    )
    add_common(demo)
    demo.set_defaults(func=cmd_demo)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    func = args.func
    return int(func(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
