"""Physically realistic brushless motor, propeller thrust/torque, and aerodynamic drag model."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..hardware.catalog import (
    ESCS,
    FLIGHT_CONTROLLERS,
    FRAMES,
    GRIPPERS,
    MOTORS,
    PROPELLERS,
    SENSORS,
)
from ..hardware.config import DroneConfig
from ..hardware.validator import AIR_DENSITY, compute_motor_prop_max_thrust, validate_drone_config
from .battery import BatteryModel, BatteryState


@dataclass
class PropulsionOutput:
    force_body: np.ndarray  # [Fx, Fy, Fz] in body frame (N)
    torque_body: np.ndarray  # [Tx, Ty, Tz] in body frame (N*m)
    motor_rpms: np.ndarray  # (4,)
    motor_thrusts_n: np.ndarray  # (4,)
    motor_currents_a: np.ndarray  # (4,)
    total_current_a: float
    battery_state: BatteryState


class QuadcopterPropulsionModel:
    """Computes real-time motor spin dynamics, voltage-coupled thrust, yaw reaction torque,
    aerodynamic drag, ground effect, and battery drain.
    """

    # X-quad reaction torque signs around body +Z (CW motor -> +Z airframe reaction, CCW -> -Z):
    # M0 (FL: +x, +y): CW  -> +1
    # M1 (FR: +x, -y): CCW -> -1
    # M2 (RL: -x, +y): CCW -> -1
    # M3 (RR: -x, -y): CW  -> +1
    YAW_SIGNS = np.array([1.0, -1.0, -1.0, 1.0], dtype=np.float64)

    def __init__(self, config: DroneConfig) -> None:
        self.config = config
        self.frame = FRAMES[config.frame_id]
        self.motor = MOTORS[config.motor_id]
        self.prop = PROPELLERS[config.propeller_id]
        self.esc = ESCS[config.esc_id]
        self.fc = FLIGHT_CONTROLLERS[config.fc_id]
        self.gripper = GRIPPERS[config.gripper_id] if config.gripper_id else None
        self.battery = BatteryModel(config.battery_id)

        self.motor_positions = np.array(self.frame.motor_positions(), dtype=np.float64)  # (4, 3)
        rep = validate_drone_config(config)
        self.com = np.array(rep.specs.center_of_mass_m, dtype=np.float64) if rep.specs else np.zeros(3, dtype=np.float64)
        self._lever_x = self.motor_positions[:, 0] - self.com[0]
        self._lever_y = self.motor_positions[:, 1] - self.com[1]

        # Calibrate k_t, k_q from catalog + battery nominal point
        self.max_thrust_nom, self.max_rpm_nom, self.max_curr_nom = compute_motor_prop_max_thrust(
            config.motor_id, config.propeller_id, config.battery_id
        )
        n_max = max(self.max_rpm_nom / 60.0, 1.0)
        self.k_t = self.max_thrust_nom / (n_max ** 2)
        d = self.prop.diameter_m
        pitch_factor = max(0.6, self.prop.pitch_inch / max(self.prop.diameter_inch, 1.0))
        self.k_q = AIR_DENSITY * self.prop.cq * (d ** 5) * (0.65 + 0.7 * pitch_factor)

        # Effective motor spin-up/down time constants (coupled to prop inertia)
        inertia_scale = max(0.7, min(1.8, (self.prop.inertia_kg_m2 / 8.0e-6) ** 0.25))
        self.tau_up = self.motor.time_constant_s * inertia_scale
        self.tau_down = self.tau_up * 1.35

        # Avionics baseline power draw
        sensor_w = sum(SENSORS[s.sensor_id].power_w for s in config.sensors if s.sensor_id in SENSORS)
        self.avionics_power_w = self.fc.power_w + sensor_w

        # Aerodynamic drag coefficients scaled by frame size
        area_scale = (self.frame.arm_length_m / 0.145) ** 2
        self.cd_lin = np.array([0.22, 0.22, 0.38], dtype=np.float64) * area_scale
        self.cd_quad = np.array([0.16, 0.16, 0.28], dtype=np.float64) * area_scale
        self.cd_rot = np.array([0.008, 0.008, 0.014], dtype=np.float64) * area_scale

        self.motor_rpms = np.zeros(4, dtype=np.float64)

    def reset(self, initial_soc: float = 1.0) -> None:
        self.motor_rpms = np.zeros(4, dtype=np.float64)
        self.battery.reset(initial_soc=initial_soc)

    def step(
        self,
        motor_cmds: np.ndarray,
        vel_body: np.ndarray,
        angvel_body: np.ndarray,
        altitude_z: float,
        dt: float,
        gripper_active: bool = False,
    ) -> PropulsionOutput:
        """Advance motor RPMs and battery by dt, returning body-frame force and torque."""
        cmds = np.clip(np.asarray(motor_cmds, dtype=np.float64), 0.0, 1.0)
        if self.battery.depleted:
            cmds = np.zeros(4, dtype=np.float64)

        # Voltage-dependent max achievable RPM (voltage sag directly affects thrust!)
        v_bus = self.battery.terminal_v
        v_ratio = max(0.0, v_bus / self.battery.spec.nominal_voltage_v)
        target_rpms = cmds * self.max_rpm_nom * v_ratio

        # First-order motor acceleration / deceleration lag (vectorized)
        taus = np.where(target_rpms >= self.motor_rpms, self.tau_up, self.tau_down)
        alphas = np.minimum(1.0, dt / np.maximum(taus, 1e-4))
        self.motor_rpms += alphas * (target_rpms - self.motor_rpms)

        n_rps = self.motor_rpms * (1.0 / 60.0)
        n_rps_sq = n_rps * n_rps
        thrusts = self.k_t * n_rps_sq

        # Subtle physical ground effect when within 1.5 rotor diameters of floor
        d_prop = self.prop.diameter_m
        if 0.03 < altitude_z < 1.5 * d_prop:
            ge_boost = 1.0 + 0.12 * max(0.0, 1.0 - altitude_z / (1.5 * d_prop)) ** 2
            thrusts = thrusts * ge_boost

        # Reaction torques
        drag_torques = self.k_q * n_rps_sq

        # Total force & torque about center of mass in body frame: [rx, ry, rz] x [0, 0, T] = [ry*T, -rx*T, 0]
        vx, vy, vz = float(vel_body[0]), float(vel_body[1]), float(vel_body[2])
        wx, wy, wz = float(angvel_body[0]), float(angvel_body[1]), float(angvel_body[2])
        force_body = np.array(
            [
                -(self.cd_lin[0] * vx + self.cd_quad[0] * vx * abs(vx)),
                -(self.cd_lin[1] * vy + self.cd_quad[1] * vy * abs(vy)),
                float(np.sum(thrusts)) - (self.cd_lin[2] * vz + self.cd_quad[2] * vz * abs(vz)),
            ],
            dtype=np.float64,
        )
        torque_body = np.array(
            [
                float(np.dot(self._lever_y, thrusts)) - self.cd_rot[0] * wx,
                float(-np.dot(self._lever_x, thrusts)) - self.cd_rot[1] * wy,
                float(np.dot(self.YAW_SIGNS, drag_torques)) - self.cd_rot[2] * wz,
            ],
            dtype=np.float64,
        )

        # Motor current draw & battery update
        rpm_frac = np.clip(self.motor_rpms / max(self.max_rpm_nom, 1.0), 0.0, 1.5)
        motor_currents = np.where(
            self.motor_rpms > 200.0,
            self.motor.no_load_current_a + (self.max_curr_nom - self.motor.no_load_current_a) * (rpm_frac ** 2.6),
            0.05,
        )
        esc_draw_a = float(np.sum(motor_currents)) / max(self.esc.efficiency, 0.5)
        gripper_w = (self.gripper.current_draw_a * self.gripper.voltage_v * (1.0 if gripper_active else 0.15)) if self.gripper else 0.0
        avionics_a = (self.avionics_power_w + gripper_w) / max(v_bus * 0.88, 3.0)
        total_current_a = esc_draw_a + avionics_a

        bat_state = self.battery.step(total_current_a, dt)

        return PropulsionOutput(
            force_body=force_body,
            torque_body=torque_body,
            motor_rpms=self.motor_rpms.copy(),
            motor_thrusts_n=thrusts,
            motor_currents_a=motor_currents,
            total_current_a=total_current_a,
            battery_state=bat_state,
        )
