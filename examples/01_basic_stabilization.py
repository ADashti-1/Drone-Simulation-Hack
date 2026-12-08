"""Example 1: Basic Autonomous Takeoff, Hover Stabilization, and Landing.

Uses ONLY onboard IMU + Barometer/Ultrasonic observations (zero ground truth).
"""


def step(drone):
    obs = drone.get_observation()
    t = obs.sim_time

    if t < 5.0:
        cmds = drone.stabilize_motors(target_altitude=1.45)
        drone.set_motor_commands(*cmds)
    elif t < 8.5:
        cmds = drone.stabilize_motors(target_altitude=1.45, target_pitch=0.07)
        drone.set_motor_commands(*cmds)
    elif t < 12.0:
        cmds = drone.stabilize_motors(target_altitude=1.45, target_yaw_rate=0.45)
        drone.set_motor_commands(*cmds)
    else:
        if obs.ultrasonic is not None and obs.ultrasonic.mount == "bottom":
            alt = obs.ultrasonic.distance_m
        elif obs.barometer is not None:
            alt = obs.barometer.altitude_m
        else:
            alt = 1.0

        if alt < 0.18:
            drone.set_motor_commands(0.0, 0.0, 0.0, 0.0)
        else:
            cmds = drone.stabilize_motors(target_altitude=0.05)
            drone.set_motor_commands(*cmds)
