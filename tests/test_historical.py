"""Tests for the historical OpenSky collector, exercised fully offline.

No real network calls and no real delays are made: ``fetch_flights`` /
``collect_historical`` receive an injected fake opener that returns the
committed fixture bytes (or raises URLError/HTTPError), and ``sleep`` is
injected as a no-op so the day-paged, rate-limit-backoff logic runs instantly.

The fixtures under ``tests/fixtures/`` (``opensky_flights_departure_sample.json``,
``opensky_flights_arrival_sample.json``, ``opensky_tracks_sample.json``) are
SYNTHETIC, hand-built to the real OpenSky ``/flights/*`` and ``/tracks/all``
shapes for SKRG. They are NOT live OpenSky data; live historical collection is
a documented manual step for a networked host with OPENSKY credentials.
"""

from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path
from typing import Any

import pytest

from skrg_ops.config import (
    AirportConfig,
    BoundingBox,
    Config,
    RunwayConfig,
    SeparationConfig,
    SimulationConfig,
    TaxiTimeConfig,
    Threshold,
)
from skrg_ops.historical import (
    MAX_WINDOW_SECONDS,
    HistoricalFlight,
    build_flights_url,
    build_track_url,
    collect_historical,
    fetch_flights,
    parse_flights,
    parse_track,
)
from skrg_ops.opensky import OpenSkyError
from skrg_ops.storage import Storage

FIXTURES = Path(__file__).resolve().parent / "fixtures"
DEPARTURES_FIXTURE = FIXTURES / "opensky_flights_departure_sample.json"
ARRIVALS_FIXTURE = FIXTURES / "opensky_flights_arrival_sample.json"
TRACKS_ARRIVAL_FIXTURE = FIXTURES / "opensky_tracks_arrival_sample.json"

# A two-day UTC-aligned range (begin at 1700000000 is 2023-11-14 22:13:20 UTC;
# using midnight-aligned values keeps the per-day paging easy to reason about).
DAY = 24 * 3600
BEGIN = 1699920000  # 2023-11-14 00:00:00 UTC
END = BEGIN + 2 * DAY  # two full days


def _skrg_config() -> Config:
    return Config(
        airport=AirportConfig(icao="SKRG", lat=6.1645, lon=-75.4231, elevation_m=2142),
        bounding_box=BoundingBox(lamin=5.95, lamax=6.40, lomin=-75.65, lomax=-75.20),
        runway=RunwayConfig(
            name="01/19",
            thresholds={
                "01": Threshold(name="01", lat=6.1545, lon=-75.4280),
                "19": Threshold(name="19", lat=6.1745, lon=-75.4182),
            },
            gates=[],
        ),
        separation=SeparationConfig(min_temporal_seconds=60, min_geometric_m=3000),
        simulation=SimulationConfig(
            num_runways=[1, 2],
            taxi_time_s=TaxiTimeConfig(default=300, min=120, max=600),
        ),
    )


class _FakeResponse(io.BytesIO):
    """A minimal context-manager HTTP response returning fixed bytes."""

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _fixture_opener(payload_bytes: bytes) -> Any:
    """Return an opener that answers every request with *payload_bytes*."""
    calls: list[str] = []

    def opener(request: Any, timeout: float | None = None) -> _FakeResponse:
        calls.append(request.full_url)
        return _FakeResponse(payload_bytes)

    opener.calls = calls  # type: ignore[attr-defined]
    return opener


def _kind_aware_opener() -> Any:
    """Return an opener that serves the departure or arrival fixture by URL."""
    calls: list[str] = []
    departures = DEPARTURES_FIXTURE.read_bytes()
    arrivals = ARRIVALS_FIXTURE.read_bytes()

    def opener(request: Any, timeout: float | None = None) -> _FakeResponse:
        url = request.full_url
        calls.append(url)
        if "/flights/departure" in url:
            return _FakeResponse(departures)
        if "/flights/arrival" in url:
            return _FakeResponse(arrivals)
        raise AssertionError(f"unexpected URL {url}")

    opener.calls = calls  # type: ignore[attr-defined]
    return opener


def test_parse_flights_maps_departure_fields() -> None:
    payload = json.loads(DEPARTURES_FIXTURE.read_text(encoding="utf-8"))
    flights = parse_flights(payload, "departure")

    assert len(flights) == 3
    assert all(isinstance(f, HistoricalFlight) for f in flights)
    assert all(f.op_type == "departure" for f in flights)

    first = flights[0]
    assert first.icao24 == "0a1b2c"
    assert first.callsign == "AVA123"  # whitespace trimmed
    assert first.first_seen == 1700000000
    assert first.last_seen == 1700003600
    assert first.est_departure_airport == "SKRG"
    assert first.est_arrival_airport == "SKBO"
    assert first.est_departure_airport_horiz_distance == 1200
    assert first.arrival_airport_candidates_count == 2

    # Optional fields tolerate nulls.
    sparse = flights[2]
    assert sparse.callsign is None
    assert sparse.est_arrival_airport is None
    assert sparse.est_departure_airport_vert_distance is None


def test_parse_flights_maps_arrival_fields() -> None:
    payload = json.loads(ARRIVALS_FIXTURE.read_text(encoding="utf-8"))
    flights = parse_flights(payload, "arrival")

    assert len(flights) == 2
    assert all(f.op_type == "arrival" for f in flights)
    assert flights[0].est_arrival_airport == "SKRG"
    assert flights[0].callsign == "AVA987"


def test_parse_flights_handles_null_payload() -> None:
    assert parse_flights(None, "departure") == []


def test_parse_track_maps_waypoints() -> None:
    payload = json.loads(TRACKS_ARRIVAL_FIXTURE.read_text(encoding="utf-8"))
    track = parse_track(payload)
    assert track is not None
    assert track.icao24 == "c0ffe3"
    assert track.start_time == 1700050000
    assert track.end_time == 1700050560
    assert track.callsign == "LAN305"
    assert len(track.path) == 7
    # First waypoint is airborne, the third is the on-ground touchdown.
    assert track.path[0].on_ground is False
    assert track.path[2].on_ground is True
    assert track.path[2].time == 1700050200
    assert track.path[2].latitude == 6.1803


def test_parse_track_handles_null_payload() -> None:
    assert parse_track(None) is None


def test_parse_track_rejects_malformed_shape() -> None:
    with pytest.raises(OpenSkyError):
        parse_track([1, 2, 3])
    with pytest.raises(OpenSkyError):
        parse_track({"icao24": "x", "path": [[1, 2.0]]})  # waypoint too short


def test_build_url_helpers() -> None:
    url = build_flights_url("departure", "SKRG", BEGIN, END)
    assert "/flights/departure?" in url
    assert "airport=SKRG" in url
    assert f"begin={BEGIN}" in url
    assert f"end={END}" in url

    track_url = build_track_url("0a1b2c", 1700000000)
    assert "/tracks/all?" in track_url
    assert "icao24=0a1b2c" in track_url
    assert "time=1700000000" in track_url


def test_fetch_flights_uses_injected_opener_without_network() -> None:
    opener = _fixture_opener(DEPARTURES_FIXTURE.read_bytes())
    flights = fetch_flights("departure", "SKRG", BEGIN, BEGIN + DAY, opener=opener)

    assert len(flights) == 3
    requested = opener.calls[0]  # type: ignore[attr-defined]
    assert "/flights/departure?" in requested
    assert "airport=SKRG" in requested


def test_fetch_flights_raises_on_window_over_seven_days() -> None:
    opener = _fixture_opener(DEPARTURES_FIXTURE.read_bytes())
    with pytest.raises(OpenSkyError) as excinfo:
        fetch_flights("departure", "SKRG", BEGIN, BEGIN + MAX_WINDOW_SECONDS + 1, opener=opener)
    assert "7 days" in str(excinfo.value)


def test_fetch_flights_raises_opensky_error_on_urlerror() -> None:
    def failing_opener(request: Any, timeout: float | None = None) -> Any:
        raise urllib.error.URLError("no route to host")

    with pytest.raises(OpenSkyError) as excinfo:
        fetch_flights("departure", "SKRG", BEGIN, BEGIN + DAY, opener=failing_opener)
    message = str(excinfo.value)
    assert "OpenSky" in message
    assert "network" in message.lower()


def test_fetch_flights_raises_on_http_429_mentions_rate_limiting() -> None:
    def http_error_opener(request: Any, timeout: float | None = None) -> Any:
        raise urllib.error.HTTPError(
            url=request.full_url, code=429, msg="Too Many Requests", hdrs=None, fp=None
        )

    with pytest.raises(OpenSkyError) as excinfo:
        fetch_flights("departure", "SKRG", BEGIN, BEGIN + DAY, opener=http_error_opener)
    message = str(excinfo.value)
    assert "429" in message
    assert "rate limit" in message.lower()


def test_collect_historical_pages_days_persists_and_is_resumable(tmp_path: Path) -> None:
    config = _skrg_config()
    opener = _kind_aware_opener()

    with Storage(tmp_path / "ops.db") as store:
        inserted = collect_historical(
            config,
            BEGIN,
            END,
            opener=opener,
            store=store,
            sleep=lambda *_: None,
            now=lambda: 1700000001.0,
        )

        # Two kinds x two days => four fetches.
        assert len(opener.calls) == 4  # type: ignore[attr-defined]
        # 3 departures + 2 arrivals per day, two days, no duplicate icao24/window.
        assert inserted == store.count("historical_flights")
        assert store.count("historical_flights") > 0
        assert store.count("collection_progress") == 4
        assert store.is_window_complete("departure", "SKRG", BEGIN, BEGIN + DAY)

        first_total = store.count("historical_flights")

        # Second run over the same range: everything is already complete, so no
        # new fetches and no duplicate rows (resumable + incremental).
        opener.calls.clear()  # type: ignore[attr-defined]
        again = collect_historical(
            config,
            BEGIN,
            END,
            opener=opener,
            store=store,
            sleep=lambda *_: None,
            now=lambda: 1700000002.0,
        )
        assert again == 0
        assert len(opener.calls) == 0  # type: ignore[attr-defined]
        assert store.count("historical_flights") == first_total


def test_collect_historical_requires_store() -> None:
    config = _skrg_config()
    with pytest.raises(OpenSkyError):
        collect_historical(config, BEGIN, END, sleep=lambda *_: None)


def test_collect_historical_retries_on_rate_limit_then_succeeds(tmp_path: Path) -> None:
    config = _skrg_config()
    departures = DEPARTURES_FIXTURE.read_bytes()
    arrivals = ARRIVALS_FIXTURE.read_bytes()
    state = {"first_429_done": False}

    def opener(request: Any, timeout: float | None = None) -> Any:
        url = request.full_url
        if not state["first_429_done"]:
            state["first_429_done"] = True
            raise urllib.error.HTTPError(
                url=url, code=429, msg="Too Many Requests", hdrs=None, fp=None
            )
        if "/flights/departure" in url:
            return _FakeResponse(departures)
        return _FakeResponse(arrivals)

    sleeps: list[float] = []
    with Storage(tmp_path / "ops.db") as store:
        inserted = collect_historical(
            config,
            BEGIN,
            BEGIN + DAY,
            opener=opener,
            store=store,
            sleep=lambda s: sleeps.append(s),
            now=lambda: 1700000001.0,
        )
    # One 429 was retried and then succeeded; data was still persisted.
    assert inserted > 0
    assert any(s > 0 for s in sleeps)
