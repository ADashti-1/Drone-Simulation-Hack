"""Example 4: Track A Autonomous Hoop Navigation (Camera Visual Servoing + LiDAR Safety).

Autonomously takes off, discovers hoops via onboard RGB camera connected components,
aligns to hoop center, flies through, avoids walls/equipment/peer drones with LiDAR,
and recovers cleanly if an obstacle blocks transit.
"""

import cv2
import numpy as np


class AutonomousDrone:
    def __init__(self):
        self.initialized = False
        self.mode = "TAKEOFF"
        self.target_alt = 1.45
        self.takeoff_ready_t = 1.6
        self.burst_until = 0.0
        self.recover_until = 0.0
        self.recover_dir = 1.0
        self.scan_dir = 1.0
        self.drone_index = 0
        self.fleet_size = 1

    def _init_from_fleet(self, drone):
        self.initialized = True
        hw = drone.hardware_info or {}
        self.drone_index = int(hw.get("drone_index", 0))
        self.fleet_size = max(1, int(hw.get("fleet_size", 1)))
        # Stagger departure slightly when running a multi-drone fleet so teammates
        # don't converge into the first hoop simultaneously, and scan inward toward lab center
        self.takeoff_ready_t = 1.4 + self.drone_index * 1.35
        self.target_alt = 1.35 + (self.drone_index % 3) * 0.14
        self.scan_dir = 1.0 if self.drone_index < (self.fleet_size * 0.5) else -1.0

    def _detect_hoop(self, rgb):
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        mask = cv2.inRange(hsv, np.array([4, 140, 95]), np.array([24, 255, 255]))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))

        num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(mask)
        if num_labels <= 1:
            return None

        h, w = rgb.shape[:2]
        areas = stats[1:, cv2.CC_STAT_AREA]
        best_idx = int(np.argmax(areas)) + 1
        if int(stats[best_idx, cv2.CC_STAT_AREA]) < 15:
            return None

        # Cluster only segments near the primary hoop ring (never merge distant hoops)
        bx, by = float(centroids[best_idx][0]), float(centroids[best_idx][1])
        cluster = np.zeros_like(mask)
        for lbl in range(1, num_labels):
            if int(stats[lbl, cv2.CC_STAT_AREA]) < 8:
                continue
            cx_l, cy_l = float(centroids[lbl][0]), float(centroids[lbl][1])
            if abs(cx_l - bx) < w * 0.42 and abs(cy_l - by) < h * 0.48:
                cluster[labels == lbl] = 255

        ys, xs = np.where(cluster > 0)
        if len(xs) < 20:
            return None

        x_min, x_max = int(np.min(xs)), int(np.max(xs))
        y_min, y_max = int(np.min(ys)), int(np.max(ys))
        cx = 0.5 * (x_min + x_max)
        cy = 0.5 * (y_min + y_max)
        span_x = (x_max - x_min) / float(w)
        span_y = (y_max - y_min) / float(h)
        err_x = (cx - w * 0.5) / (w * 0.5)
        err_y = (cy - h * 0.5) / (h * 0.5)
        return err_x, err_y, max(span_x, span_y), span_x, span_y

    def step(self, drone):
        if not self.initialized:
            self._init_from_fleet(drone)

        obs = drone.get_observation()
        t = obs.sim_time
        pitch = 0.0
        roll = 0.0
        yaw_rate = 0.0

        if obs.ultrasonic is not None and obs.ultrasonic.mount == "bottom":
            alt = obs.ultrasonic.distance_m
        elif obs.barometer is not None:
            alt = obs.barometer.altitude_m
        else:
            alt = self.target_alt

        # 360-degree LiDAR obstacle & peer-drone clearance sectors
        front_clear = 10.0
        left_clear = 10.0
        right_clear = 10.0
        if obs.lidar is not None and len(obs.lidar.ranges) > 0:
            a, r = obs.lidar.angles, obs.lidar.ranges
            fm = (a < 0.38) | (a > 2.0 * np.pi - 0.38)
            lm = (a >= 0.38) & (a < 1.65)
            rm = (a > 2.0 * np.pi - 1.65) & (a <= 2.0 * np.pi - 0.38)
            front_clear = float(np.min(r[fm])) if np.any(fm) else 10.0
            left_clear = float(np.min(r[lm])) if np.any(lm) else 10.0
            right_clear = float(np.min(r[rm])) if np.any(rm) else 10.0

        if self.mode == "TAKEOFF":
            if t >= self.takeoff_ready_t and alt > 1.05:
                self.mode = "SEARCH"
                drone.log("Takeoff complete -> SEARCH")

        elif self.mode == "RECOVER":
            # Back off and sidestep cleanly if close to a wall, rim, or peer drone
            pitch = -0.09
            roll = 0.05 * self.recover_dir
            yaw_rate = 0.42 * self.recover_dir
            if t >= self.recover_until and front_clear > 1.10:
                self.mode = "SEARCH"
                drone.log("Obstacle cleared -> SEARCH")

        elif self.mode == "PASS_THROUGH":
            pitch = 0.13
            # Keep gentle visual centering while the hoop rim is still inside the camera FOV
            det_pt = self._detect_hoop(obs.camera) if obs.camera is not None else None
            if det_pt is not None:
                ex_pt, ey_pt, _sp, _sx, _sy = det_pt
                yaw_rate = float(np.clip(-ex_pt * 0.55, -0.35, 0.35))
                roll = float(np.clip(ex_pt * 0.04, -0.04, 0.04))
                self.target_alt = float(np.clip(self.target_alt - (ey_pt + 0.06) * 0.04, 0.90, 3.05))
            if front_clear < 0.50:
                self.mode = "RECOVER"
                self.recover_dir = 1.0 if left_clear >= right_clear else -1.0
                self.recover_until = t + 1.05
                drone.log(f"Close contact ({front_clear:.2f}m) -> RECOVER")
            elif t >= self.burst_until:
                self.mode = "SEARCH"
                drone.log("Hoop transit finished -> SEARCH next hoop")

        else:
            det = self._detect_hoop(obs.camera) if obs.camera is not None else None
            if det is not None:
                err_x, err_y, span, span_x, span_y = det
                yaw_rate = float(np.clip(-err_x * 1.25, -0.82, 0.82))
                # Compensate mild forward-pitch camera tilt so drone aligns cleanly to hoop center height
                self.target_alt = float(np.clip(self.target_alt - (err_y + 0.08) * 0.072, 0.90, 3.05))
                roll = float(np.clip(err_x * 0.055, -0.06, 0.06))

                # Commit straight through once close (~1.0m) AND centered horizontally & vertically
                if span > 0.66 and min(span_x, span_y) > 0.24 and abs(err_x) < 0.18 and abs(err_y) < 0.24:
                    self.mode = "PASS_THROUGH"
                    self.burst_until = t + 1.25
                    pitch = 0.13
                    drone.log(f"Passing through hoop (span={span:.2f})")
                elif abs(err_x) < 0.22 and abs(err_y) < 0.26:
                    pitch = 0.10
                elif abs(err_x) < 0.38:
                    pitch = 0.045
                else:
                    pitch = 0.01
            else:
                if front_clear < 1.15:
                    pitch = -0.04
                    self.scan_dir = 1.0 if left_clear >= right_clear else -1.0
                yaw_rate = 0.48 * self.scan_dir
                self.target_alt = 1.55 + 0.36 * float(np.sin(t * 0.55 + self.drone_index * 1.1))

            # Lateral peer/wall cushion & front wall brake
            if left_clear < 0.65:
                roll = max(roll, 0.05)
            elif right_clear < 0.65:
                roll = min(roll, -0.05)
            if front_clear < 0.72:
                self.mode = "RECOVER"
                self.recover_dir = 1.0 if left_clear >= right_clear else -1.0
                self.recover_until = t + 0.95
                pitch = -0.07

        cmds = drone.stabilize_motors(
            target_altitude=self.target_alt,
            target_pitch=pitch,
            target_roll=roll,
            target_yaw_rate=yaw_rate,
        )
        drone.set_motor_commands(*cmds)
