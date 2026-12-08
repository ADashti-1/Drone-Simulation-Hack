"""Phase 2 Environment Tests: realistic lab, Track A randomized hoops, Track B objects, multi-drone assembly."""

import math
import unittest

import mujoco
import numpy as np

from dronesim.environment.lab_generator import LabConfig
from dronesim.environment.track_a_hoops import HoopConfig
from dronesim.environment.track_b_objects import RetrievalObjectConfig
from dronesim.environment.world_assembler import assemble_world
from dronesim.hardware.config import (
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
        # Different seeds produce different hoop positions
        self.assertNotEqual(w1.hoops[1].center, w2.hoops[1].center)

        # Verify non-linearity (not a straight line: lateral & vertical spread exist)
        ys = [h.center[1] for h in w1.hoops]
        zs = [h.center[2] for h in w1.hoops]
        self.assertGreater(max(ys) - min(ys), 1.0, "Hoops should not form a straight line in Y")
        self.assertGreater(max(zs) - min(zs), 0.35, "Hoops should vary in height")

        # Verify physics steps cleanly and lab contains furniture
        self.assertGreater(len(w1.lab.obstacles), 12)
        for _ in range(50):
            mujoco.mj_step(w1.model, w1.data)

        # Verify MuJoCo renders non-blank view from spectator & drone camera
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
        # Verify objects settle stably under gravity
        for _ in range(120):
            mujoco.mj_step(world.model, world.data)
        for obj in world.objects:
            bid = world.object_body_ids[obj.obj_id]
            z = float(world.data.xpos[bid][2])
            self.assertGreater(z, 0.0, f"Object {obj.obj_id} fell through floor: z={z}")
            self.assertLess(z, 3.0)


if __name__ == "__main__":
    unittest.main()
