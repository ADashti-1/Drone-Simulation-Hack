"""Phase 3 Sensor Tests: camera geometry & motion response, 360 LiDAR, ultrasonic, IMU, barometer, zero leakage."""

import unittest

import mujoco
import numpy as np

from dronesim.environment.lab_generator import LabConfig
from dronesim.environment.track_a_hoops import HoopConfig
from dronesim.environment.world_assembler import assemble_world
from dronesim.hardware.config import create_default_track_a_drone, create_micro_3inch_drone
from dronesim.sensors.sensor_suite import DroneSensorSuite


class TestPhase3Sensors(unittest.TestCase):
    def test_all_sensors_and_motion_sensitivity(self):
        cfg = create_default_track_a_drone("d1")
        world = assemble_world([cfg], track="track_a", lab_config=LabConfig(seed=42), hoop_config=HoopConfig(seed=101))
        handle = world.drones["d1"]
        suite = DroneSensorSuite(world, handle, seed=55, enable_camera_render=True)
        try:
            # Step 0.15s so latency queues deliver frames
            t = 0.0
            dt = 0.01
            for _ in range(18):
                mujoco.mj_forward(world.model, world.data)
                suite.update(t, dt)
                t += dt

            obs1 = suite.get_observation(t, {"terminal_v": 15.8, "current_a": 10.0, "soc": 0.99}, np.zeros(4))
            # Check camera rendered real geometry
            cam1 = obs1["camera"]
            self.assertIsNotNone(cam1)
            self.assertEqual(cam1.shape, (120, 160, 3))
            self.assertGreater(float(cam1.std()), 8.0)

            # Check LiDAR 360 rays & zero object/geom identity leakage
            lidar = obs1["lidar"]
            self.assertIsNotNone(lidar)
            self.assertEqual(len(lidar["ranges_m"]), 180)
            self.assertNotIn("geom_ids", lidar)
            self.assertNotIn("object_ids", lidar)
            self.assertLess(min(lidar["ranges_m"]), 12.0)

            # Check ultrasonic downward distance near ground (~0.14m - 0.25m)
            ultra = obs1["ultrasonic"]
            self.assertIsNotNone(ultra)
            self.assertLess(ultra["distance_m"], 0.6)

            # Check IMU & Barometer noise (not exact ground truth)
            imu = obs1["imu"]
            self.assertIsNotNone(imu)
            self.assertEqual(len(imu["accel"]), 3)
            self.assertEqual(len(imu["gyro"]), 3)
            baro = obs1["barometer"]
            self.assertIsNotNone(baro)
            true_z = float(world.data.xpos[handle.body_id][2])
            self.assertNotAlmostEqual(baro["altitude_m"], true_z, places=6, msg="Barometer must include noise/drift, not exact ground truth")

            # Move drone forward & yaw 45 deg, verify camera image changes substantially
            qadr = handle.freejoint_qpos_adr
            world.data.qpos[qadr + 0] += 1.5
            world.data.qpos[qadr + 2] += 1.2
            world.data.qpos[qadr + 3] = 0.92388  # cos(45/2)
            world.data.qpos[qadr + 6] = 0.38268  # sin(45/2)
            mujoco.mj_forward(world.model, world.data)
            for _ in range(12):
                suite.update(t, dt)
                t += dt
            obs2 = suite.get_observation(t, {"terminal_v": 15.8, "current_a": 10.0, "soc": 0.98}, np.zeros(4))
            cam2 = obs2["camera"]
            diff = float(np.mean(np.abs(cam2.astype(np.float32) - cam1.astype(np.float32))))
            self.assertGreater(diff, 6.0, f"Camera frame should change when drone moves: diff={diff}")
            # Ultrasonic height should also increase
            self.assertGreater(obs2["ultrasonic"]["distance_m"], ultra["distance_m"] + 0.5)
        finally:
            suite.close()

    def test_only_installed_sensors_available(self):
        # Micro 3-inch drone has NO LiDAR and NO gripper
        cfg = create_micro_3inch_drone("d_micro")
        world = assemble_world([cfg], track="track_a", lab_config=LabConfig(seed=42))
        suite = DroneSensorSuite(world, world.drones["d_micro"], seed=11, enable_camera_render=False)
        try:
            for i in range(15):
                suite.update(i * 0.01, 0.01)
            obs = suite.get_observation(0.15, {"terminal_v": 8.0, "current_a": 5.0, "soc": 1.0}, np.zeros(4))
            self.assertIsNone(obs["lidar"], "Drone without LiDAR must receive None for lidar")
            self.assertIsNone(obs["gripper"], "Drone without gripper must receive None for gripper")
            self.assertIsNotNone(obs["imu"])
            self.assertIsNotNone(obs["barometer"])
        finally:
            suite.close()


if __name__ == "__main__":
    unittest.main()
