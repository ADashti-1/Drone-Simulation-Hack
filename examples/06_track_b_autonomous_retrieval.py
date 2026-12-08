"""Example 6: Track B Autonomous Object Retrieval & Drop-Off Delivery.

State machine using ONLY onboard front/downward cameras, LiDAR, ultrasonic, IMU,
and permitted gripper tactile contact sensors (zero ground truth):
TAKEOFF -> SEARCH_OBJECT -> APPROACH -> ALIGN_DOWNWARD -> DESCEND_GRASP -> LIFT ->
SEARCH_DROPZONE -> DELIVER -> RELEASE.
"""

import cv2
import numpy as np


class AutonomousDrone:
    def __init__(self):
        self.state = "TAKEOFF"
        self.target_alt = 1.15
        self.grasp_timer = 0.0
        self.gripper_open = 1.0

    def _find_object(self, rgb):
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        # Vivid non-emerald objects (red/orange/yellow/blue/magenta targets)
        vivid = cv2.inRange(hsv, np.array([0, 150, 90]), np.array([179, 255, 255]))
        emerald = cv2.inRange(hsv, np.array([62, 110, 80]), np.array([96, 255, 255]))
        mask = cv2.bitwise_and(vivid, cv2.bitwise_not(emerald))
        ys, xs = np.where(mask > 0)
        if len(xs) < 10:
            return None
        h, w = rgb.shape[:2]
        return (
            (float(np.mean(xs)) - w * 0.5) / (w * 0.5),
            (float(np.mean(ys)) - h * 0.5) / (h * 0.5),
            len(xs) / float(w * h),
        )

    def _find_drop_zone(self, rgb):
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        # Emerald / cyan-green landing pad hue band
        mask = cv2.inRange(hsv, np.array([62, 120, 85]), np.array([105, 255, 255]))
        ys, xs = np.where(mask > 0)
        if len(xs) < 25:
            return None
        h, w = rgb.shape[:2]
        return (
            (float(np.mean(xs)) - w * 0.5) / (w * 0.5),
            (float(np.mean(ys)) - h * 0.5) / (h * 0.5),
            len(xs) / float(w * h),
        )

    def step(self, drone):
        obs = drone.get_observation()
        t = obs.sim_time
        pitch, roll, yaw_rate = 0.0, 0.0, 0.0
        alt = obs.ultrasonic.distance_m if obs.ultrasonic else (obs.barometer.altitude_m if obs.barometer else 0.5)
        grasped = bool(obs.gripper and obs.gripper.object_grasped_sensor)

        front_cam = obs.camera
        down_cam = obs.camera_secondary if obs.camera_secondary is not None else obs.camera

        if self.state == "TAKEOFF":
            self.gripper_open = 1.0
            self.target_alt = 1.15
            if t > 2.2 and alt > 0.90:
                self.state = "SEARCH_OBJECT"
                drone.log("Track B: Takeoff done -> SEARCH_OBJECT")

        elif self.state == "SEARCH_OBJECT":
            self.gripper_open = 1.0
            self.target_alt = 1.15
            det = self._find_object(front_cam) if front_cam is not None else None
            if det is not None:
                ex, ey, area = det
                yaw_rate = float(np.clip(-ex * 0.9, -0.55, 0.55))
                if abs(ex) < 0.35:
                    pitch = 0.07
                if area > 0.015 or (down_cam is not None and self._find_object(down_cam) is not None):
                    self.state = "ALIGN_GRASP"
                    drone.log("Object below -> ALIGN_GRASP")
            else:
                yaw_rate = 0.42
                pitch = 0.03

        elif self.state == "ALIGN_GRASP":
            self.gripper_open = 1.0
            det = self._find_object(down_cam) if down_cam is not None else None
            if det is not None:
                ex, ey, _ = det
                roll = float(np.clip(ex * 0.08, -0.07, 0.07))
                pitch = float(np.clip(-ey * 0.08, -0.07, 0.07))
                if abs(ex) < 0.18 and abs(ey) < 0.18:
                    self.target_alt = max(0.18, self.target_alt - 0.025)
                if alt < 0.25:
                    self.state = "GRASP"
                    self.grasp_timer = t + 0.8
                    self.gripper_open = 0.0
                    drone.log("Closing gripper on object")
            else:
                self.target_alt = 1.05
                self.state = "SEARCH_OBJECT"

        elif self.state == "GRASP":
            self.gripper_open = 0.0
            self.target_alt = 0.20
            if t >= self.grasp_timer:
                self.state = "LIFT"
                self.target_alt = 1.20
                drone.log(f"Lifting (tactile grasp={grasped})")

        elif self.state == "LIFT":
            self.gripper_open = 0.0
            self.target_alt = 1.20
            if alt > 0.95:
                self.state = "SEARCH_DROPZONE" if grasped else "SEARCH_OBJECT"
                if not grasped:
                    self.gripper_open = 1.0

        elif self.state == "SEARCH_DROPZONE":
            self.gripper_open = 0.0
            self.target_alt = 1.20
            dz = self._find_drop_zone(front_cam) if front_cam is not None else None
            if dz is not None:
                ex, ey, area = dz
                yaw_rate = float(np.clip(-ex * 0.9, -0.55, 0.55))
                if abs(ex) < 0.35:
                    pitch = 0.07
                if down_cam is not None and self._find_drop_zone(down_cam) is not None:
                    self.state = "RELEASE"
                    self.grasp_timer = t + 1.4
                    drone.log("Over drop zone -> RELEASE")
            else:
                yaw_rate = 0.45

        elif self.state == "RELEASE":
            self.target_alt = 0.32
            if alt < 0.42 or t >= self.grasp_timer:
                self.gripper_open = 1.0
                if t >= self.grasp_timer + 0.6:
                    self.state = "SEARCH_OBJECT"
                    self.target_alt = 1.15
                    drone.log("Released payload -> SEARCH_OBJECT")

        drone.set_gripper(self.gripper_open)
        cmds = drone.stabilize_motors(
            target_altitude=self.target_alt,
            target_pitch=pitch,
            target_roll=roll,
            target_yaw_rate=yaw_rate,
        )
        drone.set_motor_commands(*cmds)
