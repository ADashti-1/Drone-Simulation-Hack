"""Example 1: Basic Autonomous Takeoff, Hover Stabilization, and Landing.

Uses ONLY onboard IMU + Barometer/Ultrasonic observations (zero ground truth).
"""

def step(drone):
    obs = drone.get_observation()
    t = obs.sim_time

    if t < 5.0:
        # Take off and hover smoothly at 1.45 meters
        target_alt = 1.45
        cmds = drone.stabilize_motors(target_altitude=target_alt)
        drone.set_motor_commands(*cmds)
    elif t < 8.5:
        # Gentle forward pitch cruise
        cmds = drone.stabilize_motors(target_altitude=1.45, target_pitch=0.07)
        drone.set_motor_commands(*cmds)
    elif t < 12.0:
        # Slow yaw sweep to scan the laboratory
        cmds = drone.stabilize_motors(target_altitude=1.45, target_yaw_rate=0.45)
        drone.set_motor_commands(*cmds)
    else:
        # Controlled descent & landing
        alt = obs.ultrasonic.distance_m if obs.ultrasonic else 1.0
        if alt < 0.16:
            drone.set_motor_commands(0.0, 0.0, 0.0, 0.0)
        else:
            cmds = drone.stabilize_motors(target_altitude=0.05)
            drone.set_motor_commands(*cmds)
