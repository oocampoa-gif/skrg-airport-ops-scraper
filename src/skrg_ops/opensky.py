"""OpenSky Network ADS-B collector for state vectors around SKRG.

This module talks to the OpenSky ``/states/all`` REST endpoint using only the
Python standard library (``urllib.request``), so the package has no third-party
runtime dependency. Network access is isolated behind an injectable ``opener``
so tests can supply a fake that returns committed fixture bytes and make NO real
network calls.

The ``/states/all`` response is a JSON object::

    {"time": <epoch int>, "states": [[...17 positional fields...], ...]}

Each state is a 17-element list. The positional field order (OpenSky schema) is:

    index  field
    0      icao24
    1      callsign
    2      origin_country
    3      time_position
    4      last_contact
    5      longitude
    6      latitude
    7      baro_altitude
    8      on_ground
    9      velocity
    10     true_track
    11     vertical_rate
    12     sensors          (ignored here; may be null)
    13     geo_altitude
    14     squawk
    15     spi
    16     position_source
    17     category         (OPTIONAL; present only in extended responses)
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from .config import BoundingBox, Config

__all__ = [
    "OPENSKY_STATES_URL",
    "OpenSkyError",
    "StateVector",
    "parse_states",
    "fetch_states",
    "collect",
]

OPENSKY_STATES_URL = "https://opensky-network.org/api/states/all"
"""OpenSky REST endpoint returning all state vectors in a bounding box."""

# Positional indices of the OpenSky ``states`` array (see module docstring).
_IDX_ICAO24 = 0
_IDX_CALLSIGN = 1
_IDX_ORIGIN_COUNTRY = 2
_IDX_TIME_POSITION = 3
_IDX_LAST_CONTACT = 4
_IDX_LONGITUDE = 5
_IDX_LATITUDE = 6
_IDX_BARO_ALTITUDE = 7
_IDX_ON_GROUND = 8
_IDX_VELOCITY = 9
_IDX_TRUE_TRACK = 10
_IDX_VERTICAL_RATE = 11
_IDX_GEO_ALTITUDE = 13
_IDX_SQUAWK = 14
_IDX_SPI = 15
_IDX_POSITION_SOURCE = 16
_IDX_CATEGORY = 17

_DEFAULT_TIMEOUT_S = 15.0

# An opener matches the ``urllib.request.urlopen`` call signature we rely on.
Opener = Callable[..., Any]


class OpenSkyError(RuntimeError):
    """Raised when fetching from OpenSky fails (network, auth, or bad payload)."""


@dataclass(frozen=True)
class StateVector:
    """A single aircraft state vector from OpenSky ``/states/all``.

    Fields mirror the OpenSky positional array. Optional fields are ``None``
    when OpenSky reports no value (e.g. an aircraft with no position fix).

    ``category`` is the OpenSky ADS-B emitter category (positional index 17). It
    is OPTIONAL and append-only: OpenSky includes it only in extended responses,
    and the common 17-element arrays omit it, so it defaults to ``None`` and
    does not change how existing 17-field fixtures parse.
    """

    icao24: str
    callsign: str | None
    origin_country: str | None
    time_position: int | None
    last_contact: int | None
    longitude: float | None
    latitude: float | None
    baro_altitude: float | None
    on_ground: bool
    velocity: float | None
    true_track: float | None
    vertical_rate: float | None
    geo_altitude: float | None
    squawk: str | None
    spi: bool
    position_source: int | None
    category: int | None = None


def _get(state: list[Any], index: int) -> Any:
    """Return ``state[index]`` or ``None`` when the array is short."""
    if index < len(state):
        return state[index]
    return None


def _opt_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _opt_float(value: Any) -> float | None:
    if value is None:
        return None
    return float(value)


def _opt_int(value: Any) -> int | None:
    if value is None:
        return None
    return int(value)


def parse_states(payload: dict[str, Any]) -> list[StateVector]:
    """Convert an OpenSky ``/states/all`` payload into ``StateVector`` records.

    *payload* is the decoded JSON object. ``payload['states']`` may be ``None``
    (OpenSky returns null when no aircraft match), which yields an empty list.
    """
    raw_states = payload.get("states")
    if raw_states is None:
        return []
    if not isinstance(raw_states, list):
        raise OpenSkyError("OpenSky payload 'states' is not a list")

    vectors: list[StateVector] = []
    for raw in raw_states:
        if not isinstance(raw, list):
            raise OpenSkyError("OpenSky state entry is not a list")
        vectors.append(
            StateVector(
                icao24=str(_get(raw, _IDX_ICAO24)),
                callsign=_opt_str(_get(raw, _IDX_CALLSIGN)),
                origin_country=_opt_str(_get(raw, _IDX_ORIGIN_COUNTRY)),
                time_position=_opt_int(_get(raw, _IDX_TIME_POSITION)),
                last_contact=_opt_int(_get(raw, _IDX_LAST_CONTACT)),
                longitude=_opt_float(_get(raw, _IDX_LONGITUDE)),
                latitude=_opt_float(_get(raw, _IDX_LATITUDE)),
                baro_altitude=_opt_float(_get(raw, _IDX_BARO_ALTITUDE)),
                on_ground=bool(_get(raw, _IDX_ON_GROUND)),
                velocity=_opt_float(_get(raw, _IDX_VELOCITY)),
                true_track=_opt_float(_get(raw, _IDX_TRUE_TRACK)),
                vertical_rate=_opt_float(_get(raw, _IDX_VERTICAL_RATE)),
                geo_altitude=_opt_float(_get(raw, _IDX_GEO_ALTITUDE)),
                squawk=_opt_str(_get(raw, _IDX_SQUAWK)),
                spi=bool(_get(raw, _IDX_SPI)),
                position_source=_opt_int(_get(raw, _IDX_POSITION_SOURCE)),
                category=_opt_int(_get(raw, _IDX_CATEGORY)),
            )
        )
    return vectors


def build_states_url(bbox: BoundingBox) -> str:
    """Build the ``/states/all`` query URL for *bbox*."""
    query = urlencode(
        {
            "lamin": bbox.lamin,
            "lomin": bbox.lomin,
            "lamax": bbox.lamax,
            "lomax": bbox.lomax,
        }
    )
    return f"{OPENSKY_STATES_URL}?{query}"


def fetch_states(
    bbox: BoundingBox,
    credentials: tuple[str, str] | None = None,
    opener: Opener | None = None,
    timeout: float = _DEFAULT_TIMEOUT_S,
) -> list[StateVector]:
    """Fetch and parse state vectors inside *bbox* from OpenSky.

    Network access goes through *opener* (default :func:`urllib.request.urlopen`)
    so tests can inject a fake returning fixture bytes. Optional HTTP basic auth
    is read from *credentials* or, when omitted, from the ``OPENSKY_USERNAME`` /
    ``OPENSKY_PASSWORD`` environment variables.

    Raises :class:`OpenSkyError` with actionable guidance on any network error,
    timeout, or malformed response, never a bare traceback.
    """
    if opener is None:
        opener = urllib.request.urlopen

    url = build_states_url(bbox)
    request = urllib.request.Request(url, headers={"User-Agent": "skrg-ops/0.1"})

    if credentials is None:
        username = os.environ.get("OPENSKY_USERNAME")
        password = os.environ.get("OPENSKY_PASSWORD")
        if username and password:
            credentials = (username, password)
    if credentials is not None:
        import base64

        token = base64.b64encode(f"{credentials[0]}:{credentials[1]}".encode()).decode("ascii")
        request.add_header("Authorization", f"Basic {token}")

    try:
        with opener(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        raise OpenSkyError(
            f"OpenSky returned HTTP {exc.code} for {OPENSKY_STATES_URL}. "
            "If this is 401/429, check OPENSKY_USERNAME/OPENSKY_PASSWORD or your "
            "request rate; anonymous access is heavily rate limited."
        ) from exc
    except urllib.error.URLError as exc:
        raise OpenSkyError(
            "Could not reach OpenSky at "
            f"{OPENSKY_STATES_URL} ({exc.reason}). Check your network connection; "
            "this sandbox has no outbound access, so run live collection on a "
            "networked host or supply committed fixtures for offline work."
        ) from exc
    except (TimeoutError, OSError) as exc:
        raise OpenSkyError(
            f"Network error contacting OpenSky at {OPENSKY_STATES_URL}: {exc}. "
            "Retry later or run offline against committed fixtures."
        ) from exc

    try:
        payload = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise OpenSkyError(
            f"OpenSky response from {OPENSKY_STATES_URL} was not valid JSON: {exc}"
        ) from exc
    if not isinstance(payload, dict):
        raise OpenSkyError("OpenSky response JSON was not an object with a 'states' field")

    return parse_states(payload)


def _in_bbox(vector: StateVector, bbox: BoundingBox) -> bool:
    if vector.latitude is None or vector.longitude is None:
        return False
    return (
        bbox.lamin <= vector.latitude <= bbox.lamax and bbox.lomin <= vector.longitude <= bbox.lomax
    )


def collect(
    config: Config,
    opener: Opener | None = None,
    credentials: tuple[str, str] | None = None,
) -> list[StateVector]:
    """Collect state vectors for the configured bounding box.

    Fetches via :func:`fetch_states` and filters to aircraft whose reported
    position falls inside ``config.bounding_box`` (OpenSky may include aircraft
    slightly outside the requested box).
    """
    bbox = config.bounding_box
    vectors = fetch_states(bbox, credentials=credentials, opener=opener)
    return [vector for vector in vectors if _in_bbox(vector, bbox)]
