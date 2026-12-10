"""Phase 3 Sensor Tests: camera geometry, aspect preservation, site hiding,
360 LiDAR, ultrasonic self-hit exclusion, IMU, barometer, and zero leakage.
"""

import unittest

import cv2
import mujoco
import numpy as np

from dronesim.environment.lab_generator import LabConfig
from dronesim.environment.track_a_hoops import HoopConfig
from dronesim.environment.world_assembler import assemble_world
from dronesim.hardware.config import (
    SensorInstall,
    create_default_track_a_drone,
    create_default_track_b_drone,
    create_micro_3inch_drone,
)
from dronesim.sensors.sensor_suite import DroneSensorSuite


class TestPhase3Sensors(unittest.TestCase):
    def test_all_sensors_and_motion_sensitivity(self):
        cfg = create_default_track_a_drone("d1")
        world = assemble_world([cfg], track="track_a", lab_config=LabConfig(seed=42), hoop_config=HoopConfig(seed=101))
        handle = world.drones["d1"]
        suite = DroneSensorSuite(world, handle, seed=55, enable_camera_render=True)
        try:
            t = 0.0
            dt = 0.01
            for _ in range(18):
                mujoco.mj_forward(world.model, world.data)
                suite.update(t, dt)
                t += dt

            obs1 = suite.get_observation(t, {"terminal_v": 15.8, "current_a": 10.0, "soc": 0.99}, np.zeros(4))
            cam1 = obs1["camera"]
            self.assertIsNotNone(cam1)
            self.assertEqual(cam1.shape, (120, 160, 3))
            self.assertGreater(float(cam1.std()), 8.0)

            lidar = obs1["lidar"]
            self.assertIsNotNone(lidar)
            self.assertEqual(len(lidar["ranges_m"]), 180)
            self.assertNotIn("geom_ids", lidar)
            self.assertNotIn("object_ids", lidar)
            self.assertLess(min(lidar["ranges_m"]), 12.0)

            ultra = obs1["ultrasonic"]
            self.assertIsNotNone(ultra)
            self.assertLess(ultra["distance_m"], 0.6)

            imu = obs1["imu"]
            self.assertIsNotNone(imu)
            self.assertEqual(len(imu["accel"]), 3)
            self.assertEqual(len(imu["gyro"]), 3)
            baro = obs1["barometer"]
            self.assertIsNotNone(baro)
            true_z = float(world.data.xpos[handle.body_id][2])
            self.assertNotAlmostEqual(baro["altitude_m"], true_z, places=6)

            qadr = handle.freejoint_qpos_adr
            world.data.qpos[qadr + 0] += 1.5
            world.data.qpos[qadr + 2] += 1.2
            world.data.qpos[qadr + 3] = 0.92388
            world.data.qpos[qadr + 6] = 0.38268
            mujoco.mj_forward(world.model, world.data)
            for _ in range(12):
                suite.update(t, dt)
                t += dt
            obs2 = suite.get_observation(t, {"terminal_v": 15.8, "current_a": 10.0, "soc": 0.98}, np.zeros(4))
            cam2 = obs2["camera"]
            diff = float(np.mean(np.abs(cam2.astype(np.float32) - cam1.astype(np.float32))))
            self.assertGreater(diff, 6.0, f"Camera frame should change when drone moves: diff={diff}")
            self.assertGreater(obs2["ultrasonic"]["distance_m"], ultra["distance_m"] + 0.5)
        finally:
            suite.close()

    def test_only_installed_sensors_available(self):
        cfg = create_micro_3inch_drone("d_micro")
        world = assemble_world([cfg], track="track_a", lab_config=LabConfig(seed=42))
        suite = DroneSensorSuite(world, world.drones["d_micro"], seed=11, enable_camera_render=False)
        try:
            for i in range(15):
                suite.update(i * 0.01, 0.01)
            obs = suite.get_observation(0.15, {"terminal_v": 8.0, "current_a": 5.0, "soc": 1.0}, np.zeros(4))
            self.assertIsNone(obs["lidar"])
            self.assertIsNone(obs["gripper"])
            self.assertIsNotNone(obs["imu"])
            self.assertIsNotNone(obs["barometer"])
        finally:
            suite.close()

    def test_multi_drone_cameras_hide_debug_sites_and_avoid_false_orange(self):
        """A peer drone placed directly in front of camera must not emit orange hoop/vivid artifacts."""
        d1 = create_default_track_a_drone("d1")
        d2 = create_default_track_b_drone("d2")
        world = assemble_world(
            [d1, d2],
            track="track_a",
            lab_config=LabConfig(clutter_density=0.0, seed=42),
            hoop_config=HoopConfig(num_hoops=0),
        )
        h1, h2 = world.drones["d1"], world.drones["d2"]
        # Place d2 1.2m directly ahead of d1 at eye level
        world.data.qpos[h1.freejoint_qpos_adr : h1.freejoint_qpos_adr + 3] = [-3.0, 0.0, 1.4]
        world.data.qpos[h2.freejoint_qpos_adr : h2.freejoint_qpos_adr + 3] = [-1.8, 0.0, 1.4]
        mujoco.mj_forward(world.model, world.data)

        suite1 = DroneSensorSuite(world, h1, seed=1, enable_camera_render=True)
        suite2 = DroneSensorSuite(world, h2, seed=2, enable_camera_render=True)
        shared_r = mujoco.Renderer(world.model, height=180, width=240)
        try:
            for i in range(12):
                suite1.update(i * 0.01, 0.01, shared_renderer=shared_r)
                suite2.update(i * 0.01, 0.01, shared_renderer=shared_r)
            cam1 = suite1.get_observation(0.12, {}, np.zeros(4))["camera"]
            cam2 = suite2.get_observation(0.12, {}, np.zeros(4))["camera"]
            self.assertIsNotNone(cam1)
            self.assertIsNotNone(cam2)
            self.assertEqual(cam1.shape, (120, 160, 3))
            self.assertGreater(float(np.mean(np.abs(cam1.astype(np.float32) - cam2.astype(np.float32)))), 3.0)

            hsv = cv2.cvtColor(cam1, cv2.COLOR_RGB2HSV)
            orange_mask = cv2.inRange(hsv, np.array([4, 140, 95]), np.array([24, 255, 255]))
            self.assertLess(int(np.count_nonzero(orange_mask)), 10, "Peer drone must not trigger orange hoop pixels")
        finally:
            suite1.close()
            suite2.close()
            shared_r.close()

    def test_ultrasonic_excludes_own_gripper_child_bodies(self):
        """Downward ultrasonic mounted near center must trace past closed gripper fingers to the floor."""
        cfg = create_default_track_b_drone("d_grip")
        # Mount bottom ultrasonic directly above closed gripper jaws
        cfg.sensors = [s for s in cfg.sensors if s.sensor_id != "ultrasonic_down"]
        cfg.sensors.append(SensorInstall("ultrasonic_down", "bottom", (0.010, 0.0, -0.025)))
        world = assemble_world([cfg], track="track_a", lab_config=LabConfig(clutter_density=0.0), hoop_config=HoopConfig(num_hoops=0))
        h = world.drones["d_grip"]
        world.data.qpos[h.freejoint_qpos_adr : h.freejoint_qpos_adr + 3] = [-3.0, 0.0, 1.35]
        # Close gripper fingers underneath the body
        world.data.qpos[h.gripper_left_joint_qpos_adr] = 0.008
        world.data.qpos[h.gripper_right_joint_qpos_adr] = 0.008
        mujoco.mj_forward(world.model, world.data)

        suite = DroneSensorSuite(world, h, seed=7, enable_camera_render=False)
        try:
            for i in range(10):
                suite.update(i * 0.01, 0.01)
            obs = suite.get_observation(0.10, {}, np.zeros(4))
            self.assertIsNotNone(obs["ultrasonic"])
            self.assertGreater(
                obs["ultrasonic"]["distance_m"],
                1.05,
                f"Ultrasonic self-hit gripper finger! dist={obs['ultrasonic']['distance_m']}",
            )
        finally:
            suite.close()


if __name__ == "__main__":
    unittest.main()
