"""Onboard-sensor-only quadcopter attitude estimator and physics-normalized PID controller.

Operates strictly on noisy onboard IMU, barometer, and ultrasonic observations
(zero ground truth) and outputs normalized motor throttle commands in [0.0, 1.0].
"""

from __future__ import annotations

import math
from typing import Optional, Tuple

import numpy as np

GRAVITY = 9.81


class ComplementaryAttitudeEstimator:
    """Quaternion Mahony PI attitude estimator driven strictly by onboard IMU.

    Uses full unit-quaternion kinematics (eliminating Euler roll/pitch/yaw coupling)
    with gentle specific-force proportional-integral tilt correction tuned for
    quadcopter flight where lateral accelerometer signal builds with aerodynamic drag.
    """

    def __init__(self, alpha: float = 0.985) -> None:
        self.alpha = float(alpha)
        self.reset()

    def reset(self, yaw: float = 0.0) -> None:
        half_y = 0.5 * float(yaw)
        self.qw = math.cos(half_y)
        self.qx = 0.0
        self.qy = 0.0
        self.qz = math.sin(half_y)
        self.roll = 0.0
        self.pitch = 0.0
        self.yaw = float(yaw)
        self._gyro_bias = np.zeros(3, dtype=np.float64)

    def update(
        self,
        accel_body: np.ndarray,
        gyro_body: np.ndarray,
        dt: float,
        stationary_hint: bool = False,
    ) -> Tuple[float, float, float]:
        dt = max(1e-4, min(0.1, float(dt)))
        ax, ay, az = float(accel_body[0]), float(accel_body[1]), float(accel_body[2])
        gx, gy, gz = float(gyro_body[0]), float(gyro_body[1]), float(gyro_body[2])

        anorm = math.sqrt(ax * ax + ay * ay + az * az)
        gnorm = math.sqrt(gx * gx + gy * gy + gz * gz)

        # Calibrate gyro bias strictly when stationary on the ground (never in flight)
        if stationary_hint and gnorm < 0.06 and abs(anorm - GRAVITY) < 0.5:
            self._gyro_bias = 0.85 * self._gyro_bias + 0.15 * np.array([gx, gy, gz], dtype=np.float64)

        wx = gx - float(self._gyro_bias[0])
        wy = gy - float(self._gyro_bias[1])
        wz = gz - float(self._gyro_bias[2])

        # Mahony PI specific-force tilt correction on body X/Y (never perturbs yaw)
        if 6.5 < anorm < 13.5:
            inv_a = 1.0 / anorm
            ax_n, ay_n, az_n = ax * inv_a, ay * inv_a, az * inv_a
            # Estimated body-frame +Z_world unit vector from current quaternion
            vx = 2.0 * (self.qx * self.qz - self.qw * self.qy)
            vy = 2.0 * (self.qw * self.qx + self.qy * self.qz)
            vz = self.qw * self.qw - self.qx * self.qx - self.qy * self.qy + self.qz * self.qz
            # Cross product (measured_up x estimated_up) gives corrective body rotation
            ex = ay_n * vz - az_n * vy
            ey = az_n * vx - ax_n * vz

            if stationary_hint:
                kp_acc = 1.5
            else:
                accel_dev = abs(anorm - GRAVITY)
                # Gentle tilt correction (tau ~ 10s >> drag time constant ~2.5s) prevents
                # transient zero-lateral-accel thrust from fighting true tilt during flight
                kp_acc = 0.10 / (1.0 + 0.8 * accel_dev)

            wx += kp_acc * ex
            wy += kp_acc * ey

        # Exact quaternion kinematics: q_dot = 0.5 * q (x) [0, wx, wy, wz]
        half_dt = 0.5 * dt
        qw, qx, qy, qz = self.qw, self.qx, self.qy, self.qz
        self.qw = qw + (-qx * wx - qy * wy - qz * wz) * half_dt
        self.qx = qx + (qw * wx + qy * wz - qz * wy) * half_dt
        self.qy = qy + (qw * wy - qx * wz + qz * wx) * half_dt
        self.qz = qz + (qw * wz + qx * wy - qy * wx) * half_dt

        qnorm = math.sqrt(self.qw * self.qw + self.qx * self.qx + self.qy * self.qy + self.qz * self.qz)
        if qnorm > 1e-12:
            inv_q = 1.0 / qnorm
            self.qw *= inv_q
            self.qx *= inv_q
            self.qy *= inv_q
            self.qz *= inv_q
        else:
            self.reset()

        # Extract ZYX Euler angles (roll around +X, pitch around +Y, yaw around +Z)
        sinr_cosp = 2.0 * (self.qw * self.qx + self.qy * self.qz)
        cosr_cosp = 1.0 - 2.0 * (self.qx * self.qx + self.qy * self.qy)
        self.roll = math.atan2(sinr_cosp, cosr_cosp)

        sinp = max(-1.0, min(1.0, 2.0 * (self.qw * self.qy - self.qz * self.qx)))
        self.pitch = math.asin(sinp)

        siny_cosp = 2.0 * (self.qw * self.qz + self.qx * self.qy)
        cosy_cosp = 1.0 - 2.0 * (self.qy * self.qy + self.qz * self.qz)
        self.yaw = math.atan2(siny_cosp, cosy_cosp)

        return self.roll, self.pitch, self.yaw

    @property
    def gyro_bias(self) -> np.ndarray:
        return self._gyro_bias


class CascadedFlightController:
    """Physics-normalized altitude + attitude + rate PID controller outputting 4 motor commands [0..1].

    Motor layout (X-config, +X forward, +Y left, +Z up):
      M0 (FL: +X, +Y, CW  -> +Z yaw reaction)
      M1 (FR: +X, -Y, CCW -> -Z yaw reaction)
      M2 (RL: -X, +Y, CCW -> -Z yaw reaction)
      M3 (RR: -X, -Y, CW  -> +Z yaw reaction)

    Torque sign checks (right-hand rule):
      +Roll  (right wing down, around +X): increase Left (M0, M2), decrease Right (M1, M3)
      +Pitch (nose down, around +Y):       increase Rear (M2, M3), decrease Front (M0, M1)
      +Yaw   (CCW nose left, around +Z):   increase CW motors (M0, M3), decrease CCW (M1, M2)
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
        self.hover_throttle = float(np.clip(hover_throttle, 0.15, 0.90))
        self.roll_authority = max(120.0, float(roll_authority) if roll_authority else 950.0)
        self.pitch_authority = max(120.0, float(pitch_authority) if pitch_authority else self.roll_authority)
        self.yaw_authority = max(12.0, float(yaw_authority) if yaw_authority else 65.0)
        self.motor_time_constant = max(0.015, min(0.15, float(motor_time_constant)))
        self.nominal_voltage_v = float(nominal_voltage_v) if nominal_voltage_v else None

        # Phase-margin-safe physical attitude/rate gains scaled by motor lag + control interval
        eff_delay = self.motor_time_constant + 0.016
        self._kd_phys = float(np.clip(0.56 / eff_delay, 6.8, 13.5))
        omega_n = self._kd_phys / (2.0 * 0.85)  # well-damped, crisp response without ringing
        self._kp_phys = max(28.0, omega_n * omega_n)
        self._ki_phys = 1.05 * self._kp_phys
        self._ky_phys = float(np.clip(0.32 / eff_delay, 3.0, 6.5))

        self.estimator = ComplementaryAttitudeEstimator()
        self.reset()

    def reset(self) -> None:
        self.alt_int = 0.0
        self.roll_int = 0.0
        self.pitch_int = 0.0
        self.prev_alt: Optional[float] = None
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
        battery_voltage_v: Optional[float] = None,
        stationary_hint: Optional[bool] = None,
    ) -> Tuple[float, float, float, float]:
        dt = max(1e-3, min(0.1, float(dt)))
        stationary = (
            bool(stationary_hint)
            if stationary_hint is not None
            else (altitude_est < 0.22 and target_altitude < 0.20)
        )
        roll, pitch, _yaw = self.estimator.update(accel, gyro, dt, stationary_hint=stationary)

        bias = self.estimator.gyro_bias
        p_rate = float(gyro[0]) - float(bias[0])
        q_rate = float(gyro[1]) - float(bias[1])
        r_rate = float(gyro[2]) - float(bias[2])

        # Vertical velocity estimate (low-pass filtered finite difference)
        if self.prev_alt is None:
            vz_raw = 0.0
        else:
            vz_raw = (altitude_est - self.prev_alt) / dt
        self.prev_alt = altitude_est
        alpha_vz = math.exp(-dt / 0.08)
        self.vz_filt = alpha_vz * self.vz_filt + (1.0 - alpha_vz) * float(np.clip(vz_raw, -5.0, 5.0))

        # Voltage-compensated hover throttle (handles fresh 4.2V/cell LiPo & discharge sag cleanly)
        eff_hover = self.hover_throttle
        if battery_voltage_v is not None and self.nominal_voltage_v and battery_voltage_v > 3.0:
            v_scale = float(np.clip(self.nominal_voltage_v / battery_voltage_v, 0.72, 1.35))
            eff_hover = float(np.clip(self.hover_throttle * v_scale, 0.12, 0.88))

        # Altitude PID in physical vertical acceleration (m/s^2) with anti-windup
        alt_err = float(np.clip(target_altitude - altitude_est, -1.6, 1.6))
        if (target_altitude > 0.10 or altitude_est > 0.20) and abs(alt_err) < 0.38 and abs(self.vz_filt) < 0.40:
            self.alt_int = float(np.clip(self.alt_int + alt_err * dt, -4.5, 4.5))
        elif target_altitude <= 0.10 and altitude_est <= 0.20:
            self.alt_int *= 0.85

        az_cmd = 3.4 * alt_err + 1.25 * self.alt_int - 4.0 * self.vz_filt
        du_alt = az_cmd * (eff_hover / (2.0 * GRAVITY))
        cos_tilt = max(0.60, math.cos(roll) * math.cos(pitch))
        throttle = float(np.clip((eff_hover + du_alt) / cos_tilt, 0.08, 0.92))

        # Attitude + rate PID normalized by per-axis physical angular acceleration authority
        target_roll = float(np.clip(target_roll, -0.35, 0.35))
        target_pitch = float(np.clip(target_pitch, -0.35, 0.35))
        roll_err = target_roll - roll
        pitch_err = target_pitch - pitch

        if target_altitude > 0.15 or altitude_est > 0.22:
            self.roll_int = float(np.clip(self.roll_int + roll_err * dt, -0.25, 0.25))
            self.pitch_int = float(np.clip(self.pitch_int + pitch_err * dt, -0.25, 0.25))
        else:
            self.roll_int *= 0.85
            self.pitch_int *= 0.85

        roll_acc = self._kp_phys * roll_err + self._ki_phys * self.roll_int - self._kd_phys * p_rate
        pitch_acc = self._kp_phys * pitch_err + self._ki_phys * self.pitch_int - self._kd_phys * q_rate
        yaw_acc = self._ky_phys * (float(np.clip(target_yaw_rate, -2.5, 2.5)) - r_rate)

        roll_cmd = float(np.clip(roll_acc / self.roll_authority, -0.20, 0.20))
        pitch_cmd = float(np.clip(pitch_acc / self.pitch_authority, -0.20, 0.20))
        yaw_cmd = float(np.clip(yaw_acc / self.yaw_authority, -0.22, 0.22))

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
