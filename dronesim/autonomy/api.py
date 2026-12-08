"""Participant-facing Python Autonomy API (strictly zero ground-truth access)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import numpy as np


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
    """Optional pure-sensor attitude & altitude PID helper available to participants.
    Computes normalized motor commands strictly from onboard IMU + barometer/ultrasonic.
    """

    def __init__(self, hover_throttle: float = 0.55) -> None:
        self.hover_throttle = float(hover_throttle)
        self.roll = 0.0
        self.pitch = 0.0
        self.yaw = 0.0
        self.alt_int = 0.0
        self.prev_alt: Optional[float] = None
        self.vz_filt = 0.0
        self.prev_t: Optional[float] = None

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
        dt = 0.02 if self.prev_t is None else max(0.005, min(0.1, obs.sim_time - self.prev_t))
        self.prev_t = obs.sim_time

        ax, ay, az = float(obs.imu.accel[0]), float(obs.imu.accel[1]), float(obs.imu.accel[2])
        gx, gy, gz = float(obs.imu.gyro[0]), float(obs.imu.gyro[1]), float(obs.imu.gyro[2])

        self.roll += gx * dt
        self.pitch += gy * dt
        self.yaw = ((self.yaw + gz * dt + math.pi) % (2.0 * math.pi)) - math.pi
        anorm = math.sqrt(ax * ax + ay * ay + az * az)
        if 4.0 < anorm < 18.0:
            acc_r = math.atan2(ay, az)
            acc_p = math.atan2(-ax, math.sqrt(ay * ay + az * az))
            self.roll = 0.96 * self.roll + 0.04 * acc_r
            self.pitch = 0.96 * self.pitch + 0.04 * acc_p

        # Fuse downward ultrasonic (when in valid range) with barometer for altitude estimate
        alt_est = 0.15
        if obs.ultrasonic is not None and obs.ultrasonic.mount == "bottom" and obs.ultrasonic.distance_m < obs.ultrasonic.max_range_m - 0.1:
            alt_est = obs.ultrasonic.distance_m * max(0.5, math.cos(self.roll) * math.cos(self.pitch))
            if obs.barometer is not None:
                alt_est = 0.75 * alt_est + 0.25 * obs.barometer.altitude_m
        elif obs.barometer is not None:
            alt_est = obs.barometer.altitude_m

        vz_raw = 0.0 if self.prev_alt is None else (alt_est - self.prev_alt) / dt
        self.prev_alt = alt_est
        self.vz_filt = 0.78 * self.vz_filt + 0.22 * float(np.clip(vz_raw, -4.0, 4.0))

        # Scale control authority smoothly by hover_throttle (high-TWR quads need gentler throttle deltas)
        gain_scale = max(0.35, min(1.2, self.hover_throttle / 0.55))
        err = float(np.clip(target_altitude - alt_est, -1.5, 1.5))
        self.alt_int = float(np.clip(self.alt_int + err * dt, -0.35, 0.35))
        thr = self.hover_throttle + gain_scale * (0.20 * err + 0.10 * self.alt_int - 0.18 * self.vz_filt)
        cos_t = max(0.65, math.cos(self.roll) * math.cos(self.pitch))
        thr = float(np.clip(thr / cos_t, 0.12, 0.88))

        tr = float(np.clip(target_roll, -0.28, 0.28))
        tp = float(np.clip(target_pitch, -0.28, 0.28))
        rc = float(np.clip(gain_scale * (0.20 * (tr - self.roll) - 0.055 * gx), -0.14, 0.14))
        pc = float(np.clip(gain_scale * (0.20 * (tp - self.pitch) - 0.055 * gy), -0.14, 0.14))
        yc = float(np.clip(gain_scale * (0.18 * (target_yaw_rate - gz)), -0.14, 0.14))

        return (
            float(np.clip(thr + rc - pc + yc, 0.0, 1.0)),
            float(np.clip(thr - rc - pc - yc, 0.0, 1.0)),
            float(np.clip(thr + rc + pc - yc, 0.0, 1.0)),
            float(np.clip(thr - rc + pc + yc, 0.0, 1.0)),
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
            hover_throttle=float(hardware_info.get("hover_throttle_fraction", 0.55))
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
