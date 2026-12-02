"""Historical OpenSky flight collector for SKRG (incremental and resumable).

The instantaneous ``/states/all`` collector in :mod:`skrg_ops.opensky` only
sees aircraft that happen to be in the bounding box at the moment of a snapshot.
To build a statistical sample across a full day (and several days) of SKRG
operations, this module uses the OpenSky *historical* REST endpoints instead:

* ``/flights/departure?airport=SKRG&begin=<epoch>&end=<epoch>``
* ``/flights/arrival?airport=SKRG&begin=<epoch>&end=<epoch>``
* ``/tracks/all?icao24=<id>&time=<epoch>`` (per-flight trajectory)

Like :mod:`skrg_ops.opensky`, this module uses only the Python standard library
(``urllib.request``) and isolates network access behind an injectable *opener*
so tests supply a fake that returns committed fixture bytes and make NO real
network calls. All failures are raised as :class:`skrg_ops.opensky.OpenSkyError`
with actionable guidance, never a bare traceback.

The ``/flights/*`` response is a JSON *list* of objects, each shaped like::

    {
        "icao24": "0a1b2c",
        "firstSeen": 1700000000,
        "estDepartureAirport": "SKRG",
        "lastSeen": 1700003600,
        "estArrivalAirport": "SKBO",
        "callsign": "AVA123  ",
        "estDepartureAirportHorizDistance": 1200,
        "estDepartureAirportVertDistance": 30,
        "estArrivalAirportHorizDistance": 900,
        "estArrivalAirportVertDistance": 20,
        "departureAirportCandidatesCount": 1,
        "arrivalAirportCandidatesCount": 1
    }

OpenSky caps each ``/flights/*`` request to a 7-day window, so multi-day
collection is paged one UTC day at a time. Each completed (kind, airport, day)
window is recorded in storage so a re-run resumes where it left off, and raw
flights are inserted with ``INSERT OR IGNORE`` so re-fetching a day never
duplicates rows.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

from .opensky import OpenSkyError

if TYPE_CHECKING:
    from .config import Config
    from .storage import Storage

__all__ = [
    "OPENSKY_DEPARTURES_URL",
    "OPENSKY_ARRIVALS_URL",
    "OPENSKY_TRACKS_URL",
    "DEFAULT_AIRPORT",
    "MAX_WINDOW_SECONDS",
    "HistoricalFlight",
    "Waypoint",
    "FlightTrack",
    "build_flights_url",
    "build_track_url",
    "parse_flights",
    "parse_track",
    "fetch_flights",
    "collect_historical",
]

OPENSKY_DEPARTURES_URL = "https://opensky-network.org/api/flights/departure"
"""OpenSky REST endpoint returning flights that departed from an airport."""

OPENSKY_ARRIVALS_URL = "https://opensky-network.org/api/flights/arrival"
"""OpenSky REST endpoint returning flights that arrived at an airport."""

OPENSKY_TRACKS_URL = "https://opensky-network.org/api/tracks/all"
"""OpenSky REST endpoint returning the trajectory of a single flight."""

DEFAULT_AIRPORT = "SKRG"
"""ICAO code of the airport whose history we collect by default."""

MAX_WINDOW_SECONDS = 7 * 24 * 3600
"""OpenSky caps each ``/flights/*`` request to a 7-day window (604800 s)."""

_DAY_SECONDS = 24 * 3600
_DEFAULT_TIMEOUT_S = 15.0
_DEFAULT_PAUSE_S = 3.0
_DEFAULT_MAX_RETRIES = 3
_DEFAULT_BACKOFF_S = 30.0

# An opener matches the ``urllib.request.urlopen`` call signature we rely on.
Opener = Callable[..., Any]


@dataclass(frozen=True)
class HistoricalFlight:
    """A single historical flight from an OpenSky ``/flights/*`` endpoint.

    Fields mirror the OpenSky ``/flights/departure`` and ``/flights/arrival``
    JSON object. Optional fields are ``None`` when OpenSky omits them. The
    derived :attr:`op_type` records which endpoint the record came from
    (``"departure"`` or ``"arrival"``) so downstream derivation knows the
    source without re-querying.
    """

    icao24: str
    first_seen: int | None
    est_departure_airport: str | None
    last_seen: int | None
    est_arrival_airport: str | None
    callsign: str | None
    est_departure_airport_horiz_distance: int | None
    est_departure_airport_vert_distance: int | None
    est_arrival_airport_horiz_distance: int | None
    est_arrival_airport_vert_distance: int | None
    departure_airport_candidates_count: int | None
    arrival_airport_candidates_count: int | None
    op_type: str


def _opt_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _opt_int(value: Any) -> int | None:
    if value is None:
        return None
    return int(value)


def _opt_float(value: Any) -> float | None:
    if value is None:
        return None
    return float(value)


def parse_flights(payload: Any, op_type: str) -> list[HistoricalFlight]:
    """Convert an OpenSky ``/flights/*`` payload into ``HistoricalFlight`` records.

    *payload* is the decoded JSON value, expected to be a list (OpenSky returns
    a bare JSON array of flight objects, or ``null``/empty when no flights
    match). *op_type* is ``"departure"`` or ``"arrival"`` and is stored on each
    record. Missing optional fields are tolerated and stored as ``None``.
    """
    if payload is None:
        return []
    if not isinstance(payload, list):
        raise OpenSkyError("OpenSky flights payload is not a list")

    flights: list[HistoricalFlight] = []
    for raw in payload:
        if not isinstance(raw, dict):
            raise OpenSkyError("OpenSky flight entry is not an object")
        flights.append(
            HistoricalFlight(
                icao24=str(raw.get("icao24")),
                first_seen=_opt_int(raw.get("firstSeen")),
                est_departure_airport=_opt_str(raw.get("estDepartureAirport")),
                last_seen=_opt_int(raw.get("lastSeen")),
                est_arrival_airport=_opt_str(raw.get("estArrivalAirport")),
                callsign=_opt_str(raw.get("callsign")),
                est_departure_airport_horiz_distance=_opt_int(
                    raw.get("estDepartureAirportHorizDistance")
                ),
                est_departure_airport_vert_distance=_opt_int(
                    raw.get("estDepartureAirportVertDistance")
                ),
                est_arrival_airport_horiz_distance=_opt_int(
                    raw.get("estArrivalAirportHorizDistance")
                ),
                est_arrival_airport_vert_distance=_opt_int(
                    raw.get("estArrivalAirportVertDistance")
                ),
                departure_airport_candidates_count=_opt_int(
                    raw.get("departureAirportCandidatesCount")
                ),
                arrival_airport_candidates_count=_opt_int(
                    raw.get("arrivalAirportCandidatesCount")
                ),
                op_type=op_type,
            )
        )
    return flights


@dataclass(frozen=True)
class Waypoint:
    """One waypoint of a ``/tracks/all`` trajectory (OpenSky ``Waypoint``).

    Mirrors the positional array OpenSky returns per waypoint::

        [time, latitude, longitude, baro_altitude, true_track, on_ground]

    Any positional / altitude field may be ``None`` when OpenSky omits it.
    """

    time: int
    latitude: float | None
    longitude: float | None
    baro_altitude: float | None
    true_track: float | None
    on_ground: bool


@dataclass(frozen=True)
class FlightTrack:
    """A single aircraft trajectory from the OpenSky ``/tracks/all`` endpoint.

    Fields mirror the OpenSky ``FlightTrack`` object: the transponder
    ``icao24``, the ``start_time`` / ``end_time`` epoch bounds, the ``callsign``
    (may be ``None``), and the ordered list of :class:`Waypoint` ``path``.
    """

    icao24: str
    start_time: int | None
    end_time: int | None
    callsign: str | None
    path: list[Waypoint]


def parse_track(payload: Any) -> FlightTrack | None:
    """Convert an OpenSky ``/tracks/all`` payload into a :class:`FlightTrack`.

    *payload* is the decoded JSON value. OpenSky returns a single object with
    ``icao24``, ``startTime``, ``endTime``, ``callsign`` and a ``path`` list of
    ``[time, latitude, longitude, baro_altitude, true_track, on_ground]``
    waypoint arrays, or ``null`` when no track exists. Returns ``None`` for a
    ``null`` payload; raises :class:`~skrg_ops.opensky.OpenSkyError` on a
    malformed shape (never a bare traceback).
    """
    if payload is None:
        return None
    if not isinstance(payload, dict):
        raise OpenSkyError("OpenSky track payload is not an object")

    raw_path = payload.get("path") or []
    if not isinstance(raw_path, list):
        raise OpenSkyError("OpenSky track 'path' is not a list")

    waypoints: list[Waypoint] = []
    for entry in raw_path:
        if not isinstance(entry, (list, tuple)) or len(entry) < 6:
            raise OpenSkyError("OpenSky track waypoint is not a 6-element array")
        ts = _opt_int(entry[0])
        if ts is None:
            # A waypoint with no time cannot anchor a duration; skip it.
            continue
        waypoints.append(
            Waypoint(
                time=ts,
                latitude=_opt_float(entry[1]),
                longitude=_opt_float(entry[2]),
                baro_altitude=_opt_float(entry[3]),
                true_track=_opt_float(entry[4]),
                on_ground=bool(entry[5]),
            )
        )

    return FlightTrack(
        icao24=str(payload.get("icao24")),
        start_time=_opt_int(payload.get("startTime")),
        end_time=_opt_int(payload.get("endTime")),
        callsign=_opt_str(payload.get("callsign")),
        path=waypoints,
    )


def build_flights_url(kind: str, airport: str, begin: int, end: int) -> str:
    """Build the ``/flights/departure`` or ``/flights/arrival`` query URL.

    *kind* is ``"departure"`` or ``"arrival"``; *airport* is the ICAO code
    (default caller passes ``"SKRG"``); *begin* and *end* are epoch seconds.
    """
    base = _flights_base_url(kind)
    query = urlencode({"airport": airport, "begin": begin, "end": end})
    return f"{base}?{query}"


def build_track_url(icao24: str, time: int) -> str:
    """Build the ``/tracks/all`` query URL for a single flight.

    *time* is any epoch second within the flight (``0`` for the live track).
    """
    query = urlencode({"icao24": icao24, "time": time})
    return f"{OPENSKY_TRACKS_URL}?{query}"


def _flights_base_url(kind: str) -> str:
    if kind == "departure":
        return OPENSKY_DEPARTURES_URL
    if kind == "arrival":
        return OPENSKY_ARRIVALS_URL
    raise OpenSkyError(f"unknown flight kind {kind!r}; expected 'departure' or 'arrival'")


def _resolve_credentials(
    credentials: tuple[str, str] | None,
) -> tuple[str, str] | None:
    if credentials is not None:
        return credentials
    username = os.environ.get("OPENSKY_USERNAME")
    password = os.environ.get("OPENSKY_PASSWORD")
    if username and password:
        return (username, password)
    return None


def _build_request(url: str, credentials: tuple[str, str] | None) -> urllib.request.Request:
    request = urllib.request.Request(url, headers={"User-Agent": "skrg-ops/0.1"})
    if credentials is not None:
        import base64

        token = base64.b64encode(f"{credentials[0]}:{credentials[1]}".encode()).decode("ascii")
        request.add_header("Authorization", f"Basic {token}")
    return request


class _RateLimitError(OpenSkyError):
    """Internal marker: an OpenSky failure that is retryable (HTTP 429)."""


def fetch_flights(
    kind: str,
    airport: str,
    begin: int,
    end: int,
    credentials: tuple[str, str] | None = None,
    opener: Opener | None = None,
    timeout: float = _DEFAULT_TIMEOUT_S,
) -> list[HistoricalFlight]:
    """Fetch and parse historical flights for a SINGLE window (<= 7 days).

    *kind* is ``"departure"`` or ``"arrival"``. Network access goes through
    *opener* (default :func:`urllib.request.urlopen`) so tests can inject a fake
    returning fixture bytes. Optional HTTP basic auth is read from *credentials*
    or the ``OPENSKY_USERNAME`` / ``OPENSKY_PASSWORD`` environment variables.

    Raises :class:`skrg_ops.opensky.OpenSkyError` (never a bare traceback) when
    the window exceeds OpenSky's 7-day cap, on any network error or timeout, or
    on a malformed response. On HTTP 429 the message explicitly mentions rate
    limiting and that the collector backs off and can be re-run to resume.
    """
    if end <= begin:
        raise OpenSkyError(f"invalid window: end ({end}) must be after begin ({begin})")
    if end - begin > MAX_WINDOW_SECONDS:
        raise OpenSkyError(
            f"OpenSky /flights/{kind} windows are capped at 7 days (604800 s); "
            f"requested window is {end - begin} s. Page the range one day at a "
            "time via collect_historical()."
        )

    if opener is None:
        opener = urllib.request.urlopen

    url = build_flights_url(kind, airport, begin, end)
    credentials = _resolve_credentials(credentials)
    request = _build_request(url, credentials)
    base = _flights_base_url(kind)

    try:
        with opener(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise _RateLimitError(
                f"OpenSky rate limited the request to {base} (HTTP 429). The "
                "collector will back off and retry; already-persisted days are "
                "kept, so you can re-run to resume. Authenticated accounts have "
                "a higher quota (set OPENSKY_USERNAME/OPENSKY_PASSWORD)."
            ) from exc
        raise OpenSkyError(
            f"OpenSky returned HTTP {exc.code} for {base}. If this is 401, check "
            "OPENSKY_USERNAME/OPENSKY_PASSWORD; anonymous access is heavily "
            "rate limited."
        ) from exc
    except urllib.error.URLError as exc:
        raise OpenSkyError(
            f"Could not reach OpenSky at {base} ({exc.reason}). Check your "
            "network connection; this sandbox has no outbound access, so run "
            "live collection on a networked host or supply committed fixtures "
            "for offline work."
        ) from exc
    except (TimeoutError, OSError) as exc:
        raise OpenSkyError(
            f"Network error contacting OpenSky at {base}: {exc}. Retry later or "
            "run offline against committed fixtures."
        ) from exc

    try:
        payload = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise OpenSkyError(f"OpenSky response from {base} was not valid JSON: {exc}") from exc

    return parse_flights(payload, kind)


def _day_windows(begin: int, end: int) -> list[tuple[int, int]]:
    """Split ``[begin, end)`` into consecutive per-UTC-day windows.

    Each window is at most one day long; the final window is clipped to *end*.
    """
    if end <= begin:
        return []
    windows: list[tuple[int, int]] = []
    start = begin
    while start < end:
        stop = min(start + _DAY_SECONDS, end)
        windows.append((start, stop))
        start = stop
    return windows


def collect_historical(
    config: Config,
    begin: int,
    end: int,
    kinds: tuple[str, ...] = ("departure", "arrival"),
    credentials: tuple[str, str] | None = None,
    opener: Opener | None = None,
    store: Storage | None = None,
    sleep: Callable[[float], Any] = time.sleep,
    now: Callable[[], float] = time.time,
    pause_s: float = _DEFAULT_PAUSE_S,
    max_retries: int = _DEFAULT_MAX_RETRIES,
    backoff_s: float = _DEFAULT_BACKOFF_S,
) -> int:
    """Collect historical flights over ``[begin, end)``, day-paged and resumable.

    The range is split into per-UTC-day windows. For each ``(kind, day)`` window
    the collector first checks storage: if the window is already marked complete
    (from a previous run), it is skipped so a re-run resumes without re-fetching.
    Otherwise it fetches via :func:`fetch_flights`, persists the raw flights with
    ``INSERT OR IGNORE`` (so no duplicate rows), and records the window complete.

    Between requests it pauses *pause_s* seconds to respect rate limits. When a
    request is rate limited (HTTP 429) it retries up to *max_retries* times with
    a longer *backoff_s* pause before surfacing the error; already-persisted days
    stay intact so a re-run resumes.

    *sleep* is injectable (default :func:`time.sleep`); tests pass a no-op so no
    real delays occur. Returns the number of newly inserted flight rows.

    Requires a *store*; raises :class:`~skrg_ops.opensky.OpenSkyError` if omitted
    so collection never silently discards data.
    """
    if store is None:
        raise OpenSkyError("collect_historical requires a storage backend (store=...)")

    airport = config.airport.icao
    store.create_schema()

    windows = _day_windows(begin, end)
    total_inserted = 0
    first_request = True

    for kind in kinds:
        for window_begin, window_end in windows:
            if store.is_window_complete(kind, airport, window_begin, window_end):
                continue

            if not first_request:
                sleep(pause_s)
            first_request = False

            flights = _fetch_with_backoff(
                kind,
                airport,
                window_begin,
                window_end,
                credentials=credentials,
                opener=opener,
                sleep=sleep,
                max_retries=max_retries,
                backoff_s=backoff_s,
            )

            ingest_ts = int(now())
            inserted = store.insert_historical_flights(flights, ingest_ts)
            total_inserted += inserted
            store.mark_window_complete(
                kind,
                airport,
                window_begin,
                window_end,
                flights_fetched=len(flights),
                completed_ts=ingest_ts,
            )

    return total_inserted


def _fetch_with_backoff(
    kind: str,
    airport: str,
    begin: int,
    end: int,
    credentials: tuple[str, str] | None,
    opener: Opener | None,
    sleep: Callable[[float], Any],
    max_retries: int,
    backoff_s: float,
) -> list[HistoricalFlight]:
    """Fetch a window, retrying on rate-limit errors with a longer backoff."""
    attempt = 0
    while True:
        try:
            return fetch_flights(
                kind,
                airport,
                begin,
                end,
                credentials=credentials,
                opener=opener,
            )
        except _RateLimitError:
            if attempt >= max_retries:
                raise
            attempt += 1
            sleep(backoff_s * attempt)
