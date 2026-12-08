"""Phase 4 Autonomy Sandbox Tests: valid CV/NumPy execution, anti-cheat security blocks, timeouts."""

import unittest

import numpy as np

from dronesim.autonomy.runner import AutonomyProcessRunner, validate_participant_code


class TestPhase4Autonomy(unittest.TestCase):
    def test_sandbox_blocks_privileged_access(self):
        bad_scripts = [
            "import os\ndef step(drone): pass",
            "import mujoco\ndef step(drone): pass",
            "import socket\ndef step(drone): pass",
            "import dronesim\ndef step(drone): pass",
            "def step(drone): open('secret.txt', 'w')",
            "def step(drone): x = ().__class__.__base__.__subclasses__()",
            "def step(drone): eval('1+1')",
        ]
        for code in bad_scripts:
            violations = validate_participant_code(code)
            self.assertGreater(len(violations), 0, f"Sandbox MUST reject: {code}")

    def test_valid_cv_and_motor_control_in_subprocess(self):
        code = """
import numpy as np
import cv2

def step(drone):
    obs = drone.get_observation()
    if obs.camera is not None:
        gray = cv2.cvtColor(obs.camera, cv2.COLOR_RGB2GRAY)
        mean_val = float(np.mean(gray))
        drone.log(f"cam_mean={mean_val:.1f}")
    cmds = drone.stabilize_motors(target_altitude=1.5)
    drone.set_motor_commands(*cmds)
    drone.set_gripper(0.25)
"""
        runner = AutonomyProcessRunner(
            drone_id="d1",
            code=code,
            hardware_info={"hover_throttle_fraction": 0.54},
            step_timeout_s=1.0,
        )
        try:
            self.assertTrue(runner.start(), f"Runner failed to start: {runner.last_error}")
            fake_img = np.full((60, 80, 3), 120, dtype=np.uint8)
            obs_dict = {
                "sim_time": 0.05,
                "camera": fake_img,
                "camera_secondary": None,
                "lidar": {"angles_rad": [0.0, 1.57], "ranges_m": [3.5, 4.2], "min_range_m": 0.15, "max_range_m": 12.0, "timestamp": 0.05},
                "imu": {"accel": [0.0, 0.0, 9.81], "gyro": [0.0, 0.0, 0.0], "timestamp": 0.05},
                "barometer": {"altitude_m": 0.2, "pressure_pa": 101322.0, "timestamp": 0.05},
                "ultrasonic": {"distance_m": 0.2, "mount": "bottom", "min_range_m": 0.05, "max_range_m": 4.5, "timestamp": 0.05},
                "ultrasonics": {},
                "gripper": None,
                "battery": {"voltage_v": 16.2, "current_a": 12.0, "percentage": 99.0, "depleted": False},
                "motor_rpms": [5000.0, 5000.0, 5000.0, 5000.0],
                "installed_sensors": ["cam_pi3_wide", "lidar_360_std"],
                "has_gripper": False,
            }
            action = runner.step(obs_dict)
            self.assertIsNotNone(action, f"Step failed: {runner.last_error}")
            self.assertEqual(len(action["motors"]), 4)
            self.assertTrue(all(0.0 <= m <= 1.0 for m in action["motors"]))
            self.assertAlmostEqual(action["gripper_open"], 0.25, places=3)
            self.assertTrue(any("cam_mean=120.0" in lg for lg in runner.logs))
        finally:
            runner.stop()

    def test_timeout_protection_on_infinite_loop(self):
        code = """
def step(drone):
    while True:
        pass
"""
        runner = AutonomyProcessRunner(
            drone_id="d_hang",
            code=code,
            hardware_info={"hover_throttle_fraction": 0.55},
            step_timeout_s=0.25,
        )
        try:
            self.assertTrue(runner.start())
            obs_dict = {
                "sim_time": 0.02,
                "camera": None,
                "camera_secondary": None,
                "lidar": None,
                "imu": {"accel": [0.0, 0.0, 9.81], "gyro": [0.0, 0.0, 0.0], "timestamp": 0.02},
                "barometer": None,
                "ultrasonic": None,
                "ultrasonics": {},
                "gripper": None,
                "battery": {"voltage_v": 15.0, "current_a": 1.0, "percentage": 100.0, "depleted": False},
                "motor_rpms": [0, 0, 0, 0],
                "installed_sensors": [],
                "has_gripper": False,
            }
            res = runner.step(obs_dict)
            self.assertIsNone(res)
            self.assertIn("timed out", (runner.last_error or "").lower())
        finally:
            runner.stop()


if __name__ == "__main__":
    unittest.main()
