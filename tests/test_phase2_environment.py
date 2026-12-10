"""Phase 2 Environment Tests: realistic lab, Track A randomized hoops, Track B objects,
multi-drone frame-aware spawn spacing, duplicate-ID guard, and duplicate-LiDAR XML safety.
"""

import math
import unittest

import mujoco

from dronesim.environment.lab_generator import LabConfig
from dronesim.environment.track_a_hoops import HoopConfig
from dronesim.environment.track_b_objects import RetrievalObjectConfig
from dronesim.environment.world_assembler import assemble_world
from dronesim.hardware.catalog import FRAMES, PROPELLERS
from dronesim.hardware.config import (
    DroneConfig,
    SensorInstall,
    build_standard_wiring,
    create_default_track_a_drone,
    create_default_track_b_drone,
    create_micro_3inch_drone,
)


class TestPhase2Environment(unittest.TestCase):
    def test_track_a_lab_and_nonlinear_hoops(self):
        d1 = create_default_track_a_drone("d1", "Drone A")
        w1 = assemble_world(
            [d1],
            track="track_a",
            lab_config=LabConfig(seed=42),
            hoop_config=HoopConfig(num_hoops=6, seed=101),
        )
        w2 = assemble_world(
            [d1],
            track="track_a",
            lab_config=LabConfig(seed=42),
            hoop_config=HoopConfig(num_hoops=6, seed=999),
        )
        self.assertEqual(len(w1.hoops), 6)
        self.assertNotEqual(w1.hoops[1].center, w2.hoops[1].center)

        ys = [h.center[1] for h in w1.hoops]
        zs = [h.center[2] for h in w1.hoops]
        self.assertGreater(max(ys) - min(ys), 1.0, "Hoops should not form a straight line in Y")
        self.assertGreater(max(zs) - min(zs), 0.35, "Hoops should vary in height")

        self.assertGreater(len(w1.lab.obstacles), 12)
        for _ in range(50):
            mujoco.mj_step(w1.model, w1.data)

        renderer = mujoco.Renderer(w1.model, height=180, width=240)
        renderer.update_scene(w1.data, camera="cam_spectator")
        img = renderer.render()
        self.assertEqual(img.shape, (180, 240, 3))
        self.assertGreater(float(img.std()), 10.0, "Lab spectator render should have visual detail")
        renderer.close()

    def test_track_b_objects_and_multi_drone(self):
        d1 = create_default_track_b_drone("d1", "Retriever 1")
        d2 = create_micro_3inch_drone("d2", "Scout 2")
        world = assemble_world(
            [d1, d2],
            track="track_b",
            lab_config=LabConfig(seed=77),
            object_config=RetrievalObjectConfig(num_objects=7, num_drop_zones=2, seed=202),
        )
        self.assertEqual(len(world.drones), 2)
        self.assertEqual(len(world.objects), 7)
        self.assertEqual(len(world.drop_zones), 2)
        for _ in range(120):
            mujoco.mj_step(world.model, world.data)
        for obj in world.objects:
            bid = world.object_body_ids[obj.obj_id]
            z = float(world.data.xpos[bid][2])
            self.assertGreater(z, 0.0, f"Object {obj.obj_id} fell through floor: z={z}")
            self.assertLess(z, 3.0)

    def test_multi_drone_12in_spawn_clearance_duplicate_ids_and_dual_lidar(self):
        def _make_12in(did: str) -> DroneConfig:
            s = [SensorInstall("baro_bmp390", "top", (0.0, 0.0, 0.04))]
            return DroneConfig(
                drone_id=did,
                name=did,
                frame_id="frame_12in",
                motor_id="motor_4008_480kv",
                propeller_id="prop_12x45",
                esc_id="esc_65a",
                fc_id="fc_h743",
                battery_id="bat_4s_6000",
                sensors=s,
                wiring=build_standard_wiring(s),
            )

        # Two 12-inch drones must spawn with safe rotor-tip clearance (> 0.40m gap)
        w12 = assemble_world([_make_12in("big1"), _make_12in("big2")], track="track_a")
        p1 = w12.drones["big1"].spawn_pos
        p2 = w12.drones["big2"].spawn_pos
        center_dist = math.hypot(p1[0] - p2[0], p1[1] - p2[1])
        outer_r = FRAMES["frame_12in"].arm_length_m + PROPELLERS["prop_12x45"].diameter_m * 0.5
        tip_clearance = center_dist - 2.0 * outer_r
        self.assertGreater(tip_clearance, 0.40, f"12-inch rotor tip clearance too small: {tip_clearance:.3f}m")
        for _ in range(80):
            mujoco.mj_step(w12.model, w12.data)

        # Duplicate drone_id must raise ValueError instead of silently overwriting handles
        with self.assertRaises(ValueError):
            assemble_world([create_default_track_a_drone("dup"), create_default_track_a_drone("dup")])

        # Drone with two LiDAR sensors must compile without duplicate MuJoCo site name crash
        dual = create_default_track_a_drone("dual_lidar")
        dual.sensors.append(SensorInstall("lidar_360_std", "top", (0.0, 0.0, 0.09)))
        w_dual = assemble_world([dual], track="track_a")
        self.assertIn("dual_lidar", w_dual.drones)


if __name__ == "__main__":
    unittest.main()
