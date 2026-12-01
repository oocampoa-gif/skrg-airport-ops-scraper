"""Decoupled delay-source abstraction for SKRG flight delays.

The runway simulation needs a delay indicator (retrasos). Delay data can come
from several places with very different reliability and legal posture, so the
collector hides each one behind a small :class:`DelaySource` interface. The rest
of the system depends only on that interface and the
:class:`~skrg_ops.storage.DelayRecord` dataclass, so a source can be swapped
without touching the pipeline.

Concrete sources:

* :class:`FlightAwareSource` - best-effort HTML collector for the public SKRG
  page. FlightAware sits behind Cloudflare and its terms restrict scraping, so
  this source is expected to fail often; it raises a clear
  :class:`DelaySourceError` pointing to the documented fallbacks instead of
  crashing. It uses only :mod:`urllib.request` (no third-party HTTP library).
* :class:`OpenSkyDerivedDelaySource` - derives delays with zero external
  dependencies by comparing the actual runway-event time of each detected
  operation against a caller-supplied scheduled time.
* :class:`SampleDelaySource` - loads a committed JSON fixture so the whole
  pipeline runs fully offline (used by the ``demo`` CLI command and tests).

Pick one with the :func:`get_delay_source` factory.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from .config import Config
from .storage import DelayRecord, Operation

__all__ = [
    "DelaySourceError",
    "DelaySource",
    "FlightAwareSource",
    "OpenSkyDerivedDelaySource",
    "SampleDelaySource",
    "get_delay_source",
]

# User-Agent that looks like a real browser; FlightAware rejects obvious bots.
_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)

# FlightAware public page for SKRG arrivals/departures.
FLIGHTAWARE_SKRG_URL = "https://www.flightaware.com/live/airport/SKRG"

# An opener matches the ``urllib.request.urlopen`` call signature.
Opener = Callable[..., Any]

_DEFAULT_TIMEOUT_S = 15.0

_FALLBACK_GUIDANCE = (
    "FlightAware is protected by Cloudflare and its terms of service restrict "
    "automated scraping, so this collector is best-effort and often blocked. "
    "Use a documented fallback instead: a licensed API such as AeroDataBox, or "
    "the OpenSky-derived delay source (compare actual runway-event times against "
    "scheduled times). Select one with get_delay_source('opensky') or "
    "get_delay_source('sample')."
)


class DelaySourceError(RuntimeError):
    """Raised when a delay source cannot produce records (network, blocking, parse)."""


class DelaySource(ABC):
    """Interface every delay source implements.

    Keeping collection behind this abstraction lets the pipeline swap FlightAware
    for another provider (AeroDataBox, OpenSky-derived, a fixture) without any
    change to storage, metrics, or the CLI.
    """

    #: Short name used in stored records and by :func:`get_delay_source`.
    name: str = "base"

    @abstractmethod
    def fetch_delays(self, config: Config) -> list[DelayRecord]:
        """Return delay records for the airport described by *config*."""
        raise NotImplementedError


class FlightAwareSource(DelaySource):
    """Best-effort FlightAware HTML collector for SKRG.

    FlightAware is behind Cloudflare and restricts scraping in its terms, so a
    direct request is very likely to be blocked (HTTP 403 / challenge page) or
    to time out. This source never crashes the caller: any network, HTTP, or
    blocking condition is turned into a :class:`DelaySourceError` whose message
    explains the Cloudflare limitation and points to the fallbacks.

    The HTTP client is :mod:`urllib.request` with a browser-like User-Agent. An
    *opener* can be injected (matching ``urllib.request.urlopen``) so tests can
    simulate the blocked path without real network access.
    """

    name = "flightaware"

    def __init__(
        self,
        url: str = FLIGHTAWARE_SKRG_URL,
        opener: Opener | None = None,
        timeout: float = _DEFAULT_TIMEOUT_S,
        html_path: str | Path | None = None,
    ) -> None:
        self.url = url
        self._opener = opener
        self.timeout = timeout
        # Optional saved FlightAware HTML page to parse instead of a live fetch.
        # This proves the abstraction can yield DelayRecords end-to-end without
        # hitting Cloudflare, and lets a reviewer validate the parser offline.
        self.html_path = Path(html_path) if html_path is not None else None

    def fetch_delays(self, config: Config) -> list[DelayRecord]:
        if self.html_path is not None:
            try:
                text = self.html_path.read_text(encoding="utf-8")
            except OSError as exc:
                raise DelaySourceError(
                    f"Could not read the saved FlightAware page at {self.html_path}: {exc}"
                ) from exc
            return self._parse_delays(text)

        opener = self._opener or urllib.request.urlopen
        request = urllib.request.Request(
            self.url,
            headers={
                "User-Agent": _BROWSER_USER_AGENT,
                "Accept": "text/html,application/xhtml+xml",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        try:
            with opener(request, timeout=self.timeout) as response:
                status = getattr(response, "status", 200) or 200
                body = response.read()
        except urllib.error.HTTPError as exc:
            raise DelaySourceError(
                f"FlightAware returned HTTP {exc.code} for {self.url} (Cloudflare "
                f"challenge or block is the usual cause). {_FALLBACK_GUIDANCE}"
            ) from exc
        except urllib.error.URLError as exc:
            raise DelaySourceError(
                f"Could not reach FlightAware at {self.url} ({exc.reason}). This "
                f"sandbox has no outbound network, and FlightAware is Cloudflare "
                f"protected even online. {_FALLBACK_GUIDANCE}"
            ) from exc
        except (TimeoutError, OSError) as exc:
            raise DelaySourceError(
                f"Network error contacting FlightAware at {self.url}: {exc}. "
                f"{_FALLBACK_GUIDANCE}"
            ) from exc

        text = body.decode("utf-8", errors="replace") if isinstance(body, bytes) else str(body)
        if status != 200 or _looks_like_cloudflare(text):
            raise DelaySourceError(
                "FlightAware served a Cloudflare challenge / block page instead of "
                f"flight data for {self.url}. {_FALLBACK_GUIDANCE}"
            )

        # A clean 200 body: attempt to parse the embedded flight-board data
        # island. Live FlightAware markup is dynamic and ToS restricted, so this
        # parser targets the documented embedded-JSON shape (see
        # :meth:`_parse_delays`) and is primarily validated against a saved
        # fixture. If the island is absent (dynamic client-side rendering,
        # layout change), a clear error points to the fallbacks rather than
        # returning silently empty data.
        return self._parse_delays(text)

    def _parse_delays(self, text: str) -> list[DelayRecord]:
        """Parse delay records from a FlightAware page body.

        FlightAware embeds its board data as a JSON island in a page script
        (historically ``var trackpollBootstrap = {...};``). This parser extracts
        that object and reads a ``flights`` list where each flight carries an
        ``ident`` (callsign), ``scheduled`` and ``actual`` gate/runway epoch
        times, and a ``kind`` of ``"departure"``/``"arrival"``. The delay is
        ``round((actual - scheduled)/60, 1)`` minutes.

        The live markup is dynamic and ToS restricted, so this is validated
        against a committed saved fixture; against a live page it is best-effort
        and raises :class:`DelaySourceError` when the island is absent.
        """
        island = _extract_bootstrap_json(text)
        if island is None:
            raise DelaySourceError(
                "FlightAware page was retrieved but no recognizable flight-board "
                "data island was found (the markup is dynamic and ToS "
                f"restricted). {_FALLBACK_GUIDANCE}"
            )
        flights = island.get("flights")
        if not isinstance(flights, list):
            raise DelaySourceError(
                "FlightAware data island carried no 'flights' list. "
                f"{_FALLBACK_GUIDANCE}"
            )
        records: list[DelayRecord] = []
        for flight in flights:
            if not isinstance(flight, dict):
                continue
            records.append(_flightaware_record(flight))
        return records


def _looks_like_cloudflare(text: str) -> bool:
    """Heuristic: does *text* look like a Cloudflare challenge/block page?"""
    lowered = text.lower()
    markers = (
        "cloudflare",
        "cf-browser-verification",
        "attention required",
        "just a moment",
        "checking your browser",
    )
    return any(marker in lowered for marker in markers)


# Marker preceding FlightAware's embedded JSON data island.
_BOOTSTRAP_MARKER = "trackpollBootstrap = "


def _extract_bootstrap_json(text: str) -> dict[str, Any] | None:
    """Extract the embedded ``trackpollBootstrap`` JSON object from *text*.

    Returns the parsed object, or ``None`` when the marker is absent or the
    JSON cannot be balanced/parsed. Pure string scanning; no third-party HTML
    parser is required.
    """
    start = text.find(_BOOTSTRAP_MARKER)
    if start == -1:
        return None
    brace_start = text.find("{", start)
    if brace_start == -1:
        return None
    depth = 0
    in_string = False
    escaped = False
    for index in range(brace_start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                blob = text[brace_start : index + 1]
                try:
                    parsed = json.loads(blob)
                except ValueError:
                    return None
                return parsed if isinstance(parsed, dict) else None
    return None


def _flightaware_record(flight: Mapping[str, Any]) -> DelayRecord:
    """Build a :class:`DelayRecord` from one FlightAware flight entry."""
    ident = str(flight.get("ident") or flight.get("flight_id") or "").strip() or "UNKNOWN"
    scheduled_ts = _opt_int(flight.get("scheduled"))
    actual_ts = _opt_int(flight.get("actual"))
    op_type = _opt_str(flight.get("kind"))
    delay_minutes: float | None
    if scheduled_ts is not None and actual_ts is not None:
        computed = round((actual_ts - scheduled_ts) / 60.0, 1)
        delay_minutes = computed
        status = "on_time" if computed <= 0 else "delayed"
    else:
        delay_minutes = None
        status = "unknown"
    return DelayRecord(
        flight_id=ident,
        scheduled_ts=scheduled_ts,
        actual_ts=actual_ts,
        delay_minutes=delay_minutes,
        source=FlightAwareSource.name,
        status=status,
        op_type=op_type,
    )


class OpenSkyDerivedDelaySource(DelaySource):
    """Derive delays from detected operations plus caller-supplied schedules.

    Delay is ``actual_runway_event - scheduled`` in minutes, where the actual
    time is the operation's takeoff (departures) or touchdown (arrivals)
    timestamp. This needs no external provider: the operations come from
    :mod:`skrg_ops.metrics` (OpenSky ADS-B) and the schedule is whatever the
    caller knows (a published timetable, a filed flight plan, etc.).

    *operations* is the list of detected operations. *schedules* maps a flight
    identifier to its scheduled epoch time. The flight identifier is the
    operation callsign (trimmed) when present, else the ``icao24``. Operations
    with no matching schedule still yield a record (``delay_minutes`` ``None``)
    so the actual time is not lost.
    """

    name = "opensky"

    def __init__(
        self,
        operations: list[Operation],
        schedules: Mapping[str, int] | None = None,
    ) -> None:
        self.operations = operations
        self.schedules = dict(schedules or {})

    def fetch_delays(self, config: Config) -> list[DelayRecord]:
        records: list[DelayRecord] = []
        for op in self.operations:
            flight_id = (op.callsign or "").strip() or op.icao24
            actual_ts = op.takeoff_or_touchdown_ts
            scheduled_ts = self.schedules.get(flight_id)
            delay_minutes: float | None
            if scheduled_ts is not None and actual_ts is not None:
                delay_minutes = round((actual_ts - scheduled_ts) / 60.0, 1)
                status = "on_time" if delay_minutes <= 0 else "delayed"
            else:
                delay_minutes = None
                status = "unknown"
            records.append(
                DelayRecord(
                    flight_id=flight_id,
                    scheduled_ts=scheduled_ts,
                    actual_ts=actual_ts,
                    delay_minutes=delay_minutes,
                    source=self.name,
                    status=status,
                    op_type=op.op_type,
                )
            )
        return records


class SampleDelaySource(DelaySource):
    """Load delay records from a committed JSON fixture (fully offline).

    The fixture is a JSON object with a ``delays`` list; each entry carries
    ``flight_id``, ``scheduled_ts``, ``actual_ts``, ``delay_minutes``,
    ``status`` and ``op_type``. ``source`` is stamped as ``"sample"``. Used by
    the ``demo`` command and tests so the pipeline produces output with no
    network.
    """

    name = "sample"

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else _default_sample_path()

    def fetch_delays(self, config: Config) -> list[DelayRecord]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except OSError as exc:
            raise DelaySourceError(
                f"Could not read the delay sample fixture at {self.path}: {exc}"
            ) from exc
        try:
            payload = json.loads(text)
        except ValueError as exc:
            raise DelaySourceError(
                f"Delay sample fixture at {self.path} is not valid JSON: {exc}"
            ) from exc
        return _records_from_payload(payload)


def _records_from_payload(payload: Any) -> list[DelayRecord]:
    if not isinstance(payload, dict):
        raise DelaySourceError("delay sample fixture must be a JSON object")
    raw_delays = payload.get("delays")
    if not isinstance(raw_delays, list):
        raise DelaySourceError("delay sample fixture must contain a 'delays' list")
    records: list[DelayRecord] = []
    for entry in raw_delays:
        if not isinstance(entry, dict):
            raise DelaySourceError("each delay entry must be a JSON object")
        records.append(
            DelayRecord(
                flight_id=str(entry["flight_id"]),
                scheduled_ts=_opt_int(entry.get("scheduled_ts")),
                actual_ts=_opt_int(entry.get("actual_ts")),
                delay_minutes=_opt_float(entry.get("delay_minutes")),
                source=str(entry.get("source") or "sample"),
                status=_opt_str(entry.get("status")),
                op_type=_opt_str(entry.get("op_type")),
            )
        )
    return records


def _opt_int(value: Any) -> int | None:
    return None if value is None else int(value)


def _opt_float(value: Any) -> float | None:
    return None if value is None else float(value)


def _opt_str(value: Any) -> str | None:
    return None if value is None else str(value)


def _default_sample_path() -> Path:
    """Path to the committed delay sample fixture (repo ``tests/fixtures``)."""
    return Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "delays_sample.json"


def get_delay_source(name: str, **kwargs: Any) -> DelaySource:
    """Return a :class:`DelaySource` for *name*.

    Supported names: ``"flightaware"``, ``"opensky"``, ``"sample"``. Extra
    keyword arguments are forwarded to the source constructor (for example
    ``operations=`` / ``schedules=`` for the OpenSky-derived source,
    ``path=`` for the sample source, or ``html_path=`` to parse a saved
    FlightAware page offline). Raises :class:`ValueError` on an unknown name.
    """
    sources: dict[str, type[DelaySource]] = {
        FlightAwareSource.name: FlightAwareSource,
        OpenSkyDerivedDelaySource.name: OpenSkyDerivedDelaySource,
        SampleDelaySource.name: SampleDelaySource,
    }
    try:
        factory = sources[name]
    except KeyError as exc:
        allowed = ", ".join(sorted(sources))
        raise ValueError(f"unknown delay source {name!r}; expected one of: {allowed}") from exc
    return factory(**kwargs)
