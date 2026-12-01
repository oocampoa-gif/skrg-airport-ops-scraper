"""skrg_ops: collect SKRG airport operational data for a runway simulation.

The package is designed to run offline with only the Python standard library.
Third-party packages (PyYAML, requests) are optional and used when available.
"""

from __future__ import annotations

from .config import Config, load_config
from .geometry import distances_from_config, gate_to_threshold, haversine, runway_length

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "Config",
    "load_config",
    "haversine",
    "runway_length",
    "gate_to_threshold",
    "distances_from_config",
]
