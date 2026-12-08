"""Drone hardware component catalog, configuration, and validation."""

from .catalog import CATALOG, get_component
from .config import (
    DroneConfig,
    SensorInstall,
    WiringConnection,
    create_default_track_a_drone,
    create_default_track_b_drone,
    create_micro_3inch_drone,
    create_heavy_9inch_drone,
)
from .validator import ValidationReport, validate_drone_config

__all__ = [
    "CATALOG",
    "get_component",
    "DroneConfig",
    "SensorInstall",
    "WiringConnection",
    "create_default_track_a_drone",
    "create_default_track_b_drone",
    "create_micro_3inch_drone",
    "create_heavy_9inch_drone",
    "ValidationReport",
    "validate_drone_config",
]
