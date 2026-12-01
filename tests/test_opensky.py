"""Tests for the OpenSky collector, exercised fully offline against a fixture.

No real network calls are made: ``fetch_states``/``collect`` receive an injected
fake opener that returns the committed fixture bytes (or raises URLError).
"""

from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path
from typing import Any

import pytest

from skrg_ops.config import BoundingBox
from skrg_ops.opensky import (
    OPENSKY_STATES_URL,
    OpenSkyError,
    StateVector,
    build_states_url,
    collect,
    fetch_states,
    parse_states,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "opensky_states_sample.json"

# Bounding box matching the committed config.yaml / SKRG values.
SKRG_BBOX = BoundingBox(lamin=5.95, lamax=6.40, lomin=-75.65, lomax=-75.20)


def _load_payload() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


class _FakeResponse(io.BytesIO):
    """A minimal context-manager HTTP response returning fixed bytes."""

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _fake_opener_returning_fixture() -> Any:
    captured: dict[str, Any] = {}

    def opener(request: Any, timeout: float | None = None) -> _FakeResponse:
        captured["url"] = request.full_url
        captured["timeout"] = timeout
        return _FakeResponse(FIXTURE.read_bytes())

    opener.captured = captured  # type: ignore[attr-defined]
    return opener


def test_parse_states_counts_and_fields() -> None:
    payload = _load_payload()
    vectors = parse_states(payload)

    assert len(vectors) == 5
    assert all(isinstance(v, StateVector) for v in vectors)

    by_icao = {v.icao24: v for v in vectors}

    taxiing = by_icao["0a1b2c"]
    assert taxiing.callsign == "AVA123"  # whitespace trimmed
    assert taxiing.on_ground is True
    assert taxiing.latitude == pytest.approx(6.1612)
    assert taxiing.longitude == pytest.approx(-75.4231)
    assert taxiing.velocity == pytest.approx(7.2)

    airborne = by_icao["0a1b2d"]
    assert airborne.on_ground is False
    assert airborne.baro_altitude == pytest.approx(2652.2)
    assert airborne.geo_altitude == pytest.approx(2743.1)
    assert airborne.spi is False

    spi_on = by_icao["0a1b2f"]
    assert spi_on.spi is True


def test_parse_states_handles_null_states() -> None:
    assert parse_states({"time": 1, "states": None}) == []


def test_build_states_url_has_bbox_params() -> None:
    url = build_states_url(SKRG_BBOX)
    assert url.startswith(OPENSKY_STATES_URL + "?")
    assert "lamin=5.95" in url
    assert "lamax=6.4" in url
    assert "lomin=-75.65" in url
    assert "lomax=-75.2" in url


def test_fetch_states_uses_injected_opener_without_network() -> None:
    opener = _fake_opener_returning_fixture()
    vectors = fetch_states(SKRG_BBOX, opener=opener)

    assert len(vectors) == 5
    requested_url = opener.captured["url"]  # type: ignore[attr-defined]
    assert requested_url.startswith(OPENSKY_STATES_URL + "?")
    assert "lamin=5.95" in requested_url
    assert "lomax=-75.2" in requested_url


def test_fetch_states_raises_opensky_error_on_urlerror() -> None:
    def failing_opener(request: Any, timeout: float | None = None) -> Any:
        raise urllib.error.URLError("no route to host")

    with pytest.raises(OpenSkyError) as excinfo:
        fetch_states(SKRG_BBOX, opener=failing_opener)

    message = str(excinfo.value)
    assert "OpenSky" in message
    assert "network" in message.lower()


def test_fetch_states_raises_opensky_error_on_http_error() -> None:
    def http_error_opener(request: Any, timeout: float | None = None) -> Any:
        raise urllib.error.HTTPError(
            url=request.full_url, code=429, msg="Too Many Requests", hdrs=None, fp=None
        )

    with pytest.raises(OpenSkyError) as excinfo:
        fetch_states(SKRG_BBOX, opener=http_error_opener)

    assert "429" in str(excinfo.value)


def test_collect_filters_to_bounding_box() -> None:
    from skrg_ops.config import (
        AirportConfig,
        Config,
        RunwayConfig,
        SeparationConfig,
        SimulationConfig,
        TaxiTimeConfig,
        Threshold,
    )

    config = Config(
        airport=AirportConfig(icao="SKRG", lat=6.1645, lon=-75.4231, elevation_m=2142),
        bounding_box=SKRG_BBOX,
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

    opener = _fake_opener_returning_fixture()
    vectors = collect(config, opener=opener)

    # The out-of-box aircraft (0a1b30 at lat 10.5, lon -80.1) must be filtered out.
    icaos = {v.icao24 for v in vectors}
    assert "0a1b30" not in icaos
    assert len(vectors) == 4
