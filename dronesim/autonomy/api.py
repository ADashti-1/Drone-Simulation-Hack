"""Participant-facing Python Autonomy API (strictly zero ground-truth access)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from ..physics.flight_controller import CascadedFlightController


@dataclass
class ImuReading:
    accel: np.ndarray  # (3,) m/s^2 in body frame
    gyro: np.ndarray   # (3,) rad/s in body frame
    timestamp: float


@dataclass
class BarometerReading:
    altitude_m: float
    pressure_pa: float
    timestamp: float


@dataclass
class UltrasonicReading:
    distance_m: float
    mount: str
    min_range_m: float
    max_range_m: float
    timestamp: float


@dataclass
class LidarScan:
    angles: np.ndarray  # (N,) radians [0, 2*pi)
    ranges: np.ndarray  # (N,) meters
    min_range_m: float
    max_range_m: float
    timestamp: float


@dataclass
class GripperFeedback:
    opening_width_m: float
    max_width_m: float
    left_pad_contact: bool
    right_pad_contact: bool
    object_grasped_sensor: bool
    grip_force_n: float


@dataclass
class BatteryReading:
    voltage_v: float
    current_a: float
    percentage: float
    depleted: bool


@dataclass
class Observation:
    sim_time: float
    camera: Optional[np.ndarray]            # (H, W, 3) uint8 RGB or None
    camera_secondary: Optional[np.ndarray]  # (H, W, 3) uint8 RGB or None
    lidar: Optional[LidarScan]
    imu: Optional[ImuReading]
    barometer: Optional[BarometerReading]
    ultrasonic: Optional[UltrasonicReading]
    ultrasonics: Dict[str, UltrasonicReading]
    gripper: Optional[GripperFeedback]
    battery: BatteryReading
    motor_rpms: np.ndarray
    installed_sensors: Tuple[str, ...]
    has_gripper: bool

    @classmethod
    def from_wire(cls, payload: Dict[str, Any], cam0: Optional[np.ndarray], cam1: Optional[np.ndarray]) -> "Observation":
        imu_d = payload.get("imu")
        imu = (
            ImuReading(
                accel=np.array(imu_d["accel"], dtype=np.float64),
                gyro=np.array(imu_d["gyro"], dtype=np.float64),
                timestamp=float(imu_d["timestamp"]),
            )
            if imu_d
            else None
        )
        baro_d = payload.get("barometer")
        baro = (
            BarometerReading(
                altitude_m=float(baro_d["altitude_m"]),
                pressure_pa=float(baro_d["pressure_pa"]),
                timestamp=float(baro_d["timestamp"]),
            )
            if baro_d
            else None
        )
        lidar_d = payload.get("lidar")
        lidar = (
            LidarScan(
                angles=np.array(lidar_d["angles_rad"], dtype=np.float64),
                ranges=np.array(lidar_d["ranges_m"], dtype=np.float64),
                min_range_m=float(lidar_d["min_range_m"]),
                max_range_m=float(lidar_d["max_range_m"]),
                timestamp=float(lidar_d["timestamp"]),
            )
            if lidar_d
            else None
        )
        ultras_out: Dict[str, UltrasonicReading] = {}
        for k, u in (payload.get("ultrasonics") or {}).items():
            ultras_out[k] = UltrasonicReading(
                distance_m=float(u["distance_m"]),
                mount=str(u["mount"]),
                min_range_m=float(u["min_range_m"]),
                max_range_m=float(u["max_range_m"]),
                timestamp=float(u["timestamp"]),
            )
        u_prim_d = payload.get("ultrasonic")
        u_prim = (
            UltrasonicReading(
                distance_m=float(u_prim_d["distance_m"]),
                mount=str(u_prim_d["mount"]),
                min_range_m=float(u_prim_d["min_range_m"]),
                max_range_m=float(u_prim_d["max_range_m"]),
                timestamp=float(u_prim_d["timestamp"]),
            )
            if u_prim_d
            else None
        )
        grip_d = payload.get("gripper")
        grip = (
            GripperFeedback(
                opening_width_m=float(grip_d["opening_width_m"]),
                max_width_m=float(grip_d["max_width_m"]),
                left_pad_contact=bool(grip_d["left_pad_contact"]),
                right_pad_contact=bool(grip_d["right_pad_contact"]),
                object_grasped_sensor=bool(grip_d["object_grasped_sensor"]),
                grip_force_n=float(grip_d["grip_force_n"]),
            )
            if grip_d
            else None
        )
        bat_d = payload.get("battery") or {}
        bat = BatteryReading(
            voltage_v=float(bat_d.get("voltage_v", 0.0)),
            current_a=float(bat_d.get("current_a", 0.0)),
            percentage=float(bat_d.get("percentage", 0.0)),
            depleted=bool(bat_d.get("depleted", False)),
        )
        return cls(
            sim_time=float(payload.get("sim_time", 0.0)),
            camera=cam0,
            camera_secondary=cam1,
            lidar=lidar,
            imu=imu,
            barometer=baro,
            ultrasonic=u_prim,
            ultrasonics=ultras_out,
            gripper=grip,
            battery=bat,
            motor_rpms=np.array(payload.get("motor_rpms", [0, 0, 0, 0]), dtype=np.float64),
            installed_sensors=tuple(payload.get("installed_sensors", [])),
            has_gripper=bool(payload.get("has_gripper", False)),
        )


class OnboardStabilizer:
    """Pure-sensor attitude & altitude PID helper available to participants.

    Delegates control math to CascadedFlightController (physics-normalized for
    any 3"–12" frame) and fuses downward ultrasonic + barometer with outlier
    rejection so flying over tables, equipment, or peer drones never spikes altitude.
    """

    def __init__(
        self,
        hover_throttle: float = 0.55,
        roll_authority: Optional[float] = None,
        pitch_authority: Optional[float] = None,
        yaw_authority: Optional[float] = None,
        motor_time_constant: float = 0.032,
        nominal_voltage_v: Optional[float] = None,
    ) -> None:
        self._controller = CascadedFlightController(
            hover_throttle=hover_throttle,
            roll_authority=roll_authority,
            pitch_authority=pitch_authority,
            yaw_authority=yaw_authority,
            motor_time_constant=motor_time_constant,
            nominal_voltage_v=nominal_voltage_v,
        )
        self.hover_throttle = self._controller.hover_throttle
        self.prev_t: Optional[float] = None
        self._alt_est: float = 0.15
        self._prev_ultra: Optional[float] = None
        self._baro_bias: Optional[float] = None

    @property
    def roll(self) -> float:
        return self._controller.estimator.roll

    @property
    def pitch(self) -> float:
        return self._controller.estimator.pitch

    @property
    def yaw(self) -> float:
        return self._controller.estimator.yaw

    def _estimate_altitude(self, obs: Observation) -> float:
        cos_t = max(0.5, math.cos(self.roll) * math.cos(self.pitch))
        u_valid = (
            obs.ultrasonic is not None
            and obs.ultrasonic.mount == "bottom"
            and obs.ultrasonic.min_range_m + 0.01 < obs.ultrasonic.distance_m < obs.ultrasonic.max_range_m - 0.12
        )
        u_alt = obs.ultrasonic.distance_m * cos_t if u_valid else None
        b_alt = obs.barometer.altitude_m if obs.barometer is not None else None

        if u_alt is not None and b_alt is not None:
            if self._baro_bias is None:
                self._baro_bias = b_alt - u_alt
            b_corr = b_alt - self._baro_bias
            # Reject sudden downward sonar drops caused by flying over benches/chairs/peer drones
            sudden_drop = self._prev_ultra is not None and (self._prev_ultra - u_alt) > 0.26
            below_baro = (b_corr - u_alt) > 0.32
            if sudden_drop or below_baro:
                self._alt_est = 0.65 * self._alt_est + 0.35 * b_corr
            else:
                self._baro_bias = 0.985 * self._baro_bias + 0.015 * (b_alt - u_alt)
                self._alt_est = 0.78 * u_alt + 0.22 * b_corr
            self._prev_ultra = u_alt
        elif u_alt is not None:
            if self._prev_ultra is not None and (self._prev_ultra - u_alt) > 0.32:
                # Slew gently rather than spiking on over-obstacle sonar drop
                self._alt_est = 0.85 * self._alt_est + 0.15 * u_alt
            else:
                self._alt_est = u_alt
            self._prev_ultra = u_alt
        elif b_alt is not None:
            b_corr = b_alt - (self._baro_bias or 0.0)
            self._alt_est = 0.70 * self._alt_est + 0.30 * b_corr

        return self._alt_est

    def compute(
        self,
        obs: Observation,
        target_altitude: float = 1.5,
        target_pitch: float = 0.0,
        target_roll: float = 0.0,
        target_yaw_rate: float = 0.0,
    ) -> Tuple[float, float, float, float]:
        if obs.imu is None:
            return (0.0, 0.0, 0.0, 0.0)
        dt = 0.024 if self.prev_t is None else max(0.004, min(0.1, obs.sim_time - self.prev_t))
        self.prev_t = obs.sim_time
        alt_est = self._estimate_altitude(obs)
        bat_v = obs.battery.voltage_v if obs.battery and obs.battery.voltage_v > 1.0 else None
        motors_idle = bool(obs.motor_rpms.size > 0 and float(np.max(obs.motor_rpms)) < 300.0)
        return self._controller.compute_motors(
            accel=obs.imu.accel,
            gyro=obs.imu.gyro,
            altitude_est=alt_est,
            target_altitude=target_altitude,
            target_pitch=target_pitch,
            target_roll=target_roll,
            target_yaw_rate=target_yaw_rate,
            dt=dt,
            battery_voltage_v=bat_v,
            stationary_hint=motors_idle and alt_est < 0.30,
        )


class DroneControllerAPI:
    """Public drone control interface passed to participant code inside the sandboxed process."""

    def __init__(self, hardware_info: Dict[str, Any]) -> None:
        # Permitted hardware specs of participant's own drone (mass, hover throttle, sensors)
        self.hardware_info: Dict[str, Any] = dict(hardware_info)
        self._current_obs: Optional[Observation] = None
        self._motor_commands: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
        self._gripper_open: float = 1.0
        self._logs: List[str] = []
        self._stabilizer = OnboardStabilizer(
            hover_throttle=float(hardware_info.get("hover_throttle_fraction", 0.55)),
            roll_authority=hardware_info.get("roll_authority_rad_s2"),
            pitch_authority=hardware_info.get("pitch_authority_rad_s2"),
            yaw_authority=hardware_info.get("yaw_authority_rad_s2"),
            motor_time_constant=float(hardware_info.get("motor_time_constant_s", 0.032)),
            nominal_voltage_v=hardware_info.get("nominal_voltage_v"),
        )

    def _set_observation(self, obs: Observation) -> None:
        self._current_obs = obs

    def get_observation(self) -> Observation:
        if self._current_obs is None:
            raise RuntimeError("No sensor observation received yet.")
        return self._current_obs

    def set_motor_commands(
        self, motor_1: float, motor_2: float, motor_3: float, motor_4: float
    ) -> None:
        """Set normalized motor throttle commands in [0.0, 1.0] for FL, FR, RL, RR motors."""
        self._motor_commands = (
            float(np.clip(motor_1, 0.0, 1.0)),
            float(np.clip(motor_2, 0.0, 1.0)),
            float(np.clip(motor_3, 0.0, 1.0)),
            float(np.clip(motor_4, 0.0, 1.0)),
        )

    def set_gripper(self, open_fraction: float) -> None:
        """Command 2-finger servo gripper: 0.0 = closed (grasp), 1.0 = fully open (release)."""
        self._gripper_open = float(np.clip(open_fraction, 0.0, 1.0))

    def stabilize_motors(
        self,
        target_altitude: float = 1.5,
        target_pitch: float = 0.0,
        target_roll: float = 0.0,
        target_yaw_rate: float = 0.0,
    ) -> Tuple[float, float, float, float]:
        """Compute motor commands using ONLY onboard IMU/baro/ultrasonic observations."""
        obs = self.get_observation()
        return self._stabilizer.compute(obs, target_altitude, target_pitch, target_roll, target_yaw_rate)

    def log(self, message: str) -> None:
        if len(self._logs) < 20:
            self._logs.append(str(message)[:300])

    def _consume_action(self) -> Dict[str, Any]:
        logs = list(self._logs)
        self._logs.clear()
        return {
            "motors": list(self._motor_commands),
            "gripper_open": self._gripper_open,
            "logs": logs,
        }
