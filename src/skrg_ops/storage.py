"""SQLite + CSV storage for collected state vectors and derived metrics.

Uses only the Python standard library (:mod:`sqlite3` and :mod:`csv`). The
schema is shaped so the later features fit without migration:

* ``state_vectors``       - raw ADS-B samples from OpenSky (FEAT-002).
* ``historical_flights``  - raw flights from the OpenSky historical endpoints
  (FEAT-002); ``INSERT OR IGNORE`` keeps collection idempotent/resumable.
* ``collection_progress`` - per ``(kind, airport, window)`` completion markers
  so day-paged historical collection resumes without re-fetching (FEAT-002).
* ``operations``   - derived departures/arrivals with taxi-out (FEAT-003).
* ``separations``  - temporal gaps between consecutive operations (FEAT-003).
* ``delays``       - delay records from the decoupled delay sources (FEAT-004).
* ``observations`` - per-variable derived randomness samples (FEAT-003).
* ``sample_size``  - required-vs-collected sample size per variable (FEAT-003).

All inserts use parameterized SQL (no string interpolation), so values such as
callsigns containing quotes are handled safely.
"""

from __future__ import annotations

import csv
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .historical import HistoricalFlight
from .opensky import StateVector

if TYPE_CHECKING:
    from .samples import Observation, SampleSizeReport

__all__ = [
    "Operation",
    "Separation",
    "DelayRecord",
    "Storage",
]


@dataclass(frozen=True)
class Operation:
    """A derived runway operation (one departure or arrival)."""

    icao24: str
    callsign: str | None
    op_type: str  # "departure" or "arrival"
    movement_start_ts: int | None
    takeoff_or_touchdown_ts: int | None
    taxi_out_s: float | None
    runway: str | None


@dataclass(frozen=True)
class Separation:
    """A separation between two consecutive operations.

    ``kind`` distinguishes the two indicators the simulation needs:

    * ``"temporal"`` - gap in seconds (``delta_seconds`` set, ``delta_meters``
      ``None``).
    * ``"geometric"`` - great-circle distance in meters between the two
      operations' runway-event positions (``delta_meters`` set, ``delta_seconds``
      ``None``).
    """

    prev_op_id: int
    next_op_id: int
    delta_seconds: float | None
    op_type: str
    delta_meters: float | None = None
    kind: str = "temporal"


@dataclass(frozen=True)
class DelayRecord:
    """A delay record from a delay source (FlightAware / OpenSky-derived / sample)."""

    flight_id: str
    scheduled_ts: int | None
    actual_ts: int | None
    delay_minutes: float | None
    source: str
    status: str | None
    op_type: str | None = None


_SCHEMA = """
CREATE TABLE IF NOT EXISTS state_vectors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    icao24 TEXT NOT NULL,
    callsign TEXT,
    origin_country TEXT,
    time_position INTEGER,
    last_contact INTEGER,
    longitude REAL,
    latitude REAL,
    baro_altitude REAL,
    on_ground INTEGER NOT NULL,
    velocity REAL,
    true_track REAL,
    vertical_rate REAL,
    geo_altitude REAL,
    squawk TEXT,
    spi INTEGER NOT NULL,
    position_source INTEGER,
    ingest_ts INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS historical_flights (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    icao24 TEXT NOT NULL,
    callsign TEXT,
    op_type TEXT NOT NULL,
    first_seen INTEGER,
    last_seen INTEGER,
    est_departure_airport TEXT,
    est_arrival_airport TEXT,
    est_departure_horiz_distance REAL,
    est_arrival_horiz_distance REAL,
    airport TEXT,
    ingest_ts INTEGER NOT NULL,
    UNIQUE (icao24, first_seen, last_seen, op_type)
);

CREATE TABLE IF NOT EXISTS collection_progress (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    airport TEXT NOT NULL,
    window_begin INTEGER NOT NULL,
    window_end INTEGER NOT NULL,
    flights_fetched INTEGER,
    completed_ts INTEGER,
    UNIQUE (kind, airport, window_begin, window_end)
);

CREATE TABLE IF NOT EXISTS operations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    icao24 TEXT NOT NULL,
    callsign TEXT,
    op_type TEXT NOT NULL,
    movement_start_ts INTEGER,
    takeoff_or_touchdown_ts INTEGER,
    taxi_out_s REAL,
    runway TEXT
);

CREATE TABLE IF NOT EXISTS separations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    prev_op_id INTEGER NOT NULL,
    next_op_id INTEGER NOT NULL,
    kind TEXT NOT NULL DEFAULT 'temporal',
    delta_seconds REAL,
    delta_meters REAL,
    op_type TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS delays (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    flight_id TEXT NOT NULL,
    scheduled_ts INTEGER,
    actual_ts INTEGER,
    delay_minutes REAL,
    source TEXT NOT NULL,
    status TEXT,
    op_type TEXT
);

CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    variable TEXT NOT NULL,
    value REAL,
    unit TEXT NOT NULL,
    source TEXT NOT NULL,
    category TEXT,
    flight_id TEXT,
    ts INTEGER
);

CREATE TABLE IF NOT EXISTS sample_size (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    variable TEXT NOT NULL,
    n_required INTEGER,
    n_collected INTEGER,
    sufficient INTEGER,
    confidence REAL,
    error REAL,
    computed_ts INTEGER
);
"""

_TABLES = (
    "state_vectors",
    "historical_flights",
    "collection_progress",
    "operations",
    "separations",
    "delays",
    "observations",
    "sample_size",
)


class Storage:
    """A SQLite-backed store for collected data and derived metrics.

    Use as a context manager (``with Storage(path) as store: ...``) or close
    explicitly with :meth:`close`.
    """

    def __init__(self, path: str | Path = "data/skrg_ops.db") -> None:
        self.path = Path(path)
        if self.path.parent and str(self.path.parent) not in ("", "."):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(str(self.path))
        self.connection.row_factory = sqlite3.Row

    def __enter__(self) -> Storage:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self.connection.close()

    def create_schema(self) -> None:
        """Create all tables if they do not already exist (idempotent)."""
        self.connection.executescript(_SCHEMA)
        self.connection.commit()

    def insert_state_vectors(self, vectors: Iterable[StateVector], ingest_ts: int) -> int:
        """Insert state vectors stamped with *ingest_ts*; return the row count."""
        rows = [
            (
                v.icao24,
                v.callsign,
                v.origin_country,
                v.time_position,
                v.last_contact,
                v.longitude,
                v.latitude,
                v.baro_altitude,
                int(v.on_ground),
                v.velocity,
                v.true_track,
                v.vertical_rate,
                v.geo_altitude,
                v.squawk,
                int(v.spi),
                v.position_source,
                ingest_ts,
            )
            for v in vectors
        ]
        self.connection.executemany(
            """
            INSERT INTO state_vectors (
                icao24, callsign, origin_country, time_position, last_contact,
                longitude, latitude, baro_altitude, on_ground, velocity,
                true_track, vertical_rate, geo_altitude, squawk, spi,
                position_source, ingest_ts
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        self.connection.commit()
        return len(rows)

    def insert_historical_flights(
        self, flights: Iterable[HistoricalFlight], ingest_ts: int
    ) -> int:
        """Insert historical flights idempotently; return newly inserted rows.

        Uses ``INSERT OR IGNORE`` against the UNIQUE
        ``(icao24, first_seen, last_seen, op_type)`` constraint so re-fetching a
        day never duplicates rows. The returned count is the number of rows that
        were actually added (already-present rows are skipped).
        """
        cursor = self.connection.cursor()
        before = self._total_changes()
        for flight in flights:
            cursor.execute(
                """
                INSERT OR IGNORE INTO historical_flights (
                    icao24, callsign, op_type, first_seen, last_seen,
                    est_departure_airport, est_arrival_airport,
                    est_departure_horiz_distance, est_arrival_horiz_distance,
                    airport, ingest_ts
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    flight.icao24,
                    flight.callsign,
                    flight.op_type,
                    flight.first_seen,
                    flight.last_seen,
                    flight.est_departure_airport,
                    flight.est_arrival_airport,
                    flight.est_departure_airport_horiz_distance,
                    flight.est_arrival_airport_horiz_distance,
                    flight.est_departure_airport
                    if flight.op_type == "departure"
                    else flight.est_arrival_airport,
                    ingest_ts,
                ),
            )
        self.connection.commit()
        return self._total_changes() - before

    def mark_window_complete(
        self,
        kind: str,
        airport: str,
        begin: int,
        end: int,
        flights_fetched: int,
        completed_ts: int,
    ) -> None:
        """Record a ``(kind, airport, begin, end)`` collection window as done.

        Idempotent: re-marking an already-complete window is ignored via the
        UNIQUE ``(kind, airport, window_begin, window_end)`` constraint.
        """
        self.connection.execute(
            """
            INSERT OR IGNORE INTO collection_progress (
                kind, airport, window_begin, window_end,
                flights_fetched, completed_ts
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (kind, airport, begin, end, flights_fetched, completed_ts),
        )
        self.connection.commit()

    def is_window_complete(self, kind: str, airport: str, begin: int, end: int) -> bool:
        """Return whether a ``(kind, airport, begin, end)`` window was collected."""
        cursor = self.connection.execute(
            """
            SELECT 1 FROM collection_progress
            WHERE kind = ? AND airport = ? AND window_begin = ? AND window_end = ?
            LIMIT 1
            """,
            (kind, airport, begin, end),
        )
        return cursor.fetchone() is not None

    def _total_changes(self) -> int:
        """Return the connection's cumulative changed-row counter."""
        return int(self.connection.total_changes)

    def insert_operations(self, operations: Iterable[Operation]) -> list[int]:
        """Insert operations one by one; return their new row ids in order."""
        ids: list[int] = []
        cursor = self.connection.cursor()
        for op in operations:
            cursor.execute(
                """
                INSERT INTO operations (
                    icao24, callsign, op_type, movement_start_ts,
                    takeoff_or_touchdown_ts, taxi_out_s, runway
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    op.icao24,
                    op.callsign,
                    op.op_type,
                    op.movement_start_ts,
                    op.takeoff_or_touchdown_ts,
                    op.taxi_out_s,
                    op.runway,
                ),
            )
            ids.append(int(cursor.lastrowid or 0))
        self.connection.commit()
        return ids

    def insert_separations(self, separations: Iterable[Separation]) -> int:
        """Insert separation records; return the row count."""
        rows = [
            (s.prev_op_id, s.next_op_id, s.kind, s.delta_seconds, s.delta_meters, s.op_type)
            for s in separations
        ]
        self.connection.executemany(
            """
            INSERT INTO separations (
                prev_op_id, next_op_id, kind, delta_seconds, delta_meters, op_type
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        self.connection.commit()
        return len(rows)

    def insert_delays(self, delays: Iterable[DelayRecord]) -> int:
        """Insert delay records; return the row count."""
        rows = [
            (
                d.flight_id,
                d.scheduled_ts,
                d.actual_ts,
                d.delay_minutes,
                d.source,
                d.status,
                d.op_type,
            )
            for d in delays
        ]
        self.connection.executemany(
            """
            INSERT INTO delays (
                flight_id, scheduled_ts, actual_ts, delay_minutes, source, status, op_type
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        self.connection.commit()
        return len(rows)

    def insert_observations(self, observations: Iterable[Observation]) -> int:
        """Insert per-variable observations; return the row count.

        One row per :class:`~skrg_ops.samples.Observation`. ``value`` may be
        ``None`` for categorical rows (the label lives in ``category``).
        """
        rows = [
            (
                o.variable,
                o.value,
                o.unit,
                o.source,
                o.category,
                o.flight_id,
                o.ts,
            )
            for o in observations
        ]
        self.connection.executemany(
            """
            INSERT INTO observations (
                variable, value, unit, source, category, flight_id, ts
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        self.connection.commit()
        return len(rows)

    def insert_sample_size(
        self, reports: Iterable[SampleSizeReport], computed_ts: int
    ) -> int:
        """Insert sample-size reports stamped with *computed_ts*; return the count."""
        rows = [
            (
                r.variable,
                r.n_required,
                r.n_collected,
                int(r.sufficient),
                r.confidence,
                r.error,
                computed_ts,
            )
            for r in reports
        ]
        self.connection.executemany(
            """
            INSERT INTO sample_size (
                variable, n_required, n_collected, sufficient,
                confidence, error, computed_ts
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        self.connection.commit()
        return len(rows)

    def count(self, table: str) -> int:
        """Return the number of rows in *table* (validated against known tables)."""
        name = self._validate_table(table)
        cursor = self.connection.execute(f"SELECT COUNT(*) AS n FROM {name}")
        row = cursor.fetchone()
        return int(row["n"])

    def fetch_all(self, table: str) -> list[sqlite3.Row]:
        """Return all rows of *table* ordered by id."""
        name = self._validate_table(table)
        cursor = self.connection.execute(f"SELECT * FROM {name} ORDER BY id")
        return list(cursor.fetchall())

    def export_csv(self, table: str, path: str | Path) -> int:
        """Dump *table* to a CSV file at *path*; return the exported row count.

        The first CSV line is the column header. Returns the number of data rows.
        """
        name = self._validate_table(table)
        cursor = self.connection.execute(f"SELECT * FROM {name} ORDER BY id")
        columns = [description[0] for description in cursor.description]
        out_path = Path(path)
        if out_path.parent and str(out_path.parent) not in ("", "."):
            out_path.parent.mkdir(parents=True, exist_ok=True)
        count = 0
        with out_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(columns)
            for row in cursor:
                writer.writerow([row[column] for column in columns])
                count += 1
        return count

    @staticmethod
    def _validate_table(table: str) -> str:
        """Guard against SQL injection in table names (identifiers can't be bound)."""
        if table not in _TABLES:
            allowed = ", ".join(_TABLES)
            raise ValueError(f"unknown table {table!r}; expected one of: {allowed}")
        return table
