"""Example 5: Track B Object Detection & Physical Gripper Control Demo.

Uses onboard RGB camera to locate colorful target objects and commands the
two-finger servo gripper while monitoring permitted tactile contact sensors.
"""

import cv2
import numpy as np


def detect_vivid_object(rgb_img):
    hsv = cv2.cvtColor(rgb_img, cv2.COLOR_RGB2HSV)
    # High-saturation retrieval object mask (excludes gray lab walls/floor)
    sat_mask = cv2.inRange(hsv, np.array([0, 145, 95]), np.array([179, 255, 255]))
    # Exclude green drop zones (hue ~50..90)
    green_mask = cv2.inRange(hsv, np.array([50, 100, 80]), np.array([92, 255, 255]))
    mask = cv2.bitwise_and(sat_mask, cv2.bitwise_not(green_mask))
    ys, xs = np.where(mask > 0)
    if len(xs) < 12:
        return None
    h, w = rgb_img.shape[:2]
    err_x = (float(np.mean(xs)) - w * 0.5) / (w * 0.5)
    err_y = (float(np.mean(ys)) - h * 0.5) / (h * 0.5)
    return err_x, err_y, len(xs)


def step(drone):
    obs = drone.get_observation()
    t = obs.sim_time

    # Open gripper during search, close when tactile pads detect contact or during test cycle
    if obs.gripper is not None:
        if obs.gripper.object_grasped_sensor:
            drone.set_gripper(0.0)
            drone.log(f"Grasp confirmed! force={obs.gripper.grip_force_n:.1f}N width={obs.gripper.opening_width_m:.3f}m")
        else:
            drone.set_gripper(1.0)

    yaw_rate = 0.30
    pitch = 0.0
    if obs.camera is not None:
        det = detect_vivid_object(obs.camera)
        if det is not None:
            ex, ey, px = det
            yaw_rate = float(np.clip(-ex * 0.8, -0.5, 0.5))
            pitch = 0.05 if abs(ex) < 0.3 else 0.0
            drone.log(f"Object seen ({px}px) ex={ex:+.2f}")

    cmds = drone.stabilize_motors(target_altitude=1.0, target_pitch=pitch, target_yaw_rate=yaw_rate)
    drone.set_motor_commands(*cmds)
