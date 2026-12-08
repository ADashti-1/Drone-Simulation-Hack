"""Example 4: Track A Autonomous Hoop Navigation (Camera Visual Servoing + LiDAR Safety).

Autonomously takes off, discovers hoops via RGB camera, aligns to hoop center,
flies straight through, avoids lab walls/equipment with LiDAR, and scans for the next hoop.
"""

import cv2
import numpy as np


class AutonomousDrone:
    def __init__(self):
        self.mode = "TAKEOFF"
        self.target_alt = 1.45
        self.burst_until = 0.0
        self.scan_dir = 1.0
        self.lost_frames = 0

    def _detect_hoop(self, rgb):
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        mask = cv2.inRange(hsv, np.array([3, 125, 85]), np.array([25, 255, 255]))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(mask)
        if num_labels <= 1:
            return None

        # Combine orange ring segments into the largest cluster bounding box
        ys, xs = np.where(mask > 0)
        if len(xs) < 20:
            return None
        h, w = rgb.shape[:2]
        x_min, x_max = int(np.min(xs)), int(np.max(xs))
        y_min, y_max = int(np.min(ys)), int(np.max(ys))
        cx = 0.5 * (x_min + x_max)
        cy = 0.5 * (y_min + y_max)
        span_x = (x_max - x_min) / float(w)
        span_y = (y_max - y_min) / float(h)
        err_x = (cx - w * 0.5) / (w * 0.5)
        err_y = (cy - h * 0.5) / (h * 0.5)
        return err_x, err_y, max(span_x, span_y)

    def step(self, drone):
        obs = drone.get_observation()
        t = obs.sim_time
        pitch = 0.0
        roll = 0.0
        yaw_rate = 0.0

        alt = obs.ultrasonic.distance_m if (obs.ultrasonic and obs.ultrasonic.mount == "bottom") else (
            obs.barometer.altitude_m if obs.barometer else 0.0
        )

        # LiDAR close-range wall safety check
        front_clear = 10.0
        left_clear = 10.0
        right_clear = 10.0
        if obs.lidar is not None:
            a, r = obs.lidar.angles, obs.lidar.ranges
            fm = (a < 0.42) | (a > 2.0 * np.pi - 0.42)
            lm = (a >= 0.42) & (a < 1.65)
            rm = (a > 2.0 * np.pi - 1.65) & (a <= 2.0 * np.pi - 0.42)
            front_clear = float(np.min(r[fm])) if np.any(fm) else 10.0
            left_clear = float(np.mean(r[lm])) if np.any(lm) else 10.0
            right_clear = float(np.mean(r[rm])) if np.any(rm) else 10.0

        if self.mode == "TAKEOFF":
            if t > 1.8 and alt > 1.15:
                self.mode = "SEARCH"
                drone.log("Takeoff complete -> SEARCH")
        elif self.mode == "PASS_THROUGH":
            # Commit straight forward through the hoop center while rim leaves FOV
            pitch = 0.13
            if t >= self.burst_until or front_clear < 0.85:
                self.mode = "SEARCH"
                self.lost_frames = 0
                drone.log("Hoop transit finished -> SEARCH next hoop")
        else:
            det = self._detect_hoop(obs.camera) if obs.camera is not None else None
            if det is not None:
                self.lost_frames = 0
                err_x, err_y, span = det
                yaw_rate = float(np.clip(-err_x * 1.15, -0.75, 0.75))
                self.target_alt = float(np.clip(self.target_alt - err_y * 0.045, 0.90, 3.05))
                roll = float(np.clip(err_x * 0.04, -0.05, 0.05))

                if span > 0.56 and abs(err_x) < 0.30:
                    # Close to hoop ring and centered: commit straight transit!
                    self.mode = "PASS_THROUGH"
                    self.burst_until = t + 1.35
                    pitch = 0.14
                    drone.log(f"Passing through hoop (span={span:.2f})")
                elif abs(err_x) < 0.40:
                    pitch = 0.11
                else:
                    pitch = 0.03
            else:
                self.lost_frames += 1
                if front_clear < 1.15:
                    pitch = -0.04
                    self.scan_dir = 1.0 if left_clear >= right_clear else -1.0
                yaw_rate = 0.48 * self.scan_dir
                # Gentle vertical bob while searching for elevated/low hoops
                self.target_alt = 1.65 + 0.40 * float(np.sin(t * 0.55))

        # Final safety wall brake
        if front_clear < 0.72 and self.mode != "PASS_THROUGH":
            pitch = min(pitch, -0.05)

        cmds = drone.stabilize_motors(
            target_altitude=self.target_alt,
            target_pitch=pitch,
            target_roll=roll,
            target_yaw_rate=yaw_rate,
        )
        drone.set_motor_commands(*cmds)
