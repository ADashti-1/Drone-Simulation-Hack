"""Example 3: 360-Degree Planar LiDAR Obstacle Avoidance.

Processes raw 360-degree planar LiDAR ranges (no object IDs) to compute
clear flight sectors and steer safely around laboratory benches, shelves, and walls.
"""

import numpy as np


def step(drone):
    obs = drone.get_observation()
    pitch = 0.06
    roll = 0.0
    yaw_rate = 0.0

    if obs.lidar is not None:
        angles = obs.lidar.angles
        ranges = obs.lidar.ranges

        # Front cone [-30 deg, +30 deg]
        front_mask = (angles < 0.52) | (angles > 2.0 * np.pi - 0.52)
        left_mask = (angles >= 0.52) & (angles < 1.80)
        right_mask = (angles > 2.0 * np.pi - 1.80) & (angles <= 2.0 * np.pi - 0.52)

        front_min = float(np.min(ranges[front_mask])) if np.any(front_mask) else 10.0
        left_mean = float(np.mean(ranges[left_mask])) if np.any(left_mask) else 10.0
        right_mean = float(np.mean(ranges[right_mask])) if np.any(right_mask) else 10.0

        if front_min < 1.25:
            # Brake and yaw toward the more open side
            pitch = -0.05 if front_min < 0.80 else 0.0
            yaw_rate = 0.65 if left_mean >= right_mean else -0.65
            drone.log(f"Obstacle ahead ({front_min:.2f}m) -> turning {'L' if yaw_rate > 0 else 'R'}")
        elif left_mean < 0.85:
            roll = 0.06  # nudge right
        elif right_mean < 0.85:
            roll = -0.06  # nudge left

    cmds = drone.stabilize_motors(
        target_altitude=1.50,
        target_pitch=pitch,
        target_roll=roll,
        target_yaw_rate=yaw_rate,
    )
    drone.set_motor_commands(*cmds)
