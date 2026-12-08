"""Phase 5 Track A & Track B Tests: autonomous hoop navigation via vision/LiDAR,
physical 2-finger MuJoCo gripping (no teleport), transport, release, and independent scoring.
"""

import os
import unittest

import mujoco
import numpy as np

from dronesim.competition.settings import CompetitionSettings
from dronesim.engine.session import SimulationSession
from dronesim.hardware.config import create_default_track_a_drone, create_default_track_b_drone
from dronesim.physics.flight_controller import CascadedFlightController

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


class TestPhase5Tracks(unittest.TestCase):
    def test_track_a_autonomous_hoop_navigation_and_anti_cheat(self):
        with open(os.path.join(ROOT_DIR, "examples", "04_track_a_autonomous_hoops.py"), "r", encoding="utf-8") as f:
            code = f.read()

        d1 = create_default_track_a_drone("d1", "Vortex-5")
        settings = CompetitionSettings(track="track_a", duration_s=25.0, num_hoops=4, seed=42)
        sess = SimulationSession(
            session_id="test_track_a",
            team_id="team_a",
            drone_configs=[d1],
            drone_scripts={"d1": code},
            settings=settings,
            enable_camera_render=True,
        )
        try:
            # Verify anti-cheat: participant telemetry must NOT leak hoop ground truth
            part_tel = sess.get_telemetry(include_privileged_host_info=False)
            self.assertNotIn("host_ground_truth", part_tel)
            host_tel = sess.get_telemetry(include_privileged_host_info=True)
            self.assertIn("host_ground_truth", host_tel)
            self.assertEqual(len(host_tel["host_ground_truth"]["hoops"]), 4)

            ok, msg = sess.start(run_autonomy=True)
            self.assertTrue(ok, msg)

            # Run 12 seconds of simulated flight (3000 steps of 4ms)
            for _ in range(300):
                sess.step_physics(num_substeps=10)
                if sess.scorer.state.hoops_completed >= 1:
                    break

            # Verify drone actually flew autonomously & camera rendered
            fpv_b64 = sess.render_view_jpeg_b64("drone_fpv", 320, 200)
            self.assertIsNotNone(fpv_b64)
            self.assertGreater(len(fpv_b64), 1000)

            # Verify replay frames recorded and seek works
            self.assertGreater(len(sess.replay_frames), 10)
            self.assertGreater(
                sess.scorer.state.hoops_completed,
                0,
                f"Autonomous Track A script should pass at least 1 hoop via vision! Score events: {sess.scorer.state.events}",
            )
            self.assertGreater(sess.scorer.state.total_score, 100.0)
        finally:
            sess.close()

    def test_track_b_physical_grasp_lift_transport_and_delivery(self):
        """Test genuine MuJoCo contact-physics grasping (zero teleport), lifting, transport, and release."""
        d1 = create_default_track_b_drone("d1", "Strider-7 Gripper")
        settings = CompetitionSettings(track="track_b", duration_s=35.0, num_objects=3, num_drop_zones=1, seed=55)
        sess = SimulationSession(
            session_id="test_track_b",
            team_id="team_b",
            drone_configs=[d1],
            drone_scripts={},
            settings=settings,
            enable_camera_render=False,
        )
        try:
            ok, msg = sess.start(run_autonomy=False)
            self.assertTrue(ok, msg)

            world = sess.world
            handle = world.drones["d1"]
            obj = world.objects[0]
            obj_bid = world.object_body_ids[obj.obj_id]
            dz = world.drop_zones[0]

            # Place drone directly over obj_0 at grasp height with gripper open (testing physical grasp & lift)
            # Object stays untouched on floor; drone sits with open jaws straddling object
            ox, oy, oz = world.data.xpos[obj_bid].copy()
            qadr = handle.freejoint_qpos_adr
            grip_center_id = mujoco.mj_name2id(world.model, mujoco.mjtObj.mjOBJ_SITE, f"{handle.prefix}gripper_center")
            mujoco.mj_forward(world.model, world.data)
            grip_offset_z = float(world.data.xpos[handle.body_id][2] - world.data.site_xpos[grip_center_id][2])

            world.data.qpos[qadr + 0] = ox
            world.data.qpos[qadr + 1] = oy
            world.data.qpos[qadr + 2] = oz + grip_offset_z + 0.005
            world.data.qpos[qadr + 3 : qadr + 7] = [1.0, 0.0, 0.0, 0.0]
            world.data.qvel[:] = 0.0
            mujoco.mj_forward(world.model, world.data)

            ctrl = CascadedFlightController(hover_throttle=0.45)
            dt = world.model.opt.timestep

            # Phase A: Close physical 2-finger servo gripper around the object (0.6s) while holding lightly
            for step in range(int(0.6 / dt)):
                accel = world.data.sensordata[handle.accel_adr : handle.accel_adr + 3]
                gyro = world.data.sensordata[handle.gyro_adr : handle.gyro_adr + 3]
                alt = float(world.data.xpos[handle.body_id][2])
                cmds = ctrl.compute_motors(accel, gyro, alt, target_altitude=oz + grip_offset_z + 0.005, dt=dt)
                sess.set_manual_commands("d1", cmds, gripper_open=0.0)
                sess.step_physics(num_substeps=1)

            # Phase B: Lift vertically via real motor thrust to z=1.1m (2.2s)
            for step in range(int(2.2 / dt)):
                accel = world.data.sensordata[handle.accel_adr : handle.accel_adr + 3]
                gyro = world.data.sensordata[handle.gyro_adr : handle.gyro_adr + 3]
                alt = float(world.data.xpos[handle.body_id][2])
                cmds = ctrl.compute_motors(accel, gyro, alt, target_altitude=1.10, dt=dt)
                sess.set_manual_commands("d1", cmds, gripper_open=0.0)
                sess.step_physics(num_substeps=1)

            obj_z_lifted = float(world.data.xpos[obj_bid][2])
            self.assertGreater(
                obj_z_lifted,
                0.40,
                f"Gripper failed to physically lift object via friction! obj_z={obj_z_lifted:.3f}",
            )
            self.assertGreaterEqual(sess.scorer.state.objects_picked_up, 1, "Scorer must confirm physical pickup")

            # Phase C: Fly horizontally toward drop-off zone using tilted thrust until within 0.35m of drop zone center
            for step in range(int(6.5 / dt)):
                pos = world.data.xpos[handle.body_id]
                vel = world.data.qvel[handle.freejoint_qvel_adr : handle.freejoint_qvel_adr + 3]
                dx = dz.center[0] - float(pos[0])
                dy = dz.center[1] - float(pos[1])
                dist = (dx * dx + dy * dy) ** 0.5
                if dist < 0.25 and (vel[0] ** 2 + vel[1] ** 2) ** 0.5 < 0.35:
                    break
                # Simple PD pitch/roll tilt toward drop zone
                t_pitch = float(np.clip(0.14 * dx - 0.16 * vel[0], -0.18, 0.18))
                t_roll = float(np.clip(-0.14 * dy + 0.16 * vel[1], -0.18, 0.18))
                accel = world.data.sensordata[handle.accel_adr : handle.accel_adr + 3]
                gyro = world.data.sensordata[handle.gyro_adr : handle.gyro_adr + 3]
                cmds = ctrl.compute_motors(accel, gyro, float(pos[2]), target_altitude=1.05, target_pitch=t_pitch, target_roll=t_roll, dt=dt)
                sess.set_manual_commands("d1", cmds, gripper_open=0.0)
                sess.step_physics(num_substeps=1)

            # Phase D: Descend & open gripper to release object onto drop-off pad (2.0s)
            for step in range(int(2.0 / dt)):
                pos = world.data.xpos[handle.body_id]
                vel = world.data.qvel[handle.freejoint_qvel_adr : handle.freejoint_qvel_adr + 3]
                dx = dz.center[0] - float(pos[0])
                dy = dz.center[1] - float(pos[1])
                t_pitch = float(np.clip(0.12 * dx - 0.18 * vel[0], -0.12, 0.12))
                t_roll = float(np.clip(-0.12 * dy + 0.18 * vel[1], -0.12, 0.12))
                accel = world.data.sensordata[handle.accel_adr : handle.accel_adr + 3]
                gyro = world.data.sensordata[handle.gyro_adr : handle.gyro_adr + 3]
                release = 1.0 if step > int(0.8 / dt) else 0.0
                cmds = ctrl.compute_motors(accel, gyro, float(pos[2]), target_altitude=0.45, target_pitch=t_pitch, target_roll=t_roll, dt=dt)
                sess.set_manual_commands("d1", cmds, gripper_open=release)
                sess.step_physics(num_substeps=1)

            self.assertGreaterEqual(
                sess.scorer.state.objects_delivered,
                1,
                f"Object should be delivered to drop zone! obj_pos={world.data.xpos[obj_bid]}, dz={dz.center}, events={sess.scorer.state.events}",
            )
            self.assertGreater(sess.scorer.state.total_score, 250.0)
        finally:
            sess.close()


if __name__ == "__main__":
    unittest.main()
