"""Onboard-sensor-only quadcopter attitude/velocity/altitude PID flight controller.

Used by starter autonomy scripts and physics tests. Operates strictly on noisy onboard
sensor readings (IMU, barometer, ultrasonic) and outputs normalized motor commands [0..1].
"""

from __future__ import annotations

import math
from typing import Tuple

import numpy as np


class ComplementaryAttitudeEstimator:
    """Estimates roll, pitch, yaw from noisy onboard IMU accelerometer + gyroscope only."""

    def __init__(self, alpha: float = 0.985) -> None:
        self.alpha = alpha
        self.roll = 0.0
        self.pitch = 0.0
        self.yaw = 0.0

    def reset(self, yaw: float = 0.0) -> None:
        self.roll = 0.0
        self.pitch = 0.0
        self.yaw = yaw

    def update(self, accel_body: np.ndarray, gyro_body: np.ndarray, dt: float) -> Tuple[float, float, float]:
        gx, gy, gz = float(gyro_body[0]), float(gyro_body[1]), float(gyro_body[2])
        self.roll += gx * dt
        self.pitch += gy * dt
        self.yaw += gz * dt
        # Wrap yaw to [-pi, pi]
        self.yaw = (self.yaw + math.pi) % (2.0 * math.pi) - math.pi

        ax, ay, az = float(accel_body[0]), float(accel_body[1]), float(accel_body[2])
        anorm = math.sqrt(ax * ax + ay * ay + az * az)
        if 4.0 < anorm < 18.0:
            # Specific force when stationary in +Z up frame is (0, 0, +g)
            acc_roll = math.atan2(ay, az)
            acc_pitch = math.atan2(-ax, math.sqrt(ay * ay + az * az))
            self.roll = self.alpha * self.roll + (1.0 - self.alpha) * acc_roll
            self.pitch = self.alpha * self.pitch + (1.0 - self.alpha) * acc_pitch

        return self.roll, self.pitch, self.yaw


class CascadedFlightController:
    """Cascaded altitude + attitude + rate PID controller outputting 4 motor commands [0..1].

    Motor layout (X-config, +X forward, +Y left, +Z up):
      M0 (FL: +X, +Y, CW -> +Z yaw reaction)
      M1 (FR: +X, -Y, CCW -> -Z yaw reaction)
      M2 (RL: -X, +Y, CCW -> -Z yaw reaction)
      M3 (RR: -X, -Y, CW -> +Z yaw reaction)

    Torque sign checks (right-hand rule):
      +Roll  (right wing down, around +X): increase Left (M0, M2), decrease Right (M1, M3)
      +Pitch (nose down, around +Y):       increase Rear (M2, M3), decrease Front (M0, M1)
      +Yaw   (CCW nose left, around +Z):   increase CW motors (M0, M3), decrease CCW (M1, M2)
    """

    def __init__(self, hover_throttle: float = 0.55) -> None:
        self.hover_throttle = float(hover_throttle)
        self.alt_int = 0.0
        self.prev_alt = None
        self.vz_filt = 0.0
        self.estimator = ComplementaryAttitudeEstimator()

    def reset(self) -> None:
        self.alt_int = 0.0
        self.prev_alt = None
        self.vz_filt = 0.0
        self.estimator.reset()

    def compute_motors(
        self,
        accel: np.ndarray,
        gyro: np.ndarray,
        altitude_est: float,
        target_altitude: float,
        target_pitch: float = 0.0,
        target_roll: float = 0.0,
        target_yaw_rate: float = 0.0,
        dt: float = 0.02,
    ) -> Tuple[float, float, float, float]:
        roll, pitch, _yaw = self.estimator.update(accel, gyro, dt)
        p_rate, q_rate, r_rate = float(gyro[0]), float(gyro[1]), float(gyro[2])

        # Vertical velocity estimate from altitude finite diff (low-pass filtered)
        if self.prev_alt is None:
            vz_raw = 0.0
        else:
            vz_raw = (altitude_est - self.prev_alt) / max(dt, 1e-3)
        self.prev_alt = altitude_est
        self.vz_filt = 0.72 * self.vz_filt + 0.28 * float(np.clip(vz_raw, -6.0, 6.0))

        # Altitude PID
        alt_err = target_altitude - altitude_est
        self.alt_int = float(np.clip(self.alt_int + alt_err * dt, -0.45, 0.45))
        throttle = self.hover_throttle + 0.34 * alt_err + 0.16 * self.alt_int - 0.24 * self.vz_filt
        # Tilt thrust compensation
        cos_tilt = max(0.55, math.cos(roll) * math.cos(pitch))
        throttle = float(np.clip(throttle / cos_tilt, 0.08, 0.96))

        # Attitude + rate PD
        target_roll = float(np.clip(target_roll, -0.42, 0.42))
        target_pitch = float(np.clip(target_pitch, -0.42, 0.42))
        roll_cmd = 0.42 * (target_roll - roll) - 0.10 * p_rate
        pitch_cmd = 0.42 * (target_pitch - pitch) - 0.10 * q_rate
        yaw_cmd = 0.28 * (target_yaw_rate - r_rate)

        roll_cmd = float(np.clip(roll_cmd, -0.25, 0.25))
        pitch_cmd = float(np.clip(pitch_cmd, -0.25, 0.25))
        yaw_cmd = float(np.clip(yaw_cmd, -0.22, 0.22))

        m0 = throttle + roll_cmd - pitch_cmd + yaw_cmd  # FL (+x, +y, CW)
        m1 = throttle - roll_cmd - pitch_cmd - yaw_cmd  # FR (+x, -y, CCW)
        m2 = throttle + roll_cmd + pitch_cmd - yaw_cmd  # RL (-x, +y, CCW)
        m3 = throttle - roll_cmd + pitch_cmd + yaw_cmd  # RR (-x, -y, CW)

        return (
            float(np.clip(m0, 0.0, 1.0)),
            float(np.clip(m1, 0.0, 1.0)),
            float(np.clip(m2, 0.0, 1.0)),
            float(np.clip(m3, 0.0, 1.0)),
        )
