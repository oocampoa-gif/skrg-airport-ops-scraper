"""Configuration loading for the SKRG ops scraper.

The config is a YAML file (``config.yaml`` at the repo root by default). To keep
the package usable with no third-party dependencies, :func:`load_config` first
tries to use PyYAML and falls back to a bundled minimal YAML parser
(:mod:`skrg_ops._miniyaml`) when PyYAML is not installed. PyYAML is NEVER
imported at module import time.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "AirportConfig",
    "BoundingBox",
    "Threshold",
    "Gate",
    "RunwayConfig",
    "SeparationConfig",
    "TaxiTimeConfig",
    "SimulationConfig",
    "SamplingConfig",
    "Config",
    "load_config",
    "parse_config_text",
]

# Defaults applied when the optional ``sampling`` section is absent, so existing
# configs keep loading unchanged.
_DEFAULT_SAMPLING_CONFIDENCE = 0.95
_DEFAULT_SAMPLING_ERROR = 10.0


@dataclass(frozen=True)
class AirportConfig:
    """Airport reference point and identity."""

    icao: str
    lat: float
    lon: float
    elevation_m: float


@dataclass(frozen=True)
class BoundingBox:
    """Geographic box used to query OpenSky around the airport."""

    lamin: float
    lamax: float
    lomin: float
    lomax: float


@dataclass(frozen=True)
class Threshold:
    """A single runway end (threshold) coordinate."""

    name: str
    lat: float
    lon: float


@dataclass(frozen=True)
class Gate:
    """An aircraft gate / stand coordinate."""

    name: str
    lat: float
    lon: float


@dataclass(frozen=True)
class RunwayConfig:
    """The single physical runway (two thresholds) plus gates."""

    name: str
    thresholds: dict[str, Threshold]
    gates: list[Gate] = field(default_factory=list)


@dataclass(frozen=True)
class SeparationConfig:
    """Separation minima for metrics and simulation."""

    min_temporal_seconds: float
    min_geometric_m: float


@dataclass(frozen=True)
class TaxiTimeConfig:
    """Taxi-time assumptions (seconds) for the simulation."""

    default: float
    min: float
    max: float


@dataclass(frozen=True)
class SimulationConfig:
    """Simulation scenario parameters."""

    num_runways: list[int]
    taxi_time_s: TaxiTimeConfig


@dataclass(frozen=True)
class SamplingConfig:
    """Sample-size defaults for the pre-sample calculation n = (z * s / E)^2.

    ``confidence`` is the two-sided confidence level; ``error`` is the absolute
    margin of error E in the unit of each numeric variable (seconds for the
    time-based randomness sources). Both have documented fallbacks so configs
    without a ``sampling`` section keep loading.
    """

    confidence: float = _DEFAULT_SAMPLING_CONFIDENCE
    error: float = _DEFAULT_SAMPLING_ERROR


@dataclass(frozen=True)
class Config:
    """Top-level configuration for the SKRG ops scraper."""

    airport: AirportConfig
    bounding_box: BoundingBox
    runway: RunwayConfig
    separation: SeparationConfig
    simulation: SimulationConfig
    sampling: SamplingConfig = field(default_factory=SamplingConfig)


def _yaml_load(text: str) -> Any:
    """Parse YAML text, preferring PyYAML and falling back to the mini parser."""
    try:
        import yaml  # type: ignore[import-untyped]
    except ImportError:
        from . import _miniyaml

        return _miniyaml.safe_load(text)
    return yaml.safe_load(text)


def _require(mapping: dict[str, Any], key: str, context: str) -> Any:
    if key not in mapping:
        raise ValueError(f"config: missing required key '{key}' in {context}")
    return mapping[key]


def _as_float(value: Any, context: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"config: expected a number for {context}, got {value!r}")
    return float(value)


def _as_mapping(value: Any, context: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"config: expected a mapping for {context}, got {type(value).__name__}")
    return value


def _build_airport(data: dict[str, Any]) -> AirportConfig:
    section = _as_mapping(_require(data, "airport", "config"), "airport")
    return AirportConfig(
        icao=str(_require(section, "icao", "airport")),
        lat=_as_float(_require(section, "lat", "airport"), "airport.lat"),
        lon=_as_float(_require(section, "lon", "airport"), "airport.lon"),
        elevation_m=_as_float(_require(section, "elevation_m", "airport"), "airport.elevation_m"),
    )


def _build_bounding_box(data: dict[str, Any]) -> BoundingBox:
    section = _as_mapping(_require(data, "bounding_box", "config"), "bounding_box")
    return BoundingBox(
        lamin=_as_float(_require(section, "lamin", "bounding_box"), "bounding_box.lamin"),
        lamax=_as_float(_require(section, "lamax", "bounding_box"), "bounding_box.lamax"),
        lomin=_as_float(_require(section, "lomin", "bounding_box"), "bounding_box.lomin"),
        lomax=_as_float(_require(section, "lomax", "bounding_box"), "bounding_box.lomax"),
    )


def _build_runway(data: dict[str, Any]) -> RunwayConfig:
    section = _as_mapping(_require(data, "runway", "config"), "runway")
    raw_thresholds = _as_mapping(_require(section, "thresholds", "runway"), "runway.thresholds")
    thresholds: dict[str, Threshold] = {}
    for name, coords in raw_thresholds.items():
        coord_map = _as_mapping(coords, f"runway.thresholds.{name}")
        thresholds[str(name)] = Threshold(
            name=str(name),
            lat=_as_float(_require(coord_map, "lat", f"threshold {name}"), f"threshold {name} lat"),
            lon=_as_float(_require(coord_map, "lon", f"threshold {name}"), f"threshold {name} lon"),
        )

    gates: list[Gate] = []
    for raw_gate in section.get("gates") or []:
        gate_map = _as_mapping(raw_gate, "runway.gates[]")
        gates.append(
            Gate(
                name=str(_require(gate_map, "name", "gate")),
                lat=_as_float(_require(gate_map, "lat", "gate"), "gate.lat"),
                lon=_as_float(_require(gate_map, "lon", "gate"), "gate.lon"),
            )
        )

    return RunwayConfig(name=str(section.get("name", "")), thresholds=thresholds, gates=gates)


def _build_separation(data: dict[str, Any]) -> SeparationConfig:
    section = _as_mapping(_require(data, "separation", "config"), "separation")
    return SeparationConfig(
        min_temporal_seconds=_as_float(
            _require(section, "min_temporal_seconds", "separation"),
            "separation.min_temporal_seconds",
        ),
        min_geometric_m=_as_float(
            _require(section, "min_geometric_m", "separation"), "separation.min_geometric_m"
        ),
    )


def _build_simulation(data: dict[str, Any]) -> SimulationConfig:
    section = _as_mapping(_require(data, "simulation", "config"), "simulation")
    raw_runways = _require(section, "num_runways", "simulation")
    if not isinstance(raw_runways, list):
        raise ValueError("config: simulation.num_runways must be a list")
    num_runways = [int(value) for value in raw_runways]

    taxi = _as_mapping(_require(section, "taxi_time_s", "simulation"), "simulation.taxi_time_s")
    taxi_time = TaxiTimeConfig(
        default=_as_float(_require(taxi, "default", "taxi_time_s"), "taxi_time_s.default"),
        min=_as_float(_require(taxi, "min", "taxi_time_s"), "taxi_time_s.min"),
        max=_as_float(_require(taxi, "max", "taxi_time_s"), "taxi_time_s.max"),
    )
    return SimulationConfig(num_runways=num_runways, taxi_time_s=taxi_time)


def _build_sampling(data: dict[str, Any]) -> SamplingConfig:
    """Build :class:`SamplingConfig`, defaulting when the section is absent.

    The ``sampling`` section is OPTIONAL. When missing (older configs and the
    prior test fixtures), the documented defaults
    (confidence :data:`_DEFAULT_SAMPLING_CONFIDENCE`, error
    :data:`_DEFAULT_SAMPLING_ERROR`) are used so nothing that already loads
    breaks.
    """
    raw = data.get("sampling")
    if raw is None:
        return SamplingConfig()
    section = _as_mapping(raw, "sampling")
    confidence = section.get("confidence", _DEFAULT_SAMPLING_CONFIDENCE)
    error = section.get("error", _DEFAULT_SAMPLING_ERROR)
    return SamplingConfig(
        confidence=_as_float(confidence, "sampling.confidence"),
        error=_as_float(error, "sampling.error"),
    )


def build_config(data: dict[str, Any]) -> Config:
    """Build a :class:`Config` from an already-parsed mapping."""
    return Config(
        airport=_build_airport(data),
        bounding_box=_build_bounding_box(data),
        runway=_build_runway(data),
        separation=_build_separation(data),
        simulation=_build_simulation(data),
        sampling=_build_sampling(data),
    )


def parse_config_text(text: str) -> Config:
    """Parse YAML config *text* into a :class:`Config`."""
    data = _yaml_load(text)
    if not isinstance(data, dict):
        raise ValueError("config: top-level document must be a mapping")
    return build_config(data)


def load_config(path: str | Path = "config.yaml") -> Config:
    """Load and validate configuration from *path*.

    Uses PyYAML if installed, otherwise the bundled minimal YAML parser.
    """
    text = Path(path).read_text(encoding="utf-8")
    return parse_config_text(text)
