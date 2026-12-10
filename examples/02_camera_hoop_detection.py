"""Example 2: Camera-Based Hoop Detection using OpenCV HSV Segmentation.

Detects high-visibility orange hoops purely from onboard RGB camera frames,
selects the strongest connected orange cluster, and steers toward its center.
"""

import cv2
import numpy as np

state = {"target_alt": 1.45}


def detect_hoop_in_image(rgb_img):
    hsv = cv2.cvtColor(rgb_img, cv2.COLOR_RGB2HSV)
    mask = cv2.inRange(hsv, np.array([4, 140, 95]), np.array([24, 255, 255]))
    kernel = np.ones((3, 3), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)

    num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(mask)
    if num_labels <= 1:
        return None

    h, w = rgb_img.shape[:2]
    areas = stats[1:, cv2.CC_STAT_AREA]
    best_idx = int(np.argmax(areas)) + 1
    if int(stats[best_idx, cv2.CC_STAT_AREA]) < 15:
        return None

    # Merge nearby ring segments belonging to the same hoop (ignore distant hoops)
    bx, by = float(centroids[best_idx][0]), float(centroids[best_idx][1])
    cluster = np.zeros_like(mask)
    for lbl in range(1, num_labels):
        if int(stats[lbl, cv2.CC_STAT_AREA]) < 8:
            continue
        cx_l, cy_l = float(centroids[lbl][0]), float(centroids[lbl][1])
        if abs(cx_l - bx) < w * 0.40 and abs(cy_l - by) < h * 0.45:
            cluster[labels == lbl] = 255

    ys, xs = np.where(cluster > 0)
    if len(xs) < 20:
        return None
    cx = 0.5 * (int(np.min(xs)) + int(np.max(xs)))
    cy = 0.5 * (int(np.min(ys)) + int(np.max(ys)))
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
            yaw_rate = float(np.clip(-err_x * 1.0, -0.70, 0.70))
            state["target_alt"] = float(np.clip(state["target_alt"] - err_y * 0.035, 0.90, 3.05))
            if abs(err_x) < 0.35:
                pitch = 0.09 if area_frac < 0.08 else 0.13
            drone.log(f"Hoop locked: ex={err_x:+.2f} ey={err_y:+.2f} area={area_frac:.3f}")

    cmds = drone.stabilize_motors(
        target_altitude=state["target_alt"],
        target_pitch=pitch,
        target_yaw_rate=yaw_rate,
    )
    drone.set_motor_commands(*cmds)
