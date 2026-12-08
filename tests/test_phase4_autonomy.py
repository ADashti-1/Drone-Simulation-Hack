"""Phase 4 Autonomy Sandbox Tests: valid CV/NumPy execution, hardened web escape blocks,
structured line/col diagnostics, parallel multi-drone runners, env sanitization, and timeouts.
"""

import os
import unittest

import numpy as np

from dronesim.autonomy.runner import (
    AutonomyProcessRunner,
    step_runners_parallel,
    validate_participant_code,
    validate_participant_code_detailed,
)


def _dummy_obs(sim_time: float = 0.05, img: np.ndarray | None = None):
    return {
        "sim_time": sim_time,
        "camera": img,
        "camera_secondary": None,
        "lidar": {"angles_rad": [0.0, 1.57], "ranges_m": [3.5, 4.2], "min_range_m": 0.15, "max_range_m": 12.0, "timestamp": sim_time},
        "imu": {"accel": [0.0, 0.0, 9.81], "gyro": [0.0, 0.0, 0.0], "timestamp": sim_time},
        "barometer": {"altitude_m": 0.2, "pressure_pa": 101322.0, "timestamp": sim_time},
        "ultrasonic": {"distance_m": 0.2, "mount": "bottom", "min_range_m": 0.05, "max_range_m": 4.5, "timestamp": sim_time},
        "ultrasonics": {},
        "gripper": None,
        "battery": {"voltage_v": 16.2, "current_a": 12.0, "percentage": 99.0, "depleted": False},
        "motor_rpms": [5000.0, 5000.0, 5000.0, 5000.0],
        "installed_sensors": ["cam_pi3_wide", "lidar_360_std"],
        "has_gripper": False,
    }


class TestPhase4Autonomy(unittest.TestCase):
    def test_sandbox_blocks_privileged_access(self):
        bad_scripts = [
            "import os\ndef step(drone): pass",
            "import mujoco\ndef step(drone): pass",
            "import socket\ndef step(drone): pass",
            "import dronesim\ndef step(drone): pass",
            "import operator\ndef step(drone): operator.attrgetter('__class__')(())",
            "import random\ndef step(drone): random._os.system('id')",
            "def step(drone): '{0.__class__.__mro__}'.format(())",
            "def step(drone): open('secret.txt', 'w')",
            "def step(drone): x = ().__class__.__base__.__subclasses__()",
            "def step(drone): eval('1+1')",
            "import numpy as np\ndef step(drone): np.load('/etc/passwd')",
            "import cv2\ndef step(drone): cv2.imread('/etc/passwd')",
            "from scipy import io\ndef step(drone): pass",
            "def step(drone): drone._stabilizer.roll",
            "from . import foo\ndef step(drone): pass",
        ]
        for code in bad_scripts:
            violations = validate_participant_code(code)
            diags = validate_participant_code_detailed(code)
            self.assertGreater(len(violations), 0, f"Sandbox MUST reject: {code}")
            self.assertEqual(len(violations), len(diags))
            self.assertIsInstance(diags[0]["line"], int)
            self.assertIsInstance(diags[0]["col"], int)
            self.assertIsInstance(diags[0]["message"], str)

    def test_valid_cv_and_motor_control_in_subprocess(self):
        code = """
import numpy as np
import cv2

class AutonomousDrone:
    def _helper(self, img):
        gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
        return float(np.mean(gray))

    def step(self, drone):
        obs = drone.get_observation()
        if obs.camera is not None:
            mean_val = self._helper(obs.camera)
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
            action = runner.step(_dummy_obs(0.05, fake_img))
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
            res = runner.step(_dummy_obs(0.02))
            self.assertIsNone(res)
            self.assertIn("timed out", (runner.last_error or "").lower())
            self.assertEqual(runner.status, "timeout")
            self.assertIsNone(runner._proc, "Timed-out worker process must be terminated immediately")
        finally:
            runner.stop()

    def test_parallel_runners_and_runtime_error_line_reporting(self):
        os.environ["DRONESIM_SENSITIVE_TEST_SECRET"] = "should_not_leak"
        ok_code = """
def step(drone):
    idx = drone.hardware_info.get("drone_index", 0)
    drone.set_motor_commands(0.2 + 0.1 * idx, 0.2, 0.2, 0.2)
"""
        err_code = """
def step(drone):
    x = 1
    y = 0
    z = x / y
    drone.set_motor_commands(z, 0, 0, 0)
"""
        r0 = AutonomyProcessRunner("d0", ok_code, {"drone_index": 0}, step_timeout_s=1.0)
        r1 = AutonomyProcessRunner("d1", ok_code, {"drone_index": 1}, step_timeout_s=1.0)
        r_err = AutonomyProcessRunner("d_err", err_code, {"drone_index": 2}, step_timeout_s=1.0)
        try:
            self.assertTrue(r0.start() and r1.start() and r_err.start())
            obs = _dummy_obs(0.05)
            out = step_runners_parallel([("d0", r0, obs), ("d1", r1, obs), ("d_err", r_err, obs)])
            self.assertAlmostEqual(out["d0"]["motors"][0], 0.2, places=3)
            self.assertAlmostEqual(out["d1"]["motors"][0], 0.3, places=3)
            self.assertIsNone(out["d_err"])
            self.assertEqual(r_err.status, "error")
            self.assertEqual(r_err.last_error_line, 5)
            self.assertIn("ZeroDivisionError", r_err.last_error or "")
            self.assertIsNotNone(r_err.last_traceback)
        finally:
            r0.stop()
            r1.stop()
            r_err.stop()
            os.environ.pop("DRONESIM_SENSITIVE_TEST_SECRET", None)


if __name__ == "__main__":
    unittest.main()
