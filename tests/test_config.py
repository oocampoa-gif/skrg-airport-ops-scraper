"""Tests for config loading, exercising the PyYAML-absent fallback path."""

from __future__ import annotations

from pathlib import Path

from skrg_ops import _miniyaml
from skrg_ops.config import build_config, load_config, parse_config_text

REPO_ROOT = Path(__file__).resolve().parents[1]

SAMPLE_YAML = """
# sample config for the fallback loader
airport:
  icao: SKRG
  lat: 6.1645
  lon: -75.4231
  elevation_m: 2142
bounding_box:
  lamin: 5.95
  lamax: 6.40
  lomin: -75.65
  lomax: -75.20
runway:
  name: "01/19"
  thresholds:
    "01":
      lat: 6.1545
      lon: -75.4280
    "19":
      lat: 6.1745
      lon: -75.4182
  gates:
    - name: "G1"
      lat: 6.1660
      lon: -75.4245
    - name: "G2"
      lat: 6.1670
      lon: -75.4250
separation:
  min_temporal_seconds: 60
  min_geometric_m: 3000
simulation:
  num_runways: [1, 2]
  taxi_time_s:
    default: 300
    min: 120
    max: 600
"""


def test_miniyaml_round_trips_types() -> None:
    # The fallback parser runs naturally here (PyYAML is not installed) but we
    # also call it directly to assert the no-PyYAML path explicitly.
    data = _miniyaml.safe_load(SAMPLE_YAML)
    assert isinstance(data, dict)

    assert data["airport"]["icao"] == "SKRG"
    assert isinstance(data["airport"]["icao"], str)

    assert data["airport"]["lat"] == 6.1645
    assert isinstance(data["airport"]["lat"], float)

    assert data["airport"]["elevation_m"] == 2142
    assert isinstance(data["airport"]["elevation_m"], int)

    assert data["simulation"]["num_runways"] == [1, 2]
    assert all(isinstance(value, int) for value in data["simulation"]["num_runways"])

    assert data["runway"]["name"] == "01/19"
    assert [gate["name"] for gate in data["runway"]["gates"]] == ["G1", "G2"]


def test_miniyaml_parses_booleans_and_null() -> None:
    data = _miniyaml.safe_load("a: true\nb: false\nc: null\nd: yes\ne: no\n")
    assert data == {"a": True, "b": False, "c": None, "d": True, "e": False}


def test_miniyaml_strips_trailing_comments_but_keeps_quoted_hash() -> None:
    data = _miniyaml.safe_load('x: 6.1645   # comment\ny: "a # b"\n')
    assert data == {"x": 6.1645, "y": "a # b"}


def test_build_config_from_fallback_parse() -> None:
    # Parse through the fallback loader, then build the typed Config.
    data = _miniyaml.safe_load(SAMPLE_YAML)
    assert isinstance(data, dict)
    config = build_config(data)

    assert config.airport.icao == "SKRG"
    assert config.airport.lat == 6.1645
    assert config.airport.elevation_m == 2142.0

    assert config.bounding_box.lamin == 5.95
    assert config.bounding_box.lomax == -75.20

    assert set(config.runway.thresholds) == {"01", "19"}
    assert config.runway.thresholds["01"].lat == 6.1545
    assert [gate.name for gate in config.runway.gates] == ["G1", "G2"]

    assert config.separation.min_temporal_seconds == 60.0
    assert config.separation.min_geometric_m == 3000.0

    assert config.simulation.num_runways == [1, 2]
    assert config.simulation.taxi_time_s.default == 300.0
    assert config.simulation.taxi_time_s.min == 120.0
    assert config.simulation.taxi_time_s.max == 600.0


def test_parse_config_text_uses_available_loader() -> None:
    config = parse_config_text(SAMPLE_YAML)
    assert config.airport.icao == "SKRG"
    assert config.runway.name == "01/19"


def test_load_committed_config_file() -> None:
    # The committed config.yaml must load offline (no PyYAML installed here).
    config = load_config(REPO_ROOT / "config.yaml")
    assert config.airport.icao == "SKRG"
    assert config.airport.lat == 6.1645
    assert config.airport.lon == -75.4231
    assert config.airport.elevation_m == 2142.0
    assert set(config.runway.thresholds) == {"01", "19"}
    assert config.simulation.num_runways == [1, 2]


def test_load_config_from_tmp_path(tmp_path: Path) -> None:
    target = tmp_path / "config.yaml"
    target.write_text(SAMPLE_YAML, encoding="utf-8")
    config = load_config(target)
    assert config.airport.icao == "SKRG"
    assert config.runway.thresholds["19"].lon == -75.4182


def test_sampling_defaults_when_section_absent() -> None:
    # SAMPLE_YAML has no `sampling` section, so the documented defaults apply.
    config = build_config(_miniyaml.safe_load(SAMPLE_YAML))
    assert config.sampling.confidence == 0.95
    assert config.sampling.error == 10.0


def test_sampling_section_is_parsed_when_present() -> None:
    text = SAMPLE_YAML + "sampling:\n  confidence: 0.99\n  error: 5\n"
    config = parse_config_text(text)
    assert config.sampling.confidence == 0.99
    assert config.sampling.error == 5.0


def test_committed_config_has_sampling_section() -> None:
    config = load_config(REPO_ROOT / "config.yaml")
    assert config.sampling.confidence == 0.95
    assert config.sampling.error == 10.0
