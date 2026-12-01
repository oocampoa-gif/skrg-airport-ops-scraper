"""Tests for the decoupled delay-source abstraction."""

from __future__ import annotations

import urllib.error
from pathlib import Path

import pytest

from skrg_ops.config import load_config
from skrg_ops.delays import (
    DelaySourceError,
    FlightAwareSource,
    OpenSkyDerivedDelaySource,
    SampleDelaySource,
    get_delay_source,
)
from skrg_ops.storage import Operation

REPO_ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = REPO_ROOT / "config.yaml"
DELAYS_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "delays_sample.json"


@pytest.fixture()
def config():
    return load_config(CONFIG_PATH)


def test_get_delay_source_returns_correct_classes():
    assert isinstance(get_delay_source("flightaware"), FlightAwareSource)
    assert isinstance(get_delay_source("opensky", operations=[]), OpenSkyDerivedDelaySource)
    assert isinstance(get_delay_source("sample"), SampleDelaySource)


def test_get_delay_source_unknown_name_raises():
    with pytest.raises(ValueError, match="unknown delay source"):
        get_delay_source("aerodatabox")


def test_sample_source_parses_fixture(config):
    source = SampleDelaySource(DELAYS_FIXTURE)
    records = source.fetch_delays(config)
    assert len(records) == 4
    first = records[0]
    assert first.flight_id == "AVA9123"
    assert first.delay_minutes == 15.0
    assert first.op_type == "departure"
    assert first.source == "sample"
    # The cancelled flight has no actual time and a null delay.
    cancelled = records[-1]
    assert cancelled.flight_id == "AWE0010"
    assert cancelled.actual_ts is None
    assert cancelled.delay_minutes is None
    assert cancelled.status == "cancelled"


def test_sample_source_default_path_loads(config):
    records = SampleDelaySource().fetch_delays(config)
    assert len(records) == 4


def test_opensky_derived_computes_delay_minutes(config):
    operations = [
        Operation(
            icao24="abc123",
            callsign="AVA100 ",
            op_type="departure",
            movement_start_ts=1_700_000_000,
            takeoff_or_touchdown_ts=1_700_000_600,  # actual takeoff
            taxi_out_s=600.0,
            runway="01",
        ),
        Operation(
            icao24="def456",
            callsign="LAN200 ",
            op_type="arrival",
            movement_start_ts=None,
            takeoff_or_touchdown_ts=1_700_001_000,
            taxi_out_s=None,
            runway="19",
        ),
    ]
    schedules = {
        "AVA100": 1_700_000_000,  # 10 min early scheduled -> 10 min late
        "LAN200": 1_700_001_000,  # exactly on time
    }
    source = OpenSkyDerivedDelaySource(operations, schedules)
    records = source.fetch_delays(config)
    assert len(records) == 2

    ava = next(r for r in records if r.flight_id == "AVA100")
    assert ava.delay_minutes == 10.0
    assert ava.status == "delayed"
    assert ava.op_type == "departure"
    assert ava.source == "opensky"

    lan = next(r for r in records if r.flight_id == "LAN200")
    assert lan.delay_minutes == 0.0
    assert lan.status == "on_time"


def test_opensky_derived_without_schedule_yields_unknown(config):
    operations = [
        Operation(
            icao24="ghi789",
            callsign=None,
            op_type="departure",
            movement_start_ts=1_700_000_000,
            takeoff_or_touchdown_ts=1_700_000_600,
            taxi_out_s=600.0,
            runway="01",
        )
    ]
    records = OpenSkyDerivedDelaySource(operations).fetch_delays(config)
    assert len(records) == 1
    assert records[0].flight_id == "ghi789"  # falls back to icao24
    assert records[0].delay_minutes is None
    assert records[0].status == "unknown"


def _failing_opener(*_args, **_kwargs):
    raise urllib.error.URLError("sandbox has no network")


def test_flightaware_failing_opener_raises_cloudflare_error(config):
    source = FlightAwareSource(opener=_failing_opener)
    with pytest.raises(DelaySourceError) as excinfo:
        source.fetch_delays(config)
    assert "Cloudflare" in str(excinfo.value)


class _FakeCloudflareResponse:
    status = 403

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return b"<html><title>Just a moment...</title>cloudflare</html>"


def test_flightaware_cloudflare_challenge_raises(config):
    def opener(*_args, **_kwargs):
        return _FakeCloudflareResponse()

    source = FlightAwareSource(opener=opener)
    with pytest.raises(DelaySourceError, match="Cloudflare"):
        source.fetch_delays(config)


FLIGHTAWARE_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "flightaware_skrg_sample.html"


def test_flightaware_parses_saved_html_fixture(config):
    """The FlightAware abstraction can yield DelayRecords end-to-end from a
    saved page, proving the parser works without hitting Cloudflare."""
    source = FlightAwareSource(html_path=FLIGHTAWARE_FIXTURE)
    records = source.fetch_delays(config)

    assert len(records) == 4
    assert all(r.source == "flightaware" for r in records)

    ava = next(r for r in records if r.flight_id == "AVA9123")
    assert ava.delay_minutes == 15.0
    assert ava.status == "delayed"
    assert ava.op_type == "departure"

    on_time = next(r for r in records if r.flight_id == "LAN4456")
    assert on_time.delay_minutes == 0.0
    assert on_time.status == "on_time"

    cancelled = next(r for r in records if r.flight_id == "AWE0010")
    assert cancelled.actual_ts is None
    assert cancelled.delay_minutes is None
    assert cancelled.status == "unknown"


class _FakeOkResponse:
    status = 200

    def __init__(self, body: bytes) -> None:
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._body


def test_flightaware_parses_live_200_body(config):
    """A clean HTTP 200 carrying the data island is parsed, not rejected."""
    body = FLIGHTAWARE_FIXTURE.read_bytes()

    def opener(*_args, **_kwargs):
        return _FakeOkResponse(body)

    records = FlightAwareSource(opener=opener).fetch_delays(config)
    assert len(records) == 4


def test_flightaware_200_without_island_raises(config):
    """A 200 body with no recognizable data island raises, not silent empty."""

    def opener(*_args, **_kwargs):
        return _FakeOkResponse(b"<html><body>no board data here</body></html>")

    source = FlightAwareSource(opener=opener)
    with pytest.raises(DelaySourceError, match="data island"):
        source.fetch_delays(config)
