"""Example 2: Camera-Based Hoop Detection using OpenCV HSV Segmentation.

Detects high-visibility orange hoops purely from onboard RGB camera frames,
computes the hoop's pixel centroid and apparent radius, and steers toward center.
"""

import cv2
import numpy as np

state = {"target_alt": 1.45}


def detect_hoop_in_image(rgb_img):
    hsv = cv2.cvtColor(rgb_img, cv2.COLOR_RGB2HSV)
    # Orange safety hoop hue band
    mask = cv2.inRange(hsv, np.array([4, 120, 90]), np.array([26, 255, 255]))
    kernel = np.ones((3, 3), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    ys, xs = np.where(mask > 0)
    if len(xs) < 25:
        return None
    h, w = rgb_img.shape[:2]
    cx = float(np.mean(xs))
    cy = float(np.mean(ys))
    # Normalized offset in [-1, 1]
    err_x = (cx - w * 0.5) / (w * 0.5)
    err_y = (cy - h * 0.5) / (h * 0.5)
    area_frac = len(xs) / float(w * h)
    return err_x, err_y, area_frac


def step(drone):
    obs = drone.get_observation()
    yaw_rate = 0.35
    pitch = 0.0

    if obs.camera is not None:
        det = detect_hoop_in_image(obs.camera)
        if det is not None:
            err_x, err_y, area_frac = det
            # Visual servoing: center hoop horizontally (yaw) and vertically (altitude)
            yaw_rate = float(np.clip(-err_x * 1.1, -0.75, 0.75))
            state["target_alt"] = float(np.clip(state["target_alt"] - err_y * 0.035, 0.85, 3.1))
            if abs(err_x) < 0.35:
                pitch = 0.09 if area_frac < 0.08 else 0.13
            drone.log(f"Hoop locked: ex={err_x:+.2f} ey={err_y:+.2f} area={area_frac:.3f}")

    cmds = drone.stabilize_motors(
        target_altitude=state["target_alt"],
        target_pitch=pitch,
        target_yaw_rate=yaw_rate,
    )
    drone.set_motor_commands(*cmds)
