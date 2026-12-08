"""Realistic LiPo battery electrical model with voltage sag and depletion."""

from __future__ import annotations

from dataclasses import dataclass
from ..hardware.catalog import BATTERIES, BatterySpec


@dataclass
class BatteryState:
    soc: float  # State of charge [0.0, 1.0]
    open_circuit_v: float
    terminal_v: float
    current_a: float
    power_w: float
    energy_used_wh: float
    remaining_mah: float
    depleted: bool


class BatteryModel:
    """Simulates 2S/3S/4S LiPo discharge curve, internal resistance sag, and depletion."""

    def __init__(self, battery_id: str, initial_soc: float = 1.0) -> None:
        self.spec: BatterySpec = BATTERIES[battery_id]
        self.soc: float = max(0.0, min(1.0, initial_soc))
        self.energy_used_wh: float = 0.0
        self.current_a: float = 0.0
        self.terminal_v: float = self._ocv_from_soc(self.soc)
        self.open_circuit_v: float = self.terminal_v
        self.depleted: bool = False

    def reset(self, initial_soc: float = 1.0) -> None:
        self.soc = max(0.0, min(1.0, initial_soc))
        self.energy_used_wh = 0.0
        self.current_a = 0.0
        self.open_circuit_v = self._ocv_from_soc(self.soc)
        self.terminal_v = self.open_circuit_v
        self.depleted = False

    def _ocv_from_soc(self, soc: float) -> float:
        """Piecewise realistic LiPo cell OCV curve (4.20V full -> 3.80V mid -> 3.30V empty)."""
        s = max(0.0, min(1.0, soc))
        if s > 0.85:
            v_cell = 3.96 + (s - 0.85) / 0.15 * 0.24
        elif s > 0.20:
            v_cell = 3.68 + (s - 0.20) / 0.65 * 0.28
        else:
            v_cell = 3.25 + (s / 0.20) * 0.43
        return v_cell * self.spec.cells

    def step(self, load_current_a: float, dt: float) -> BatteryState:
        """Advance battery state by dt seconds under given total load current."""
        load_current_a = max(0.0, float(load_current_a))
        if self.depleted:
            self.current_a = 0.0
            self.terminal_v = self.spec.cutoff_voltage_v * 0.85
            return self.get_state()

        # Discharge capacity
        used_mah = (load_current_a * dt / 3600.0) * 1000.0
        dsoc = used_mah / self.spec.capacity_mah
        self.soc = max(0.0, self.soc - dsoc)

        # Internal resistance rises slightly at low SoC
        r_int = self.spec.internal_resistance_ohm * (1.0 + 0.8 * max(0.0, 0.25 - self.soc))
        self.open_circuit_v = self._ocv_from_soc(self.soc)
        sag_v = load_current_a * r_int
        self.terminal_v = max(self.spec.cutoff_voltage_v * 0.80, self.open_circuit_v - sag_v)
        self.current_a = load_current_a
        power_w = self.terminal_v * load_current_a
        self.energy_used_wh += power_w * (dt / 3600.0)

        if self.soc <= 0.005 or self.open_circuit_v <= self.spec.cutoff_voltage_v:
            self.depleted = True

        return self.get_state()

    def get_state(self) -> BatteryState:
        return BatteryState(
            soc=self.soc,
            open_circuit_v=self.open_circuit_v,
            terminal_v=self.terminal_v,
            current_a=self.current_a,
            power_w=self.terminal_v * self.current_a,
            energy_used_wh=self.energy_used_wh,
            remaining_mah=self.soc * self.spec.capacity_mah,
            depleted=self.depleted,
        )
