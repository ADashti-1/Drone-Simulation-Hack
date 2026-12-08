"""Example 6: Track B Autonomous Object Retrieval & Drop-Off Delivery.

State machine using ONLY onboard front/downward cameras, 360-degree LiDAR,
ultrasonic, IMU, and permitted gripper tactile sensors (zero ground truth):
TAKEOFF -> DISPERSE -> SEARCH_OBJECT -> ALIGN_GRASP -> GRASP -> LIFT ->
SEARCH_DROPZONE -> RELEASE.
"""

import cv2
import numpy as np


class AutonomousDrone:
    def __init__(self):
        self.initialized = False
        self.state = "TAKEOFF"
        self.cruise_alt = 1.15
        self.target_alt = 1.15
        self.grasp_timer = 0.0
        self.disperse_until = 0.0
        self.gripper_open = 1.0
        self.drone_index = 0
        self.fleet_size = 1
        self.scan_dir = 1.0

    def _init_from_fleet(self, drone):
        self.initialized = True
        hw = drone.hardware_info or {}
        self.drone_index = int(hw.get("drone_index", 0))
        self.fleet_size = max(1, int(hw.get("fleet_size", 1)))
        # Assign distinct cruise altitudes & initial search sectors for multi-drone fleets
        self.cruise_alt = 1.10 + (self.drone_index % 3) * 0.24
        self.target_alt = self.cruise_alt
        self.scan_dir = 1.0 if (self.drone_index % 2 == 0) else -1.0

    def _best_blob(self, mask, min_px, max_frac=0.35):
        num_labels, _, stats, centroids = cv2.connectedComponentsWithStats(mask)
        if num_labels <= 1:
            return None
        h, w = mask.shape[:2]
        max_px = int(h * w * max_frac)
        best_lbl = -1
        best_area = 0
        for lbl in range(1, num_labels):
            area = int(stats[lbl, cv2.CC_STAT_AREA])
            if min_px <= area <= max_px and area > best_area:
                best_area = area
                best_lbl = lbl
        if best_lbl < 0:
            return None
        cx = float(centroids[best_lbl][0])
        cy = float(centroids[best_lbl][1])
        return (
            (cx - w * 0.5) / (w * 0.5),
            (cy - h * 0.5) / (h * 0.5),
            best_area / float(w * h),
        )

    def _find_object(self, rgb):
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        # Vivid retrieval object mask (excludes neutral lab furniture, drones, and emerald pads)
        vivid = cv2.inRange(hsv, np.array([0, 155, 95]), np.array([179, 255, 255]))
        emerald = cv2.inRange(hsv, np.array([62, 110, 80]), np.array([105, 255, 255]))
        mask = cv2.bitwise_and(vivid, cv2.bitwise_not(emerald))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        return self._best_blob(mask, min_px=10, max_frac=0.25)

    def _find_drop_zone(self, rgb):
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        mask = cv2.inRange(hsv, np.array([64, 130, 85]), np.array([104, 255, 255]))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        return self._best_blob(mask, min_px=20, max_frac=0.60)

    def _lidar_sectors(self, obs):
        front_c, left_c, right_c = 10.0, 10.0, 10.0
        if obs.lidar is not None and len(obs.lidar.ranges) > 0:
            a, r = obs.lidar.angles, obs.lidar.ranges
            fm = (a < 0.45) | (a > 2.0 * np.pi - 0.45)
            lm = (a >= 0.45) & (a < 1.75)
            rm = (a > 2.0 * np.pi - 1.75) & (a <= 2.0 * np.pi - 0.45)
            front_c = float(np.min(r[fm])) if np.any(fm) else 10.0
            left_c = float(np.min(r[lm])) if np.any(lm) else 10.0
            right_c = float(np.min(r[rm])) if np.any(rm) else 10.0
        return front_c, left_c, right_c

    def step(self, drone):
        if not self.initialized:
            self._init_from_fleet(drone)

        obs = drone.get_observation()
        t = obs.sim_time
        pitch, roll, yaw_rate = 0.0, 0.0, 0.0
        if obs.ultrasonic is not None and obs.ultrasonic.mount == "bottom":
            alt = obs.ultrasonic.distance_m
        elif obs.barometer is not None:
            alt = obs.barometer.altitude_m
        else:
            alt = 0.5
        grasped = bool(obs.gripper and obs.gripper.object_grasped_sensor)
        front_c, left_c, right_c = self._lidar_sectors(obs)

        front_cam = obs.camera
        down_cam = obs.camera_secondary if obs.camera_secondary is not None else obs.camera

        if self.state == "TAKEOFF":
            self.gripper_open = 1.0
            self.target_alt = self.cruise_alt
            if t > 1.8 and alt > self.cruise_alt - 0.25:
                if self.fleet_size > 1 and self.drone_index > 0:
                    # Fan out into separate lab sectors before searching
                    self.state = "DISPERSE"
                    self.disperse_until = t + 1.1 + 0.35 * self.drone_index
                    drone.log("Track B: Takeoff done -> DISPERSE")
                else:
                    self.state = "SEARCH_OBJECT"
                    drone.log("Track B: Takeoff done -> SEARCH_OBJECT")

        elif self.state == "DISPERSE":
            self.gripper_open = 1.0
            self.target_alt = self.cruise_alt
            yaw_rate = 0.55 * self.scan_dir
            pitch = 0.06 if front_c > 1.25 else -0.03
            if t >= self.disperse_until:
                self.state = "SEARCH_OBJECT"
                drone.log("Track B: Dispersed -> SEARCH_OBJECT")

        elif self.state == "SEARCH_OBJECT":
            self.gripper_open = 1.0
            self.target_alt = self.cruise_alt
            det_down = self._find_object(down_cam) if down_cam is not None else None
            det_front = self._find_object(front_cam) if front_cam is not None else None

            if det_down is not None and down_cam is not front_cam:
                self.state = "ALIGN_GRASP"
                drone.log("Object below -> ALIGN_GRASP")
            elif det_front is not None:
                ex, _ey, area = det_front
                yaw_rate = float(np.clip(-ex * 0.85, -0.55, 0.55))
                if abs(ex) < 0.35:
                    pitch = 0.07
                if area > 0.020:
                    self.state = "ALIGN_GRASP"
                    drone.log("Object close -> ALIGN_GRASP")
            else:
                yaw_rate = 0.42 * self.scan_dir
                pitch = 0.04 if front_c > 1.3 else 0.0

        elif self.state == "ALIGN_GRASP":
            self.gripper_open = 1.0
            det = self._find_object(down_cam) if down_cam is not None else None
            if det is not None:
                ex, ey, _ = det
                roll = float(np.clip(ex * 0.08, -0.07, 0.07))
                pitch = float(np.clip(-ey * 0.08, -0.07, 0.07))
                if abs(ex) < 0.20 and abs(ey) < 0.20:
                    self.target_alt = max(0.18, self.target_alt - 0.025)
                if alt < 0.26:
                    self.state = "GRASP"
                    self.grasp_timer = t + 0.8
                    self.gripper_open = 0.0
                    drone.log("Closing gripper on object")
            else:
                self.target_alt = self.cruise_alt
                self.state = "SEARCH_OBJECT"

        elif self.state == "GRASP":
            self.gripper_open = 0.0
            self.target_alt = 0.20
            if t >= self.grasp_timer:
                self.state = "LIFT"
                self.target_alt = self.cruise_alt
                drone.log(f"Lifting (tactile grasp={grasped})")

        elif self.state == "LIFT":
            self.gripper_open = 0.0
            self.target_alt = self.cruise_alt
            if alt > self.cruise_alt - 0.22:
                self.state = "SEARCH_DROPZONE" if grasped else "SEARCH_OBJECT"
                if not grasped:
                    self.gripper_open = 1.0

        elif self.state == "SEARCH_DROPZONE":
            self.gripper_open = 0.0
            self.target_alt = self.cruise_alt
            dz_front = self._find_drop_zone(front_cam) if front_cam is not None else None
            dz_down = self._find_drop_zone(down_cam) if (down_cam is not None and down_cam is not front_cam) else None
            if dz_down is not None:
                self.state = "RELEASE"
                self.grasp_timer = t + 1.4
                drone.log("Over drop zone -> RELEASE")
            elif dz_front is not None:
                ex, _ey, _area = dz_front
                yaw_rate = float(np.clip(-ex * 0.85, -0.55, 0.55))
                if abs(ex) < 0.35:
                    pitch = 0.07
            else:
                yaw_rate = 0.45 * self.scan_dir
                pitch = 0.03 if front_c > 1.3 else 0.0

        elif self.state == "RELEASE":
            self.target_alt = 0.32
            if alt < 0.42 or t >= self.grasp_timer:
                self.gripper_open = 1.0
                if t >= self.grasp_timer + 0.6:
                    self.state = "SEARCH_OBJECT"
                    self.target_alt = self.cruise_alt
                    drone.log("Released payload -> SEARCH_OBJECT")

        # 360-degree LiDAR wall/equipment/peer safety layer during cruise states
        if self.state in ("DISPERSE", "SEARCH_OBJECT", "SEARCH_DROPZONE"):
            if front_c < 0.95:
                pitch = min(pitch, -0.05 if front_c < 0.72 else 0.0)
                yaw_rate = 0.65 if left_c >= right_c else -0.65
            if left_c < 0.72:
                roll = max(roll, 0.05)
            elif right_c < 0.72:
                roll = min(roll, -0.05)

        drone.set_gripper(self.gripper_open)
        cmds = drone.stabilize_motors(
            target_altitude=self.target_alt,
            target_pitch=pitch,
            target_roll=roll,
            target_yaw_rate=yaw_rate,
        )
        drone.set_motor_commands(*cmds)
